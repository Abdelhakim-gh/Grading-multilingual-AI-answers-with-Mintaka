"""Synthetic Wikidata entities and author review rows."""

from collections import Counter
import json

import pytest

from mgrade.cli.lookup_answers import run as lookup
from mgrade.config import load_config
from mgrade.difficult import finalise, propose, rebuild_selection
from mgrade.index import NameIndex
from mgrade.markers import marker2
from mgrade.runlog import read_jsonl, write_jsonl

LANGS = ("en", "fr", "ar", "de", "es")


def entity(qid, labels, *, aliases=None, p31=(), sitelink_count=1):
    return {"qid": qid, "labels": labels, "aliases": aliases or {},
            "p31": p31, "sitelink_count": sitelink_count}


def test_candidates_prefer_same_type_and_require_confirmation():
    entities = {
        "Q217": entity("Q217", {"en": "Moldova", "de": "Moldau"},
                       aliases={"de": ["Republik Moldau"]}, p31=["Q6256"]),
        "Q2": entity("Q2", {"de": "Moldau"}, p31=["Q6256"], sitelink_count=5),
        "Q3": entity("Q3", {"de": "Moldau"}, p31=["Q4022"], sitelink_count=50),
    }
    question = {"id": "x", "topic": "geography", "answer_qid": "Q217",
                "questions": dict.fromkeys(LANGS, "Which country?"),
                "answer_labels": dict.fromkeys(LANGS, "Moldau")}
    searches = [{"lang": "de", "source_qids": ["Q217"], "hits": [{"id": "Q3"}, {"id": "Q2"}]}]
    candidates = propose([question], entities, searches, LANGS)
    assert len(candidates) == 10
    by_item = {(r["lang"], r["kind"]): r for r in candidates}
    assert by_item["de", "alt"]["proposed_text"] == "Republik Moldau"
    assert by_item["de", "look"]["proposed_qid"] == "Q2"
    assert by_item["fr", "look"]["status"] == "none_found"
    assert by_item["fr", "alt"]["status"] == "cross_language"
    assert sum(row["held_out_of_index"] == "yes" for row in candidates) == 1
    with pytest.raises(ValueError, match="need author confirmation"):
        finalise(candidates, entities)

    for row in candidates:
        row["author_ok"] = "yes"
        if row["kind"] == "look" and row["status"] == "none_found":
            row["author_replacement"] = "Different entity"
            row["author_replacement_qid"] = "Q3"
        if row["kind"] == "alt" and row["status"] == "none_found":
            row["author_replacement"] = "Republic of Moldova"
            row["author_replacement_qid"] = "Q217"
    final = finalise(candidates, entities)
    assert all(row["key_test"] for row in final)
    assert all(row["swap_key_qid"] == "Q2" for row in final if row["lang"] == "de")
    assert Counter(row["true_grade"] for row in final) == {"correct": 5, "wrong": 5}

    held = next(row for row in final if row["held_out_of_index"])
    index = NameIndex(LANGS)
    index.add(held["lang"], held["answer"], "Q217")
    assert marker2({**held, "held_out_of_index": False}, index, "exact")["verdict"] == "accept"
    assert marker2(held, index, "exact")["verdict"] == "undecided"


def test_repair_qualifies_shared_title_and_draws_a_disjoint_reserve():
    languages = ("en", "fr")
    key = dict(entity("Q1", {"en": "Shared Title", "fr": "Titre partagé"},
                      aliases={"en": ["Other Title"], "fr": ["Autre titre"]}),
               description="1980 novel by Example")
    other = dict(entity("Q2", {"en": "Shared Title"}), description="1990 film by Example")
    entities = {"Q1": key, "Q2": other, "Q3": {**key, "qid": "Q3"}}
    base = {"topic": "books", "questions": dict.fromkeys(languages, "Which book?"),
            "answer_labels": key["labels"]}
    questions = [
        {**base, "id": identifier, "answer_qid": qid}
        for identifier, qid in (("missing", "Q3"), ("spare", "Q1"), ("trial", "Q1"))
    ]
    searches = [{"lang": "en", "source_qids": ["Q1"], "hits": [{"id": "Q2"}]}]
    proposals = propose(questions, entities, searches, languages, repair=True)
    splits = [
        {"id": "missing", "topic": "books", "split": "difficult"},
        {"id": "trial", "topic": "books", "split": "trial"},
    ]
    reviewed, ids, replacements = rebuild_selection(questions, splits, proposals, 42)
    assert ids == ["spare"]
    assert replacements == [{"original_id": "missing", "replacement_id": "spare", "topic": "books"}]
    wrong = {row["lang"]: row for row in reviewed if row["kind"] == "look"}
    assert wrong["en"]["proposed_text"] == "Shared Title (film, 1990)"
    assert wrong["fr"]["proposed_text"] == "Shared Title (film, 1990)"
    assert wrong["fr"]["close_name_language"] == "en"
    assert wrong["fr"]["qualifier_source"] == other["description"]
    approved = [{**row, "author_ok": "yes"} for row in reviewed]
    final = finalise(approved, entities, require_distinct=True)
    assert any(row["qualifier"] == "film, 1990" for row in final)
    collision = next(row for row in approved if row["kind"] == "look")
    collision["author_replacement"] = collision["key_label"]
    with pytest.raises(ValueError, match="shares the reference text"):
        finalise(approved, entities, require_distinct=True)


def test_answer_lookup_covers_distinct_strings_and_resumes(tmp_path):
    source = tmp_path / "code/config/trial.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps({
        "languages": LANGS, "paths": {"wikidata": "wikidata", "logs": "logs"},
    }), encoding="utf-8")
    config = load_config(source)
    wd = config.paths["wikidata"]
    write_jsonl(wd / "entities.jsonl", [entity("Q217", {"de": "Moldau"})])
    items = tmp_path / "items.jsonl"
    write_jsonl(items, [
        {"lang": "de", "answer": "Moldau"}, {"lang": "de", "answer": "Moldau"},
        {"lang": "en", "answer": "Moldau"}, {"lang": "en", "answer": ""},
    ])

    class FakeWikidata:
        counts = {"requests": 0}
        queries = []

        def search(self, name, lang):
            self.queries.append((name, lang))
            return [{"id": "Q217", "match": {"type": "label", "text": name, "language": lang}},
                    {"id": "Q2", "match": {"type": "alias", "text": name, "language": lang}}]

        def get_entities(self, ids):
            return {qid: entity(qid, {"en": "Vltava"}) for qid in ids}

    client = FakeWikidata()
    lookup(config, [items], client=client)
    lookup(config, [items], client=client)
    assert client.queries == [("Moldau", "de"), ("Moldau", "en")]
    rows = list(read_jsonl(wd / "answer_lookup.jsonl"))
    assert len(rows) == 3
    assert rows[0]["entities"][0]["qid"] == "Q2"
    assert rows[1]["status"] == "empty_answer"
