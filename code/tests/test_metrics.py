"""Check stratified weights, question-level resampling and the trial thresholds."""

import csv
import json

import pytest

from mgrade.cli.gates import assess
from mgrade.cli.review_sheet import run as build_review
from mgrade.cli.score import run as score
from mgrade.cli.score_names import run as score_names
from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.metrics import cascade_mark, extra_test_rows, h1_rows, weighted_rates
from mgrade.review import REVIEW_FIELDS, draw_review
from mgrade.runlog import read_jsonl, write_jsonl


def test_stratified_weights_recover_the_full_example_rate():
    items = [
        {"item_id": str(number), "key_qid": "Q1", "key_label": "Example",
         "question": "Which answer?", "answer": "Example", "lang": "en"}
        for number in range(10)
    ]
    marks = [
        {"item_id": item["item_id"], "method": method,
         "verdict": "accept" if method == "m1" or number < 8 else "reject"}
        for number, item in enumerate(items)
        for method in ("m1", "m2:exact")
    ]
    settings = {"sample_size": 4, "min_all_agree_share": 0.25}
    review, weights, calibration = draw_review(items, marks, settings, seed=1)
    assert len(review) == len(calibration) == 4
    assert all("verdict" not in row and "pattern" not in row for row in review)
    sample = [
        {"question_id": row["item_id"], "weight": 1 / row["inclusion_probability"],
         "disagreement": int(row["stratum"] == "disagree")}
        for row in weights
    ]
    estimates = weighted_rates(sample, ("disagreement",), draws=100, seed=1)
    assert estimates["disagreement"]["estimate"] == 20


def test_question_cluster_bootstrap_preserves_paired_language_rows():
    paired = [
        {"question_id": qid, "weight": 1, "error": value}
        for qid in ("x", "y", "z") for value in (0, 1)
    ]
    estimates = weighted_rates(paired, ("error",), draws=200, seed=51)
    assert estimates["error"] == {"estimate": 50, "lower": 50, "upper": 50}


def test_fallback_cost_reuses_only_the_calls_needed():
    baseline = {"model": "qwen", "model_calls": 2, "seconds": 4, "verdict": "reject"}
    name = {"seconds": 0.125, "verdict": "undecided"}
    fallback = cascade_mark(name, baseline)
    assert (fallback["verdict"], fallback["model_calls"], fallback["seconds"]) == ("reject", 2, 4.125)
    local = cascade_mark({**name, "verdict": "accept"}, baseline)
    assert (local["verdict"], local["model_calls"], local["seconds"]) == ("accept", 0, 0.125)


def test_h1_uses_part_specific_paired_differences():
    results = []
    for part, new_errors in (("A", 1), ("B", 0)):
        item = {
            "item_id": part, "question_id": part, "true_grade": "wrong", "weight": 1,
            "part": part, "model": "qwen", "wrong_accepted": 0, "model_calls": 1,
        }
        results.append({**item, "marker": "m3"})
        results.append({**item, "marker": "m4", "wrong_accepted": new_errors, "model_calls": 0})
    rows = h1_rows(results, draws=20, seed=7, error_limit=1)
    summary = {row["part"]: row for row in rows if row["measure"] == "extra_wrong_approvals"}
    assert summary["A"]["estimate"] == 100
    assert not summary["A"]["passes_prespecified_rule"]
    assert summary["B"]["estimate"] == 0
    assert summary["B"]["passes_prespecified_rule"]


def test_extra_tests_compare_the_saved_key_and_prompt_versions():
    items = {"i": {"key_test": True, "true_grade": "wrong", "lang": "en", "question_id": "q"}}
    marks = [
        {"item_id": "i", "method": "m3:qwen", "key_version": key, "prompt_version": version,
         "verdict": verdict}
        for key, version, verdict in (
            ("real", "v0", "reject"), ("none", "v0", "undecided"),
            ("swap", "v0", "accept"), ("real", "v0b", "accept"),
        )
    ]
    tests = {
        row["test"]: row["estimate"]
        for row in extra_test_rows(items, marks, version="v0", alternate="v0b", draws=20, seed=7)
        if row["lang"] == "en"
    }
    assert tests == {"changes_with_prompt": 100, "correct_without_key": 0, "follows_swapped_key": 100}


@pytest.mark.parametrize("seconds,expected", [(5.5, "full"), (5.5001, "shared"), (7.4, "shared"), (7.4001, "retime")])
def test_trial_gate_edges(seconds, expected):
    settings = {
        "marker_parse_first_try": 0.95, "marker_parse_after_retry": 0.99,
        "writer_short_name_in_lang": 0.9, "wikidata_coverage": 0.95,
        "author_hours_cap": 15,
    }
    measurements = {
        "marker_first": 0.95, "marker_after_retry": 0.99,
        "writer_short_right_language": 0.9, "wikidata_coverage": 0.95,
        "wikidata_lookalikes_present": True, "seconds_per_call": seconds, "author_hours_projected": 15,
    }
    gates = assess(settings, measurements)
    assert gates["decision"] == expected
    assert gates["review_size"] == 300
    assert assess(settings, {**measurements, "author_hours_projected": 15.01})["review_size"] == 250
    assert assess(settings, {**measurements, "writer_short_right_language": 0.89})["decision"] == "fix_and_retime"
    assert assess(settings, {**measurements, "writer_short_right_language": None})["decision"] == "pending"


def test_saved_markers_review_and_score_work_together(tmp_path):
    source = tmp_path / "code/config/trial.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(json.dumps({
        "seed": 27, "run_name": "trial", "languages": ["en"],
        "ollama": {"prompt_version": "v0", "models": {"qwen": "test"}},
        "names": {"rules": ["exact", "rules_v1"], "cross_language_labels": False},
        "review": {"sample_size": 2, "min_all_agree_share": 0.25, "bootstrap_draws": 20},
        "paths": {
            "results": "results/trial", "review": "review", "frozen": "data/frozen",
            "logs": "logs", "wikidata": "data/wikidata",
        },
    }), encoding="utf-8")
    config = load_config(source)
    path = config.paths
    answers = [
        {"item_id": f"{qid}:en:nat", "question_id": qid, "part": "trial", "topic": "geography",
         "lang": "en", "writer": "qwen", "key_qid": "Q1", "key_label": "Moldova",
         "question": "Which country?", "answer": answer, "key_version": "real"}
        for qid, answer in (("a", "Moldova"), ("b", "France"))
    ]
    write_jsonl(path["wikidata"] / "entities.jsonl", [
        {"qid": "Q1", "labels": {"en": "Moldova"}, "aliases": {}},
        {"qid": "Q2", "labels": {"en": "France"}, "aliases": {}},
    ])
    answers_path = path["results"] / "answers_qwen.jsonl"
    write_jsonl(answers_path, answers)
    score_names(config, answers_path)
    write_jsonl(path["results"] / "marks_m3_qwen.jsonl", [
        {**row, "method": "m3:qwen", "marker": "m3", "model": "qwen", "prompt_version": "v0",
         "verdict": "correct", "wall_seconds": 1, "attempts": [{"wall_seconds": 1}]}
        for row in answers
    ])
    review_path = build_review(config)
    with review_path.open(encoding="utf-8", newline="") as stream:
        review = list(csv.DictReader(stream))
    for row in review:
        row["true_grade"] = "correct" if row["answer"] == "Moldova" else "wrong"
    filled = review_path.with_name("filled.csv")
    write_table(filled, review, REVIEW_FIELDS)
    score(config, review_path=filled)
    with (path["results"] / "h1_comparison.csv").open(encoding="utf-8", newline="") as stream:
        comparisons = {row["measure"]: float(row["estimate"]) for row in csv.DictReader(stream)}
    assert comparisons == {"extra_wrong_approvals": -50, "model_calls_saved": 100}
