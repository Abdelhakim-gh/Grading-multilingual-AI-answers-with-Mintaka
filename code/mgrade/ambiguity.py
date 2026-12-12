"""Stricter ambiguous-name flag, fixed before any model answer existed.

The original `shared_name` flag (design section 3) holds for about 90% of eligible
questions, so it cannot separate hard names from ordinary ones. This flag is narrower.
For each answer and language it is true when either:

- same_type: another Wikidata entry in the saved export has a label or alias equal to
  one of the answer's names in that language (after `rules_v1`) and shares at least
  one `instance of` (P31) value with the answer; or
- not_top: the saved `wbsearchentities` search for the answer's own label in that
  language ranks another entry first.
"""

from collections import defaultdict

from mgrade.names import normalise
from mgrade.wikidata import entity_label, entity_names


def _canonical(entities, qid):
    return entities.get(qid, {}).get("canonical_qid", qid)


def build_type_index(entities, languages):
    index = defaultdict(set)
    for entity in entities.values():
        if entity.get("missing"):
            continue
        qid = entity.get("canonical_qid", entity["qid"])
        for lang in languages:
            for name in entity_names(entity, lang):
                if value := normalise(name, lang, "rules_v1"):
                    index[lang, value].add(qid)
    return index


def answer_flags(question, entities, index, searches, languages):
    entity = entities[question["answer_qid"]]
    qid = entity.get("canonical_qid", entity["qid"])
    types = set(entity.get("p31") or ())
    flags = {}
    for lang in languages:
        same_type = False
        for name in entity_names(entity, lang):
            value = normalise(name, lang, "rules_v1")
            for other in index.get((lang, value), ()) - {qid}:
                if types & set(entities.get(other, {}).get("p31") or ()):
                    same_type = True
                    break
            if same_type:
                break
        label = entity_label(entity, lang)
        hits = searches.get((lang, label)) if label else None
        if hits is None:
            not_top = None
        else:
            not_top = bool(hits) and _canonical(entities, hits[0]["id"]) != qid
        flags[lang] = {"same_type": same_type, "not_top": not_top}
    return flags


def flag_rows(questions, entities, search_rows, languages):
    searches = {(row["lang"], row["name"]): row["hits"] for row in search_rows}
    index = build_type_index(entities, languages)
    rows = []
    for question in sorted(questions, key=lambda row: row["id"]):
        flags = answer_flags(question, entities, index, searches, languages)
        row = {"id": question["id"], "topic": question["topic"]}
        for lang in languages:
            same_type, not_top = flags[lang]["same_type"], flags[lang]["not_top"]
            row[f"same_type_{lang}"] = same_type
            row[f"not_top_{lang}"] = "" if not_top is None else not_top
            row[f"ambiguous_{lang}"] = bool(same_type or not_top)
        row["ambiguous_any"] = any(row[f"ambiguous_{lang}"] for lang in languages)
        rows.append(row)
    return rows
