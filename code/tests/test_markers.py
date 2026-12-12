import json

import pytest

from mgrade.cli.score_names import run
from mgrade.config import load_config
from mgrade.index import NameIndex, load_index
from mgrade.markers import marker1, marker2
from mgrade.names import normalise
from mgrade.runlog import read_jsonl, write_jsonl

LANGS = ("en", "fr", "ar", "de", "es")
# Synthetic entity and answer-lookup examples, with only the names needed here.
MOLDOVA = {"qid": "Q217", "labels": {"en": "Moldova", "de": "Moldau"}, "aliases": {}}
VLTAVA = {"qid": "Q14383", "labels": {"en": "Vltava"}, "aliases": {"de": ["Moldau"]}}
FRANCE = {"qid": "Q142", "labels": {"en": "France"}, "aliases": {}}


@pytest.mark.parametrize("text, lang, expected", [
    ("Bogotá", "es", "bogota"),
    ("München", "de", "munchen"),
    ("أحمد", "ar", "احمد"),
    ("مكتبة", "ar", "مكتبه"),
    ("مستشفى", "ar", "مستشفي"),
    ("  「 Ｂogotá   D.C. 」  ", "es", "bogota d.c"),
    ("أَحْـمَد", "ar", "احمد"),
    ("El  Niño", "es", "el nino"),
])
def test_normalisation(text, lang, expected):
    assert normalise(text, lang, "rules_v1") == expected
    assert normalise(text, lang, "exact") == text


def test_name_verdicts_and_cross_language_switch():
    index = NameIndex(LANGS)
    cross_language = NameIndex(LANGS, cross_language_labels=True)
    for entity in (MOLDOVA, VLTAVA, FRANCE):
        index.add_entity(entity)
        cross_language.add_entity(entity)
    item = {"lang": "de", "answer": "Moldau", "key_qid": "Q217"}
    ambiguous = marker2(item, index, "exact")
    assert ambiguous["verdict"] == "undecided"
    assert ambiguous["reason"] == "several"
    assert ambiguous["matched_qids"] == ["Q14383", "Q217"]
    assert marker2({**item, "answer": "Moldova"}, index, "exact")["reason"] == "none"
    assert marker2({**item, "answer": "Moldova"}, cross_language, "exact")["reason"] == "unique_key"
    wrong = marker2({**item, "answer": "France"}, cross_language, "exact")
    assert wrong["verdict"] == "reject"
    assert wrong["reason"] == "unique_other"
    assert marker2({**item, "key_version": "none"}, index, "exact")["reason"] == "no_key"


def test_lookup_uses_matched_name_and_entity_details(tmp_path):
    entities = tmp_path / "entities.jsonl"
    lookup = tmp_path / "answer_lookup.jsonl"
    write_jsonl(entities, [MOLDOVA])
    write_jsonl(lookup, [
        {"lang": "de", "name": "Mouldau", "hits": [
            {"id": "Q14383", "match": {"type": "alias", "language": "de", "text": "Moldau"}},
            {"id": "Q217", "match": {"type": "label", "language": "de", "text": "Moldau"}},
        ], "entities": [VLTAVA]},
    ])
    index = load_index(entities, LANGS, answer_lookup_path=lookup)
    assert index.candidates("de", "Moldau", "rules_v1") == {"Q217", "Q14383"}
    assert index.candidates("de", "Mouldau", "rules_v1") == set()
    assert index.candidates("en", "Vltava", "exact") == {"Q14383"}


def test_marker1_uses_mintaka_language_then_english():
    item = {"lang": "de", "key_labels": {"en": "Moldova", "de": ""}, "answer": "Moldova"}
    assert marker1(item)["verdict"] == "accept"
    labels = {**item["key_labels"], "de": "Moldau"}
    assert marker1({**item, "key_labels": labels})["verdict"] == "reject"
    assert marker1({**item, "key_version": "none"})["reason"] == "no_key"


def test_score_names_writes_both_rule_versions(tmp_path):
    config_path = tmp_path / "code/config/trial.yaml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps({
        "languages": LANGS,
        "paths": {
            "frozen": "data/frozen",
            "wikidata": "data/wikidata",
            "logs": "logs",
            "results": "results/trial",
        },
        "names": {"rules": ["exact", "rules_v1"], "cross_language_labels": False},
    }), encoding="utf-8")
    config = load_config(config_path)
    paths = config.paths
    write_jsonl(paths["frozen"] / "eligible_dev.jsonl", [
        {"id": "q1", "answer_qid": "Q217", "answer_labels": {"en": "Moldova", "de": "Moldau"}}
    ])
    write_jsonl(paths["wikidata"] / "entities.jsonl", [MOLDOVA, VLTAVA])
    items_path = tmp_path / "items.jsonl"
    write_jsonl(items_path, [{
        "item_id": "q1:de:nat", "question_id": "q1", "lang": "de",
        "answer": "Moldau", "key_qid": "Q217",
    }])
    run(config, items_path)
    m1, = list(read_jsonl(paths["results"] / "marks_m1.jsonl"))
    m2 = list(read_jsonl(paths["results"] / "marks_m2.jsonl"))
    assert m1["verdict"] == "accept"
    assert {row["rules"] for row in m2} == {"exact", "rules_v1"}
    assert all(row["reason"] == "several" for row in m2)
    assert all(not row["cross_language_labels"] for row in m2)
    assert all(row["cpu_seconds"] >= 0 for row in [m1, *m2])
