import json
from pathlib import Path

import pytest

from mgrade.wikidata import WikidataClient, WikidataError, parse_entities, parse_search

FIXTURES = Path(__file__).parent / "fixtures"
SETTINGS = {
    "wikidata_api": "https://example.invalid/w/api.php",
    "user_agent": "mgrade-research/0.1 (academic study)",
    "maxlag": 5,
    "search_limit": 10,
    "min_delay_s": 1,
    "timeout_s": 30,
    "retries": 1,
}


def fixture(name):
    return json.loads((FIXTURES / f"wikidata_{name}.json").read_text(encoding="utf-8"))


class FakeResponse:
    def __init__(self, payload, status=200, headers=None):
        self.payload = payload
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, endpoint, **options):
        self.calls.append((endpoint, options))
        return next(self.responses)


def client(tmp_path, session, *, pause=lambda seconds: None):
    return WikidataClient(SETTINGS, ("en", "de", "ar"), tmp_path, session=session, pause=pause)


def test_parse_entities_and_search():
    entities = parse_entities(fixture("entities"), ["Q123", "Q999"], ("en", "de", "ar"))
    target = entities["Q123"]
    assert target["canonical_qid"] == "Q217"
    assert target["sitelink_count"] == 2
    assert target["p31"] == ["Q6256"]
    assert "ar" not in target["labels"]
    assert target["aliases"]["ar"] == []
    assert entities["Q999"]["missing"]
    assert entities["Q999"]["sitelink_count"] is None
    assert parse_search(fixture("search"))[1]["match"] == {
        "type": "alias", "language": "de", "text": "Moldau"
    }


def test_batches_at_most_fifty(tmp_path):
    qids = sorted(f"Q{index}" for index in range(1, 52))
    batches = [qids[:50], qids[50:]]
    session = FakeSession(*[
        FakeResponse({"entities": {qid: {"id": qid} for qid in batch}})
        for batch in batches
    ])
    records = client(tmp_path, session).get_entities(reversed(qids))
    assert set(records) == set(qids)
    assert [options["params"]["ids"].split("|") for _, options in session.calls] == batches


def test_maxlag_retries_and_resume(tmp_path):
    payload = fixture("search")
    session = FakeSession(FakeResponse(fixture("maxlag"), headers={"Retry-After": "7"}), FakeResponse(payload))
    waits = []
    first = client(tmp_path, session, pause=waits.append)
    assert first.search("Moldau", "de") == parse_search(payload)
    assert 7 in waits
    assert first.counts["requests"] == 2
    calls = session.calls
    assert calls[0][1]["params"]["maxlag"] == 5
    assert calls[0][1]["params"]["language"] == calls[0][1]["params"]["uselang"] == "de"
    assert calls[0][1]["params"]["limit"] == 10
    assert calls[0][1]["headers"]["User-Agent"] == SETTINGS["user_agent"]

    path = tmp_path / "search.jsonl"
    with path.open("ab") as stream:
        stream.write(b'{"partial":')
    resumed_session = FakeSession(FakeResponse({"search": []}))
    resumed = client(tmp_path, resumed_session)
    assert resumed.search("Moldau", "de") == parse_search(payload)
    assert resumed.search("Unknown", "de") == []
    assert len(resumed_session.calls) == 1
    assert resumed.counts["cache_hits"] == 1
    with path.open(encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream]
    assert [record["ok"] for record in records] == [False, True, True]
    assert all(record["timestamp_utc"].endswith("+00:00") for record in records)


@pytest.mark.parametrize("status", [429, 503])
def test_exhausted_failures_are_retried_on_resume(tmp_path, status):
    response = FakeResponse({"error": {"code": "try-later"}}, status)
    failed = client(tmp_path, FakeSession(response, response))
    with pytest.raises(WikidataError):
        failed.search("Moldau", "de")
    assert failed.counts["failures"] == 1

    resumed = client(tmp_path, FakeSession(FakeResponse(fixture("search"))))
    assert resumed.search("Moldau", "de")
    assert resumed.counts["requests"] == 1


def test_search_too_busy_is_retried_even_with_http_200(tmp_path):
    busy = FakeResponse({"error": {"code": "cirrussearch-too-busy-error"}})
    success = FakeResponse(fixture("search"))
    session = FakeSession(busy, success)
    run = client(tmp_path, session)
    assert run.search("Moldau", "de")
    assert run.counts["failed_attempts"] == 1
    assert run.counts["failures"] == 0


def test_language_neutral_names_fill_missing_labels_by_script():
    from mgrade.wikidata import entity_label, entity_names, parse_entities

    payload = {"entities": {"Q44578": {
        "id": "Q44578",
        "labels": {"ar": {"value": "تيتانيك"}, "mul": {"value": "Titanic"}},
        "aliases": {"mul": [{"value": "Titanic (1997)"}]},
        "descriptions": {}, "sitelinks": {}, "claims": {},
    }}}
    entity = parse_entities(payload, ["Q44578"], ("en", "ar", "mul"))["Q44578"]
    assert entity_label(entity, "en") == "Titanic"
    assert entity_label(entity, "ar") == "تيتانيك"
    assert entity_names(entity, "en") == ("Titanic", "Titanic (1997)")
    assert entity_names(entity, "ar") == ("تيتانيك",)
    # Records saved before the fix have no "mul" entries and still work.
    old = {"labels": {"en": "Boston"}, "aliases": {"en": []}}
    assert entity_names(old, "en") == ("Boston",)
