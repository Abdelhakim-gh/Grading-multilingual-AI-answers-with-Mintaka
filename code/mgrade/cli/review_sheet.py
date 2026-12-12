"""Draw and save a blind review sheet from the natural-answer marks."""

import argparse

from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.metrics import read_marks, run_files
from mgrade.review import REVIEW_FIELDS, WEIGHT_FIELDS, draw_review
from mgrade.runlog import read_jsonl, run_log


def run(config):
    paths = config.paths
    name = config["run_name"]
    item_paths, mark_paths = run_files(paths["results"])
    sheet = paths["review"] / f"sheet_{name}.csv"
    calibration_path = paths["review"] / f"calibration_{name}.csv"
    weights_path = paths["results"] / "review_weights.csv"
    if sheet.exists() or calibration_path.exists():
        raise FileExistsError(f"Review files already exist for {name}.")
    with run_log(
        "review_sheet", config, inputs=[*item_paths, *mark_paths],
        outputs=[sheet, calibration_path, weights_path],
    ) as counts:
        items = [row for path in item_paths for row in read_jsonl(path)]
        version = config["ollama"]["prompt_version"]
        marks = [
            row for row in read_marks(mark_paths)
            if row["key_version"] == "real" and row.get("prompt_version", version) == version
        ]
        by_item = {}
        for row in marks:
            methods = by_item.setdefault(row["item_id"], set())
            if row["method"] in methods:
                raise ValueError(f"Duplicate mark for {row['item_id']} and {row['method']}.")
            methods.add(row["method"])
        baseline = {"m1", "m2:exact", "m2:rules_v1"}
        shared = config["ollama"].get("design") == "shared"
        for item in items:
            models = ("qwen",) if shared and not item["in_shared"] else config["ollama"]["models"]
            expected = baseline | {f"m3:{model}" for model in models}
            if by_item.get(item["item_id"]) != expected:
                raise ValueError(f"Incomplete marker set for {item['item_id']}.")
        review, weights, calibration = draw_review(items, marks, config["review"], config.seed)
        write_table(sheet, review, REVIEW_FIELDS)
        write_table(calibration_path, calibration, REVIEW_FIELDS)
        write_table(weights_path, weights, WEIGHT_FIELDS)
        counts.update(reviewed_items=len(review), calibration_items=len(calibration))
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    run(load_config(args.config))


if __name__ == "__main__":
    main()
