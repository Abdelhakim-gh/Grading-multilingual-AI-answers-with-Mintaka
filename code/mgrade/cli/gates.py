"""Check the trial quality, GPU time and author review time."""

import argparse
from statistics import mean

from mgrade.cli.difficult import rows
from mgrade.config import load_config
from mgrade.metrics import run_files
from mgrade.runlog import atomic_text, read_jsonl, run_log, write_json


def assess(settings, measurements):
    rules = (
        ("marker_first", "marker_parse_first_try"),
        ("marker_after_retry", "marker_parse_after_retry"),
        ("writer_short_right_language", "writer_short_name_in_lang"),
        ("wikidata_coverage", "wikidata_coverage"),
    )
    quality = {
        key: None if measurements[key] is None else measurements[key] >= settings[threshold]
        for key, threshold in rules
    }
    quality["wikidata_lookalikes_present"] = measurements["wikidata_lookalikes_present"]
    duration = measurements["seconds_per_call"]
    if duration is None:
        speed = "pending"
    elif duration <= settings.get("full_call_seconds", 5.5):
        speed = "full"
    elif duration <= settings.get("shared_call_seconds", 7.4):
        speed = "shared"
    else:
        speed = "retime"
    author_hours = measurements["author_hours_projected"]
    if settings.get("checker") == "graders":
        # Gate 3 limits checking time; it does not apply when the graders set the true grade.
        review_size = 300
    else:
        review_size = (
            None if author_hours is None else 250 if author_hours > settings["author_hours_cap"] else 300
        )
    if False in quality.values():
        decision = "fix_and_retime"
    elif None in quality.values() or speed == "pending" or review_size is None:
        decision = "pending"
    else:
        decision = speed
    return {"quality": quality, "speed": speed, "review_size": review_size, "decision": decision}


def _author_measurements(review_path, weights_path, review_seconds, planned_checks):
    if not review_path.exists():
        return None, None
    sheet = rows(review_path)
    if not sheet:
        return None, None
    yes = {"yes", "y", "true", "1"}
    no = {"no", "n", "false", "0"}
    judgement = [
        (row["answer_in_lang"].strip().lower(), row["short_name"].strip().lower())
        for row in sheet
    ]
    writer_rate = None
    if all(lang in yes | no and short in yes | no for lang, short in judgement):
        by_id = {row["item_id"]: float(row["inclusion_probability"]) for row in rows(weights_path)}
        weights = [1 / by_id[row["item_id"]] for row in sheet]
        writer_rate = sum(
            weight for weight, (lang, short) in zip(weights, judgement)
            if lang in yes and short in yes
        ) / sum(weights)
    if review_seconds is None and all(row["check_seconds"].strip() for row in sheet):
        review_seconds = sum(float(row["check_seconds"]) for row in sheet)
    hours = None if review_seconds is None else review_seconds / len(sheet) * planned_checks / 3600
    return writer_rate, hours


def run(config, *, review_seconds=None):
    paths = config.paths
    if config["run_name"] != "trial":
        raise ValueError("The trial gates require the trial config.")
    if review_seconds is not None and review_seconds <= 0:
        raise ValueError("Review duration must be positive.")
    result = paths["results"]
    writers, marker_paths = run_files(result)
    marker_paths = [path for path in marker_paths if path.name.startswith("marks_m3_")]
    entity_path = paths["wikidata"] / "entities.jsonl"
    sheet = paths["review"] / "sheet_trial.csv"
    weights = result / "review_weights.csv"
    json_path = result / "gates.json"
    md_path = result / "gates.md"
    inputs = [*writers, *marker_paths, entity_path, sheet, weights]
    with run_log("gates", config, inputs=inputs, outputs=[json_path, md_path]) as counts:
        outputs = [row for path in writers for row in read_jsonl(path)]
        markers = [row for path in marker_paths for row in read_jsonl(path)]
        calls = [attempt["wall_seconds"] for row in outputs + markers for attempt in row["attempts"]]
        entities = {row["qid"]: row for row in read_jsonl(entity_path)}
        expected = {row["key_qid"] for row in outputs}
        coverage = (
            sum(key in entities and not entities[key]["missing"] for key in expected) / len(expected)
            if expected else None
        )
        marker_count = len(markers)
        writer_rate, hours = _author_measurements(
            sheet, weights, review_seconds, config["gates"].get("planned_author_checks", 600),
        )
        measurements = {
            "marker_first": (sum(row["retry_count"] == 0 for row in markers) / marker_count
                             if marker_count else None),
            "marker_after_retry": (sum(row["verdict"] != "unparsed" for row in markers) / marker_count
                                   if marker_count else None),
            "writer_short_right_language": writer_rate,
            "wikidata_coverage": coverage,
            "wikidata_lookalikes_present": any(row["role"] == "lookalike" for row in entities.values()),
            "seconds_per_call": mean(calls) if calls else None,
            "author_hours_projected": hours,
        }
        outcome = assess(config["gates"], measurements)
        report = {"measurements": measurements, **outcome}
        write_json(json_path, report)
        decision = {
            "pending": "Waiting for the remaining trial measurements.",
            "fix_and_retime": "A quality check failed. Fix the trial setup and retime on new dev questions.",
            "full": "The measured trial time supports the full design.",
            "shared": "The measured trial time supports the shared design.",
            "retime": "The measured calls are too slow. Check the settings and retime before the main run.",
        }[outcome["decision"]]
        with atomic_text(md_path) as stream:
            stream.write(f"# Trial checks\n\n{decision}\n\n")
            for label, value in measurements.items():
                display = "pending" if value is None else f"{value:.4g}" if type(value) is float else value
                stream.write(f"- {label.replace('_', ' ').capitalize()} is {display}.\n")
            if outcome["review_size"] is not None:
                stream.write(f"- Main review size is {outcome['review_size']} answers.\n")
        counts.update(writer_answers=len(outputs), model_marks=marker_count, model_calls=len(calls))
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--review-seconds", type=float)
    args = parser.parse_args()
    run(load_config(args.config), review_seconds=args.review_seconds)


if __name__ == "__main__":
    main()
