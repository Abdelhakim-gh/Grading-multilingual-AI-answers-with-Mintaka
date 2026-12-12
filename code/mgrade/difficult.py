"""Propose and validate difficult answers from the fixed development split."""

from collections import defaultdict
import re

import numpy as np

from mgrade.names import normalise
from mgrade.official import gold_text
from mgrade.wikidata import entity_names

BASE_URL = "https://www.wikidata.org/wiki/"
FIELDS = (
    "item_id", "question_id", "topic", "lang", "question", "key_label", "key_qid",
    "kind", "proposed_text", "proposed_qid", "proposed_url", "status",
    "base_name", "qualifier", "qualifier_source", "close_name_language",
    "held_out_of_index", "author_ok", "author_replacement", "author_replacement_qid",
)

LANG_ORDER = ("en", "fr", "ar", "de", "es")
QUALIFIER_TYPES = {
    "broadway adaptation": ("Broadway adaptation", "adaptation de Broadway", "اقتباس مسرحي في برودواي", "Broadway-Adaption", "adaptación de Broadway"),
    "novel": ("novel", "roman", "رواية", "Roman", "novela"),
    "film": ("film", "film", "فيلم", "Film", "película"),
    "animated film": ("animated film", "film d’animation", "فيلم رسوم متحركة", "Animationsfilm", "película de animación"),
    "television series": ("TV series", "série télévisée", "مسلسل تلفزيوني", "Fernsehserie", "serie de televisión"),
    "play": ("play", "pièce de théâtre", "مسرحية", "Theaterstück", "obra de teatro"),
    "musical": ("musical", "comédie musicale", "مسرحية غنائية", "Musical", "musical"),
    "boxer": ("boxer", "boxeur", "ملاكم", "Boxer", "boxeador"),
    "city": ("city", "ville", "مدينة", "Stadt", "ciudad"),
    "town": ("town", "localité", "بلدة", "Ort", "localidad"),
    "village": ("village", "village", "قرية", "Dorf", "pueblo"),
    "county": ("county", "comté", "مقاطعة", "Verwaltungsbezirk", "condado"),
    "river": ("river", "cours d’eau", "نهر", "Fluss", "río"),
    "island": ("island", "île", "جزيرة", "Insel", "isla"),
    "municipality": ("municipality", "commune", "بلدية", "Gemeinde", "municipio"),
    "state": ("state", "État", "ولاية", "Bundesstaat", "estado"),
    "census designated place": (
        "census-designated place", "localité recensée", "مكان مخصص للتعداد",
        "statistisch erfasster Ort", "lugar designado por el censo",
    ),
    "government": ("government", "gouvernement", "حكومة", "Regierung", "gobierno"),
}
PLACE_TYPES = (
    "census designated place", "municipality", "county", "village", "city", "town", "river", "island",
)
NON_ENTITY_TYPES = {"Q4167410", "Q13406463", "Q3331189"}


def edit_distance(left, right):
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, start=1):
        current = [row]
        for column, right_char in enumerate(right, start=1):
            current.append(min(
                previous[column] + 1,
                current[column - 1] + 1,
                previous[column - 1] + (left_char != right_char),
            ))
        previous = current
    return previous[-1]


def _alternate(key, key_label, lang, languages):
    gold = normalise(key_label, lang, "rules_v1")
    for alias in key["aliases"].get(lang, ()):
        if (name := normalise(alias, lang, "rules_v1")) and name != gold:
            return alias, "proposed"
    for other in languages:
        label = key["labels"].get(other)
        if other != lang and label and normalise(label, lang, "rules_v1") != gold:
            return label, "cross_language"
    return "", "none_found"


def _near_names(key, lang, candidates, entities, key_label=None, *, repair=False):
    names = {
        normal for name in entity_names(key, lang)
        if (normal := normalise(name, lang, "rules_v1"))
    }
    if key_label:
        names.add(normalise(key_label, lang, "rules_v1"))
    key_id = key.get("canonical_qid", key["qid"])
    types = set(key.get("p31", ()))
    ranked = []
    for qid in candidates:
        entity = entities.get(qid)
        if not entity or entity.get("missing"):
            continue
        if repair and NON_ENTITY_TYPES.intersection(entity.get("p31", ())):
            continue
        if entity.get("canonical_qid", qid) == key_id:
            continue
        same_type = bool(types.intersection(entity.get("p31", ())))
        count = entity.get("sitelink_count") or 0
        for text in entity_names(entity, lang):
            normal = normalise(text, lang, "rules_v1")
            if not normal or not names:
                continue
            distance = 0 if normal in names else min(
                (edit_distance(normal, name) / max(len(normal), len(name))
                 for name in names if 5 * min(len(normal), len(name)) >= 4 * max(len(normal), len(name))),
                default=1,
            )
            if distance <= 0.2:
                ranked.append((not same_type, -count, distance, qid, text))
    return sorted(ranked)


def _lookalike(key, lang, candidates, entities):
    ranked = _near_names(key, lang, candidates, entities)
    if not ranked:
        return "", ""
    _, _, _, qid, text = min(ranked)
    return text, qid


def _description_kind(description):
    text = (description or "").lower()
    if "broadway adaptation" in text:
        return "broadway adaptation"
    match = re.match(
        r"^(?:a |an |the )?(?:\d{4} )?(animated film|film|novel|television series|play|musical|government|state)\b",
        text,
    )
    if match:
        return match[1]
    if re.fullmatch(r"[a-z -]+ boxer(?: \(.*\))?", text):
        return "boxer"
    for kind in PLACE_TYPES:
        if text.startswith(kind + " "):
            return kind
    return None


def qualifier_for(entity, key, lang):
    description = entity.get("description") or ""
    kind = _description_kind(description)
    if kind is None or description == key.get("description"):
        return ""
    label = QUALIFIER_TYPES[kind][LANG_ORDER.index(lang)]
    if kind in PLACE_TYPES:
        place = re.match(rf"^{kind} (?:in|of) ([^;()]+)$", description, re.IGNORECASE)
        if place and len(place[1].split()) <= 10:
            return f"{label}, {place[1]}"
    year = re.match(r"^(\d{4})\b", description)
    key_year = re.match(r"^(\d{4})\b", key.get("description") or "")
    if year and (not key_year or key_year[1] != year[1]):
        return f"{label}, {year[1]}"
    return label if kind != _description_kind(key.get("description")) else ""


def _repaired_look(question, key, lang, alternate, matches, entities, languages):
    aliases = {
        normalise(text, lang, "rules_v1")
        for text in (question["answer_labels"][lang], alternate, *entity_names(key, lang))
    }
    choices = []
    for source_lang in (lang, *(other for other in languages if other != lang)):
        for same_type, popularity, distance, qid, base in matches[source_lang]:
            other = entities[qid]
            if source_lang != lang:
                # Translate a shared name using the same two entity records.
                if distance != 0:
                    continue
                base = other["labels"].get(lang) or base
            value = normalise(base, lang, "rules_v1")
            qualifier = ""
            if value in aliases or source_lang != lang:
                qualifier = qualifier_for(other, key, lang)
                if not qualifier:
                    continue
            text = f"{base} ({qualifier})" if qualifier else base
            if normalise(text, lang, "rules_v1") in aliases:
                continue
            evidence = (text, qid, base, qualifier, other.get("description") or "", source_lang)
            choices.append((source_lang != lang, bool(qualifier), same_type, distance, popularity, evidence))
    return min(choices)[-1] if choices else ("", "", "", "", "", "")


def propose(questions, entities, searches, languages, *, repair=False):
    found = defaultdict(set)
    for search in searches:
        for qid in search["source_qids"]:
            found[qid, search["lang"]].update(hit["id"] for hit in search["hits"])

    rows = []
    alternate_count = 0
    for question in sorted(questions, key=lambda row: row["id"]):
        qid = question["answer_qid"]
        key = entities[qid]
        matches = {}
        if repair:
            matches = {
                lang: _near_names(
                    key, lang, found[qid, lang], entities, question["answer_labels"][lang], repair=True,
                )
                for lang in languages
            }
        for lang in sorted(languages):
            label = gold_text(question["answer_labels"], lang)
            alternate, status = _alternate(key, label, lang, languages)
            if repair:
                wrong, wrong_qid, base, qualifier, source, close_lang = _repaired_look(
                    question, key, lang, alternate, matches, entities, languages,
                )
            else:
                wrong, wrong_qid = _lookalike(key, lang, found[qid, lang], entities)
                base = qualifier = source = close_lang = ""
            alternate_count += 1
            for kind, text, candidate_qid, state, held_out in (
                ("alt", alternate, qid if alternate else "", status, alternate_count % 5 == 0),
                ("look", wrong, wrong_qid, "qualified" if qualifier else "proposed" if wrong else "none_found", False),
            ):
                question_id = question["id"]
                rows.append({
                    "item_id": f"{question_id}:{lang}:dif-{kind}",
                    "question_id": question_id, "topic": question["topic"],
                    "lang": lang, "question": question["questions"][lang],
                    "key_label": label, "key_qid": qid, "kind": kind,
                    "proposed_text": text, "proposed_qid": candidate_qid,
                    "proposed_url": BASE_URL + candidate_qid if candidate_qid else "",
                    "status": state, "held_out_of_index": "yes" if held_out else "no",
                    "base_name": base if kind == "look" else "",
                    "qualifier": qualifier if kind == "look" else "",
                    "qualifier_source": source if qualifier and kind == "look" else "",
                    "close_name_language": close_lang if kind == "look" else "",
                    "author_ok": "", "author_replacement": "", "author_replacement_qid": "",
                })
    return rows


def rebuild_selection(questions, split_rows, proposals, seed):
    """Replace incomplete difficult pairs within topic using the fixed seed."""
    rows_by_id = defaultdict(list)
    for row in proposals:
        rows_by_id[row["question_id"]].append(row)
    usable = {
        qid for qid, rows in rows_by_id.items()
        if all(row["proposed_text"] and row["proposed_qid"] for row in rows)
    }
    by_id = {row["id"]: row for row in questions}
    assigned = {row["id"] for row in split_rows}
    reserve = usable - assigned
    rng = np.random.default_rng(seed)
    selected = []
    replacements = []
    for row in sorted(split_rows, key=lambda row: (row["topic"], row["id"])):
        if row["split"] != "difficult":
            continue
        qid = row["id"]
        if qid not in usable:
            candidates = sorted(other for other in reserve if by_id[other]["topic"] == row["topic"])
            if not candidates:
                raise ValueError(f"No complete reserve question for {row['topic']} after {qid}.")
            replacement = candidates[int(rng.integers(len(candidates)))]
            reserve.remove(replacement)
            replacements.append({"original_id": qid, "replacement_id": replacement, "topic": row["topic"]})
            qid = replacement
        selected.append(qid)
    review = []
    alt_count = 0
    for qid in sorted(selected):
        for row in rows_by_id[qid]:
            if row["kind"] == "alt":
                alt_count += 1
            held = row["kind"] == "alt" and alt_count % 5 == 0
            review.append({**row, "held_out_of_index": "yes" if held else "no"})
    return review, sorted(selected), replacements


def finalise(rows, entities, *, key_test_questions=10, require_distinct=False):
    def canonical(qid):
        return entities.get(qid, {}).get("canonical_qid", qid)

    reviewed = defaultdict(dict)
    pending = []
    for row in rows:
        approved = row["author_ok"].strip().lower() in {"yes", "y", "true", "1"}
        if not approved:
            pending.append(row["item_id"])
            continue
        text = row["author_replacement"].strip() or row["proposed_text"].strip()
        qid = row["author_replacement_qid"].strip() or row["proposed_qid"].strip()
        if not text or not re.fullmatch(r"Q[1-9][0-9]*", qid):
            raise ValueError(f"Confirmed answer still needs a name and Wikidata ID: {row['item_id']}")
        alt = row["kind"] == "alt"
        if (canonical(qid) == canonical(row["key_qid"])) != alt:
            raise ValueError(f"Confirmed answer has the wrong entity relationship: {row['item_id']}")
        key = (row["question_id"], row["lang"])
        if row["kind"] in reviewed[key]:
            raise ValueError(f"Duplicate review row: {row['item_id']}")
        reviewed[key][row["kind"]] = (row, text, qid)

    if pending:
        raise ValueError(f"{len(pending)} rows still need author confirmation. First: {pending[0]}")
    first_ids = set(sorted({question_id for question_id, _ in reviewed})[:key_test_questions])
    result = []
    for (question_id, _), pair in sorted(reviewed.items()):
        if set(pair) != {"alt", "look"}:
            raise ValueError(f"Missing reviewed pair: {question_id}")
        _, swapped_text, swapped_qid = pair["look"]
        if require_distinct:
            alt_row, alternate, _ = pair["alt"]
            lang = alt_row["lang"]
            key = entities[alt_row["key_qid"]]
            names = (alt_row["key_label"], alternate, *entity_names(key, lang))
            if normalise(swapped_text, lang, "rules_v1") in {
                normalise(name, lang, "rules_v1") for name in names
            }:
                raise ValueError(f"The wrong answer still shares the reference text: {alt_row['item_id']}.")
        for kind, (row, text, qid) in sorted(pair.items()):
            held = row["held_out_of_index"] == "yes"
            was_proposed = (text, qid) == (row["proposed_text"], row["proposed_qid"])
            result.append({
                **{field: row[field] for field in (
                    "item_id", "question_id", "topic", "lang", "question", "key_label", "key_qid",
                )},
                "source": f"dif-{kind}", "part": "difficult", "answer": text,
                "true_qid": qid, "true_grade": "correct" if kind == "alt" else "wrong",
                "swap_key_label": swapped_text, "swap_key_qid": swapped_qid,
                "key_test": question_id in first_ids,
                "held_out_of_index": held, "held_out_qid": row["key_qid"] if held else None,
                "qualifier": row.get("qualifier", "") if was_proposed else "",
                "qualifier_source": row.get("qualifier_source", "") if was_proposed else "",
                "close_name_language": row.get("close_name_language", "") if was_proposed else "",
            })
    return result
