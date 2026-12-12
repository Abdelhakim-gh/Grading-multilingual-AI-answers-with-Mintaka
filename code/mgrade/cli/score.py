"""Score saved markers against the blind review and the confirmed difficult answers."""

import argparse
from pathlib import Path

from mgrade.cli.difficult import rows
from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.metrics import (
    all_markers, extra_test_rows, h1_rows, mark_outcome, metric_rows, read_marks, run_files,
)
from mgrade.runlog import read_jsonl, run_log

METRIC_FIELDS = (
    "method", "marker", "model", "part", "lang", "topic", "self_mark", "measure",
    "reviewed", "ambiguous", "estimate", "lower", "upper",
)
H1_FIELDS = (
    "part", "model", "reviewed", "measure", "error_limit_per_100",
    "passes_prespecified_rule", "estimate", "lower", "upper",
)
EXTRA_FIELDS = ("method", "lang", "test", "items", "count", "estimate", "lower", "upper")


def run(config, *, review_path=None, difficult_path=None):
    paths = config.paths
    result = paths["results"]
    item_paths, mark_paths = run_files(result)
    if review_path is None:
        review_path = paths["review"] / f"sheet_{config['run_name']}.csv"
    if difficult_path is None:
        difficult_path = paths["frozen"] / "difficult.jsonl"
    weights_path = result / "review_weights.csv"
    metric_path = result / "marker_metrics.csv"
    h1_path = result / "h1_comparison.csv"
    extra_path = result / "key_and_wording_tests.csv"
    inputs = [*item_paths, *mark_paths, review_path, weights_path, difficult_path]
    with run_log("score", config, inputs=inputs, outputs=[metric_path, h1_path, extra_path]) as counts:
        reviewed = {row["item_id"]: row["true_grade"].strip().lower() for row in rows(review_path)}
        weights = {
            row["item_id"]: float(row["inclusion_probability"]) for row in rows(weights_path)
        }
        if reviewed.keys() != weights.keys():
            raise ValueError("Review IDs must match the original blind sample.")
        if any(value not in {"correct", "wrong", "ambiguous"} for value in reviewed.values()):
            raise ValueError("Enter correct, wrong or ambiguous for every reviewed answer.")
        if any(value <= 0 or value > 1 for value in weights.values()):
            raise ValueError("Review probabilities must be above zero and at most one.")
        natural = {row["item_id"]: row for path in item_paths for row in read_jsonl(path)}
        items = {key: {**natural[key], "true_grade": grade} for key, grade in reviewed.items()}
        if difficult_path.is_file():
            items.update({row["item_id"]: row for row in read_jsonl(difficult_path)})
        version = config["ollama"]["prompt_version"]
        marks = all_markers(read_marks(mark_paths))
        outcomes = [
            mark_outcome(items[row["item_id"]], row, weight=1 / weights.get(row["item_id"], 1))
            for row in marks
            if row["item_id"] in items and row["key_version"] == "real"
            and row.get("prompt_version", version) == version
        ]
        count_ids = {row["item_id"] for row in outcomes}
        if reviewed.keys() - count_ids:
            raise ValueError("One or more reviewed answers have no marks for the selected prompt.")
        bootstrap = {"draws": config["review"]["bootstrap_draws"], "seed": config.seed}
        metrics = metric_rows(outcomes, **bootstrap)
        limit = config.data.get("h1_error_limit_per_100", 1.0)
        h1 = h1_rows(outcomes, error_limit=limit, **bootstrap)
        extra = extra_test_rows(items, marks, version=version, alternate=version + "b", **bootstrap)
        write_table(metric_path, metrics, METRIC_FIELDS)
        write_table(h1_path, h1, H1_FIELDS)
        write_table(extra_path, extra, EXTRA_FIELDS)
        counts.update(reviewed=len(reviewed), outcomes=len(outcomes), metric_rows=len(metrics))
    return metric_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--difficult", type=Path)
    args = parser.parse_args()
    run(load_config(args.config), review_path=args.review, difficult_path=args.difficult)


if __name__ == "__main__":
    main()
