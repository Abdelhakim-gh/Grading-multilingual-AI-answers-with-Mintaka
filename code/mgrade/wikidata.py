"""Fetch and cache read-only Wikidata Action API requests."""

from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import os
from pathlib import Path
import re
import unicodedata
from time import monotonic, sleep

import requests


class WikidataError(RuntimeError):
    """A Wikidata request did not return the required data."""


NEUTRAL = "mul"
RETRYABLE_API_ERRORS = {"maxlag", "cirrussearch-too-busy-error"}


def _key(params):
    return tuple(sorted(params.items()))


class ResponseCache:
    def __init__(self, directory, endpoint):
        self.directory = Path(directory)
        self.endpoint = endpoint
        self.offsets = {}

    def _load(self, kind):
        if kind in self.offsets:
            return self.offsets[kind]
        entries = {}
        path = self.directory / f"{kind}.jsonl"
        if path.exists():
            with path.open("rb+") as stream:
                while True:
                    offset = stream.tell()
                    line = stream.readline()
                    if not line:
                        break
                    try:
                        entry = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        if line.endswith(b"\n"):
                            raise
                        # An interrupted append can leave an unfinished last line.
                        stream.truncate(offset)
                        break
                    if not line.endswith(b"\n"):
                        stream.write(b"\n")
                    if entry["endpoint"] == self.endpoint and entry["ok"]:
                        entries[_key(entry["params"])] = offset
        self.offsets[kind] = entries
        return entries

    def get(self, kind, params):
        offset = self._load(kind).get(_key(params))
        if offset is None:
            return None
        with (self.directory / f"{kind}.jsonl").open("rb") as stream:
            stream.seek(offset)
            return json.loads(stream.readline())["response"]

    def append(self, kind, params, payload, *, ok, status):
        entries = self._load(kind)
        self.directory.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "endpoint": self.endpoint,
            "params": params,
            "status": status,
            "ok": ok,
            "response": payload,
        }
        with (self.directory / f"{kind}.jsonl").open("ab") as stream:
            offset = stream.tell()
            stream.write((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        if ok:
            entries[_key(params)] = offset


def _retry_seconds(header):
    if not header:
        return 0
    try:
        return max(0, int(header))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError):
            return 0


class WikidataClient:
    def __init__(self, settings, languages, raw_dir, *, session=None, pause=sleep, clock=monotonic):
        self.settings = settings
        self.languages = tuple(languages)
        self.endpoint = settings["wikidata_api"]
        self.cache = ResponseCache(raw_dir, self.endpoint)
        self.session = requests.Session() if session is None else session
        self.pause = pause
        self.clock = clock
        self.last_request = None
        self.counts = Counter(requests=0, cache_hits=0, failed_attempts=0, failures=0)

    def _request(self, kind, params, required_field):
        params = {"format": "json", "maxlag": self.settings["maxlag"], **params}
        cached = self.cache.get(kind, params)
        if cached is not None:
            self.counts["cache_hits"] += 1
            return cached

        retries = self.settings["retries"]
        for attempt in range(retries + 1):
            if self.last_request is not None:
                delay = self.settings["min_delay_s"] - (self.clock() - self.last_request)
                if delay > 0:
                    self.pause(delay)
            self.last_request = self.clock()
            self.counts["requests"] += 1
            retry_after = 0
            try:
                response = self.session.get(
                    self.endpoint,
                    params=params,
                    headers={"User-Agent": os.environ.get("MGRADE_USER_AGENT") or self.settings["user_agent"]},
                    timeout=self.settings["timeout_s"],
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                detail = str(error)
                retryable = True
            else:
                status = response.status_code
                try:
                    payload = response.json()
                except ValueError:
                    payload = response.text
                api_error = payload.get("error") if isinstance(payload, dict) else None
                ok = (
                    200 <= status < 300
                    and isinstance(payload, dict)
                    and required_field in payload
                    and not api_error
                )
                self.cache.append(kind, params, payload, ok=ok, status=status)
                if ok:
                    return payload
                detail = f"HTTP {status}: {api_error or 'incomplete API response'}"
                retryable = (
                    status == 429
                    or status >= 500
                    or (isinstance(api_error, dict) and api_error.get("code") in RETRYABLE_API_ERRORS)
                )
                retry_after = _retry_seconds(response.headers.get("Retry-After"))
            self.counts["failed_attempts"] += 1
            if not retryable or attempt == retries:
                self.counts["failures"] += 1
                raise WikidataError(f"{params['action']} failed for {params}: {detail}")
            self.pause(max(2 ** attempt, retry_after))

    def get_entities(self, qids):
        qids = sorted(set(qids))
        records = {}
        for start in range(0, len(qids), 50):
            batch = qids[start : start + 50]
            payload = self._request(
                "entities",
                {
                    "action": "wbgetentities",
                    "ids": "|".join(batch),
                    "props": "labels|aliases|descriptions|sitelinks|claims",
                    "languages": "|".join((*self.languages, NEUTRAL)),
                    "redirects": "yes",
                },
                "entities",
            )
            records.update(parse_entities(payload, batch, (*self.languages, NEUTRAL)))
        return records

    def search(self, name, lang):
        payload = self._request(
            "search",
            {
                "action": "wbsearchentities",
                "search": name,
                "language": lang,
                "uselang": lang,
                "type": "item",
                "limit": self.settings["search_limit"],
            },
            "search",
        )
        return parse_search(payload)


_NON_WIKIPEDIA_SITES = {
    "advisorywiki", "commonswiki", "donatewiki", "foundationwiki", "incubatorwiki",
    "loginwiki", "mediawikiwiki", "metawiki", "outreachwiki", "sourceswiki",
    "specieswiki", "testwiki", "test2wiki", "testwikidatawiki", "wikidatawiki",
    "wikifunctionswiki", "wikimaniawiki",
}


def _wikipedia_count(sitelinks):
    return sum(
        bool(re.fullmatch(r"[a-z]+(?:_[a-z]+)*wiki", site))
        and site not in _NON_WIKIPEDIA_SITES
        for site in sitelinks
    )


def parse_entities(payload, qids, languages):
    entities = payload["entities"]
    redirects = {
        entry["from"]: entry["to"]
        for entry in payload.get("redirects", [])
    }
    for entity in entities.values():
        redirect = entity.get("redirects")
        if isinstance(redirect, dict) and "from" in redirect and "to" in redirect:
            redirects[redirect["from"]] = redirect["to"]

    parsed = {}
    for qid in qids:
        entity = entities.get(redirects.get(qid, qid), entities.get(qid))
        if entity is None:
            raise WikidataError(f"Entity response omitted requested ID {qid}")
        missing = "missing" in entity
        labels = entity.get("labels") or {}
        descriptions = entity.get("descriptions") or {}
        aliases = entity.get("aliases") or {}
        statements = (entity.get("claims") or {}).get("P31", [])
        values = []
        for statement in statements:
            value = statement["mainsnak"].get("datavalue", {}).get("value", {})
            if value.get("id"):
                values.append(value["id"])
        parsed[qid] = {
            "qid": qid,
            "canonical_qid": entity.get("id", redirects.get(qid, qid)),
            "missing": missing,
            "labels": {lang: labels[lang]["value"] for lang in languages if lang in labels},
            "aliases": {
                lang: [alias["value"] for alias in aliases.get(lang, [])]
                for lang in languages
            },
            "description": descriptions.get("en", {}).get("value"),
            "sitelink_count": None if missing else _wikipedia_count(entity.get("sitelinks", {})),
            "p31": sorted(set(values)),
        }
    return parsed


def parse_search(payload):
    hits = []
    for hit in payload["search"]:
        match = hit.get("match") or {}
        hits.append({
            "id": hit["id"],
            "label": hit.get("label"),
            "description": hit.get("description"),
            "match": {field: match.get(field) for field in ("type", "language", "text")},
        })
    return hits


def _is_arabic(text):
    return any(
        unicodedata.category(char).startswith("L") and unicodedata.name(char, "").startswith("ARABIC ")
        for char in text
    )


def _neutral_fits(name, lang):
    # Wikidata's language-neutral ("mul") names apply to every language. Use them only
    # where the script fits, so a Latin "Titanic" is not taken as an Arabic name.
    return _is_arabic(name) == (lang == "ar")


def entity_label(entity, lang):
    """The language's own label, else a language-neutral label in the right script."""
    label = entity["labels"].get(lang)
    if label and label.strip():
        return label
    neutral = entity["labels"].get(NEUTRAL)
    if neutral and neutral.strip() and _neutral_fits(neutral, lang):
        return neutral
    return None


def entity_names(entity, lang):
    names = [entity["labels"].get(lang), *entity["aliases"].get(lang, ())]
    if lang != NEUTRAL:
        names += [
            name for name in (entity["labels"].get(NEUTRAL), *entity["aliases"].get(NEUTRAL, ()))
            if name and _neutral_fits(name, lang)
        ]
    return tuple(dict.fromkeys(name for name in names if name and name.strip()))
