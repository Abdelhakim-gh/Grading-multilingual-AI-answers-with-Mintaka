"""H1 with the review answers whose Mintaka key the judge doubted set aside (graded ambiguous).

    python analysis/sensitivity_keys.py

Writes results/main/h1_sensitivity_doubtful_keys.csv. Doubtful = the judge's note says the key
is wrong or doubtful (the same text pattern is used throughout).
"""
import csv
from pathlib import Path
import re

from mgrade.cli.score import H1_FIELDS
from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.metrics import all_markers, h1_rows, mark_outcome, read_marks, run_files
from mgrade.runlog import read_jsonl

PATTERN = re.compile(r"\bkey\b.*(wrong|doubt|incorrect|outdated|broken|not the|questionable|disput|arguabl)"
                     r"|(wrong|doubt|incorrect|outdated|questionable|disput)\w*.*\bkey\b", re.I)


def main():
    config = load_config("config/main.yaml")
    paths = config.paths
    item_paths, mark_paths = run_files(paths["results"])
    with (paths["review"] / "sheet_main.csv").open(encoding="utf-8") as stream:
        sheet = list(csv.DictReader(stream))
    doubtful = {row["item_id"] for row in sheet if PATTERN.search(row["note"])}
    grades = {row["item_id"]: ("ambiguous" if row["item_id"] in doubtful else row["true_grade"].strip().lower())
              for row in sheet}
    with (paths["results"] / "review_weights.csv").open(encoding="utf-8") as stream:
        weights = {row["item_id"]: float(row["inclusion_probability"]) for row in csv.DictReader(stream)}
    natural = {row["item_id"]: row for path in item_paths for row in read_jsonl(path)}
    items = {key: {**natural[key], "true_grade": grade} for key, grade in grades.items()}
    version = config["ollama"]["prompt_version"]
    outcomes = [mark_outcome(items[row["item_id"]], row, weight=1 / weights[row["item_id"]])
                for row in all_markers(read_marks(mark_paths))
                if row["item_id"] in items and row["key_version"] == "real"
                and row.get("prompt_version", version) == version]
    rows = h1_rows(outcomes, error_limit=config.data.get("h1_error_limit_per_100", 1.0),
                   draws=config["review"]["bootstrap_draws"], seed=config.seed)
    out = paths["results"] / "h1_sensitivity_doubtful_keys.csv"
    write_table(out, rows, H1_FIELDS)
    print(f"set aside {len(doubtful)} answers: {sorted(doubtful)}")
    for row in rows:
        print(row["part"], row["model"], row["measure"], row["passes_prespecified_rule"],
              round(row["estimate"], 2), round(row["lower"], 2), round(row["upper"], 2))


if __name__ == "__main__":
    main()
