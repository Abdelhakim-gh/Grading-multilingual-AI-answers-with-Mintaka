"""Score the markers and resample whole questions to estimate uncertainty."""

from collections import defaultdict
from itertools import product

import numpy as np

from mgrade.runlog import read_jsonl

VERDICTS = {
    "correct": "accept", "wrong": "reject", "unsure": "undecided", "unparsed": "undecided",
    "accept": "accept", "reject": "reject", "undecided": "undecided",
}
MEASURES = ("wrong_accepted", "correct_rejected", "undecided", "definite", "model_calls", "seconds")


def cascade_mark(name_mark, model_mark):
    fallback = name_mark["verdict"] == "undecided"
    return {
        **model_mark,
        "marker": "m4",
        "method": "m4:" + model_mark["model"],
        "verdict": model_mark["verdict"] if fallback else name_mark["verdict"],
        "model_calls": model_mark["model_calls"] if fallback else 0,
        "seconds": name_mark["seconds"] + (model_mark["seconds"] if fallback else 0),
    }


def run_files(directory):
    items = sorted(directory.glob("answers_*.jsonl"))
    marks = [directory / "marks_m1.jsonl", directory / "marks_m2.jsonl"]
    marks.extend(sorted(directory.glob("marks_m3_*.jsonl")))
    return items, marks


def read_marks(paths):
    marks = []
    for path in paths:
        for row in read_jsonl(path):
            variant = row.get("model", row.get("rules", ""))
            method = ":".join(part for part in (row["marker"], variant) if part)
            model_call = row["marker"] == "m3"
            marks.append({
                **row, "method": method, "verdict": VERDICTS[row["verdict"]],
                "model_calls": len(row["attempts"]) if model_call else 0,
                "seconds": row["wall_seconds"] if model_call else row["cpu_seconds"],
            })
    return marks


def all_markers(marks):
    name_marks = {
        (row["item_id"], row["key_version"]): row
        for row in marks if row["method"] == "m2:rules_v1"
    }
    cascades = []
    for row in marks:
        if row["marker"] == "m3":
            key = row["item_id"], row["key_version"]
            if key not in name_marks:
                raise ValueError(f"No rules_v1 name mark for {key}.")
            cascades.append(cascade_mark(name_marks[key], row))
    return [*marks, *cascades]


def weighted_rates(records, measures, *, draws, seed):
    clusters = defaultdict(lambda: np.zeros(len(measures) + 1))
    for row in records:
        weight = row["weight"]
        clusters[row["question_id"]] += [weight, *(weight * row[name] for name in measures)]
    if not clusters:
        return {name: {"estimate": "", "lower": "", "upper": ""} for name in measures}
    values = np.array([clusters[key] for key in sorted(clusters)])
    totals = values.sum(axis=0)
    estimate = totals[1:] / totals[0] * 100
    rng = np.random.default_rng(seed)
    if draws < 1:
        raise ValueError("Bootstrap draws must be positive.")
    sampled = []
    for start in range(0, draws, 256):
        selection = rng.integers(len(values), size=(min(256, draws - start), len(values)))
        totals = values[selection].sum(axis=1)
        sampled.append(totals[:, 1:] / totals[:, :1] * 100)
    lower, upper = np.quantile(np.concatenate(sampled), [0.025, 0.975], axis=0)
    return {
        name: {"estimate": float(value), "lower": float(low), "upper": float(high)}
        for name, value, low, high in zip(measures, estimate, lower, upper)
    }


def mark_outcome(item, mark, *, weight):
    verdict = mark["verdict"]
    true = item["true_grade"]
    return {
        **item, "weight": weight, "method": mark["method"], "marker": mark["marker"],
        "model": mark.get("model", ""), "self_mark": (
            "self" if mark.get("model") == item.get("writer") else "other"
        ) if mark.get("model") and item.get("writer") else "all",
        "wrong_accepted": int(true == "wrong" and verdict == "accept"),
        "correct_rejected": int(true == "correct" and verdict == "reject"),
        "undecided": int(verdict == "undecided"), "definite": int(verdict != "undecided"),
        "model_calls": mark["model_calls"], "seconds": mark["seconds"],
    }


def metric_rows(outcomes, *, draws, seed):
    groups = defaultdict(list)
    for row in outcomes:
        for lang, topic, who in product(
            (row["lang"], "all"), (row["topic"], "all"), {row["self_mark"], "all"},
        ):
            groups[row["method"], row["marker"], row["model"], row["part"], lang, topic, who].append(row)
    result = []
    for (method, marker, model, part, lang, topic, who), rows in sorted(groups.items()):
        resolved = [row for row in rows if row["true_grade"] != "ambiguous"]
        stats = weighted_rates(resolved, MEASURES, draws=draws, seed=seed)
        for measure, values in stats.items():
            result.append({
                "method": method, "marker": marker, "model": model, "part": part,
                "lang": lang, "topic": topic, "self_mark": who, "measure": measure,
                "reviewed": len(rows), "ambiguous": len(rows) - len(resolved), **values,
            })
    return result


def h1_rows(outcomes, *, draws, seed, error_limit):
    baseline = {
        (row["item_id"], row["model"]): row for row in outcomes if row["marker"] == "m3"
    }
    differences = defaultdict(list)
    measures = ("extra_wrong_approvals", "model_calls_saved")
    for row in outcomes:
        if row["marker"] != "m4" or row["true_grade"] == "ambiguous" or row["part"] == "difficult":
            continue
        other = baseline[row["item_id"], row["model"]]
        differences[row["part"], row["model"]].append({
            **row,
            "extra_wrong_approvals": row["wrong_accepted"] - other["wrong_accepted"],
            "model_calls_saved": other["model_calls"] - row["model_calls"],
        })

    result = []
    for (part, model), rows in sorted(differences.items()):
        stats = weighted_rates(rows, measures, draws=draws, seed=seed)
        passed = (
            stats["extra_wrong_approvals"]["upper"] <= error_limit
            and stats["model_calls_saved"]["estimate"] > 0
        )
        for measure, values in stats.items():
            result.append({
                "part": part, "model": model, "reviewed": len(rows), "measure": measure,
                "error_limit_per_100": error_limit, "passes_prespecified_rule": passed, **values,
            })
    return result


def extra_test_rows(items, marks, *, version, alternate, draws, seed):
    variants = {}
    for row in marks:
        if row.get("prompt_version", version) in {version, alternate}:
            key = (row["item_id"], row["method"], row["key_version"], row.get("prompt_version", version))
            variants[key] = row["verdict"]
    groups = defaultdict(list)
    for (item_id, method, key, prompt), value in variants.items():
        item = items.get(item_id)
        if not item or not item.get("key_test"):
            continue
        accepted = item["true_grade"] == "correct"
        expected = "accept" if accepted else "reject"
        if prompt == version and key == "swap":
            test = "follows_swapped_key"
            outcome = value == ("reject" if accepted else "accept")
        elif prompt == version and key == "none":
            test = "correct_without_key"
            outcome = value == expected
        elif prompt == alternate and key == "real":
            test = "changes_with_prompt"
            original = variants.get((item_id, method, "real", version))
            if original is None:
                continue
            outcome = value != original
        else:
            continue
        for lang in (item["lang"], "all"):
            groups[method, lang, test].append({
                "question_id": item["question_id"], "weight": 1, "outcome": int(outcome),
            })
    return [
        {"method": method, "lang": lang, "test": test, "items": len(rows),
         "count": sum(row["outcome"] for row in rows),
         **weighted_rates(rows, ("outcome",), draws=draws, seed=seed)["outcome"]}
        for (method, lang, test), rows in sorted(groups.items())
    ]
