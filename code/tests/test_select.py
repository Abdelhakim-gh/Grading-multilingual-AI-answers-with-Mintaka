from collections import Counter
import csv
import json

import numpy as np
import pytest

from mgrade.cli.fetch_wikidata import run as fetch
from mgrade.cli.select import run as select
from mgrade.config import load_config
from mgrade.runlog import sha256, write_jsonl
from mgrade.select import FLAGS, draw_dev_splits, draw_test_sample, flag_pool

LANGS = ("en", "fr", "ar", "de", "es")
TOPICS = ("books", "geography", "films")


def entity(qid, labels, aliases=None, count=10):
    return {
        "qid": qid,
        "labels": labels,
        "aliases": aliases or {},
        "sitelink_count": count,
    }


def test_flags_and_shared_name_rates():
    mixed = dict(zip(LANGS, ("Georgia", "Géorgie", "جورجيا", "Georgien", "Georgia")))
    same = dict.fromkeys(LANGS, "Bogotá")
    questions = [
        {"id": "a", "answer_qid": "Q1", "answer_labels": mixed, "complete_names": True},
        {"id": "b", "answer_qid": "Q2", "answer_labels": same, "complete_names": True},
    ]
    records = {
        "Q1": entity("Q1", mixed, {"ar": ["جُورجيا", "جرجيا"]}, count=4),
        "Q2": entity("Q2", same, {"ar": ["Bogota"]}, count=12),
        "Q3": entity("Q3", {"en": "Georgia", "de": "Other Georgia"}),
        "Q4": dict(entity("Q4", {"de": "Georgien"}), canonical_qid="Q1"),
    }
    flags, fame, table = flag_pool(questions, records, LANGS)
    assert fame == 8
    assert flags["a"] == dict.fromkeys(FLAGS, True)
    assert flags["b"] == dict.fromkeys(FLAGS, False)
    by_lang = {row["lang"]: row for row in table}
    assert by_lang["en"] == {"lang": "en", "answers_checked": 2, "answers_shared": 1, "share": 0.5}
    assert by_lang["de"]["answers_shared"] == 0


def sample_fixture():
    rows = [
        {"id": f"{topic}-{index:02d}", "topic": topic, "complete_names": True}
        for topic, size in zip(TOPICS, (2, 8, 8))
        for index in range(size)
    ]
    flags = {row["id"]: dict.fromkeys(FLAGS, True) for row in rows}
    settings = {
        "part_b": dict.fromkeys(TOPICS, 1),
        "part_a": dict.fromkeys(TOPICS, 3),
        "writers": ("gemma", "qwen", "aya"),
        "flags": FLAGS,
        "shared_subsample": {"part_a": 3, "part_b": 2},
    }
    return rows, flags, settings


def test_draw_is_stable_and_part_a_fill_is_equal():
    rows, flags, settings = sample_fixture()
    sample, fill = draw_test_sample(rows, flags, settings, np.random.default_rng(27))
    reversed_sample, _ = draw_test_sample(rows[::-1], flags, settings, np.random.default_rng(27))
    assert sample == reversed_sample
    assert len({row["id"] for row in sample}) == len(sample) == 12
    part_a = [row for row in sample if row["part"] == "A"]
    part_b = [row for row in sample if row["part"] == "B"]
    assert Counter(row["topic"] for row in part_a) == {"books": 1, "geography": 4, "films": 4}
    assert Counter(row["topic"] for row in part_b) == dict.fromkeys(TOPICS, 1)
    assert [fill[topic]["added"] for topic in TOPICS] == [0, 1, 1]
    assert sum(row["in_shared"] for row in part_a) == 3
    assert sum(row["in_shared"] for row in part_b) == 2
    for topic in ("geography", "films"):
        writers = Counter(row["writer"] for row in part_a if row["topic"] == topic)
        assert sorted(writers.values()) == [1, 1, 2]


def test_too_few_hard_names_stops_the_draw():
    rows, flags, settings = sample_fixture()
    flags = {qid: dict.fromkeys(values, False) for qid, values in flags.items()}
    with pytest.raises(ValueError, match="Part A needs 9 hard questions"):
        draw_test_sample(rows, flags, settings, np.random.default_rng(27))


def test_dev_sets_have_no_overlap_and_follow_quotas():
    rows = [
        {"id": f"{topic}-{index:02d}", "topic": topic, "complete_names": index != 0}
        for topic in TOPICS
        for index in range(23)
    ]
    settings = {"prompt_examples": 3, "trial": 30, "difficult": 30}
    drawn = draw_dev_splits(rows, TOPICS, settings, np.random.default_rng(42))
    assert len(drawn) == len({row["id"] for row in drawn}) == 63
    assert all(not row["id"].endswith("-00") for row in drawn)
    for split, size in settings.items():
        assert Counter(row["topic"] for row in drawn if row["split"] == split) == dict.fromkeys(
            TOPICS, size // len(TOPICS)
        )


def test_select_uses_full_export_and_records_hashes(tmp_path):
    test_questions, _, settings = sample_fixture()
    dev_questions = [
        {"id": f"dev-{topic}-{index}", "topic": topic, "complete_names": True}
        for topic in TOPICS for index in range(3)
    ]
    # Synthetic eligible questions and matching fake Wikidata entities.
    records = {}
    for number, row in enumerate(test_questions + dev_questions, start=1):
        qid = f"Q{number}"
        labels = {lang: f"{lang} {number}" for lang in LANGS}
        row.update(answer_qid=qid, answer_labels=labels)
        records[qid] = dict(entity(qid, labels), missing=False)

    class OfflineWikidata:
        counts = {"requests": 0, "failures": 0}

        def get_entities(self, qids):
            return {qid: records[qid] for qid in qids}

        def search(self, name, lang):
            return []

    source = tmp_path / "code/config/main.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps({
        "seed": 27,
        "languages": LANGS,
        "topics": {topic: topic for topic in TOPICS},
        "sample": settings,
        "dev_splits": {"prompt_examples": 3, "trial": 3, "difficult": 3},
        "http": {"wikidata_api": "https://example.invalid/w/api.php"},
        "paths": {
            "frozen": "data/frozen",
            "wikidata": "data/wikidata",
            "results": "results/main",
            "logs": "logs",
        },
    }), encoding="utf-8")
    config = load_config(source)
    paths = config.paths
    write_jsonl(paths["frozen"] / "eligible_test.jsonl", test_questions)
    write_jsonl(paths["frozen"] / "eligible_dev.jsonl", dev_questions)
    client = OfflineWikidata()
    fetch(config, limit=5, client=client)
    assert (paths["wikidata"] / "dry-run-both-5" / "MANIFEST.json").is_file()
    assert not (paths["wikidata"] / "MANIFEST.json").exists()
    fetch(config, client=client)
    select(config)

    manifest_path = paths["frozen"] / "MANIFEST.json"
    sample_path = paths["frozen"] / "test_sample.csv"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["counts"]["part"] == {"A": 9, "B": 3}
    assert manifest["counts"]["dev"] == 9
    assert manifest["outputs"][str(sample_path)] == sha256(sample_path)
    with sample_path.open(encoding="utf-8", newline="") as stream:
        assert len(list(csv.DictReader(stream))) == 12

    previous = sample_path.read_bytes()
    select(config)
    assert sample_path.read_bytes() == previous
