"""Marker results split by the frozen ambiguous-name flag (design section 3 amendment).

    python -m analysis.by_ambiguity      (from code/)

Each reviewed natural answer gets the group <part>-ambiguous or <part>-clear from
data/frozen/ambiguity_flags.csv (flag for that answer's language). Writes
results/main/by_ambiguity_metrics.csv and results/main/by_ambiguity_h1.csv.
"""
import csv

from mgrade.cli.score import H1_FIELDS, METRIC_FIELDS
from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.metrics import all_markers, h1_rows, mark_outcome, metric_rows, read_marks, run_files
from mgrade.runlog import read_jsonl


def main():
    config = load_config("config/main.yaml")
    paths = config.paths
    item_paths, mark_paths = run_files(paths["results"])
    with (paths["frozen"] / "ambiguity_flags.csv").open(encoding="utf-8") as stream:
        flags = {row["id"]: row for row in csv.DictReader(stream)}
    with (paths["review"] / "sheet_main.csv").open(encoding="utf-8") as stream:
        grades = {row["item_id"]: row["true_grade"].strip().lower() for row in csv.DictReader(stream)}
    with (paths["results"] / "review_weights.csv").open(encoding="utf-8") as stream:
        weights = {row["item_id"]: float(row["inclusion_probability"]) for row in csv.DictReader(stream)}
    natural = {row["item_id"]: row for path in item_paths for row in read_jsonl(path)}
    items = {}
    for key, grade in grades.items():
        item = natural[key]
        flag = flags[item["question_id"]][f"ambiguous_{item['lang']}"] == "True"
        items[key] = {**item, "true_grade": grade, "part": f"{item['part']}-{'ambiguous' if flag else 'clear'}"}
    version = config["ollama"]["prompt_version"]
    outcomes = [mark_outcome(items[row["item_id"]], row, weight=1 / weights[row["item_id"]])
                for row in all_markers(read_marks(mark_paths))
                if row["item_id"] in items and row["key_version"] == "real"
                and row.get("prompt_version", version) == version]
    boot = dict(draws=config["review"]["bootstrap_draws"], seed=config.seed)
    write_table(paths["results"] / "by_ambiguity_metrics.csv", metric_rows(outcomes, **boot), METRIC_FIELDS)
    write_table(paths["results"] / "by_ambiguity_h1.csv",
                h1_rows(outcomes, error_limit=config.data.get("h1_error_limit_per_100", 1.0), **boot), H1_FIELDS)
    from collections import Counter
    print(Counter(item["part"] for item in items.values()))


if __name__ == "__main__":
    main()
