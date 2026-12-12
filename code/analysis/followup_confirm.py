"""Confirmatory follow-up tests H1', H1 replication and H4 (plans/04-followup-plan.md section 4).

    cd code && .venv/Scripts/python.exe -m analysis.followup_confirm

Inputs: review/sheet_followup.csv (grades of G1 and G2: Grader A for main-run rows, Grader B for hold-out rows), review/sheet_main.csv (the 42 main
acceptances already graded, combined check only), review/error_types_holdout.csv (Grader B error types),
results/main and results/holdout marks, data/frozen/ambiguity_flags.csv.
Hold-out answers that no marker accepted are not graded; they cannot be wrong approvals.
Writes results/holdout/followup_confirm.csv.
"""
import csv
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

import numpy as np

from mgrade.metrics import all_markers, read_marks, run_files

STUDY = Path(__file__).resolve().parents[2]
MODELS = ("gemma", "qwen", "aya")
LANGS = ("en", "fr", "ar", "de", "es")
DRAWS, SEED = 10000, 20261123
H1_LIMIT, H4A_LIMIT, H4B_LIMIT = 1.0, 25.0, 2.0


def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def clopper_pearson_upper(wrong, n, alpha=0.05):
    """One-sided upper bound: the p with P(X <= wrong | n, p) = alpha (bisection)."""
    if n == 0:
        return float("nan")
    if wrong == n:
        return 1.0

    def cdf(p):
        return sum(math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(wrong + 1))
    low, high = 0.0, 1.0
    for _ in range(100):
        mid = (low + high) / 2
        low, high = (mid, high) if cdf(mid) > alpha else (low, mid)
    return high


def bootstrap(records, numerator, denominator=None, *, draws=DRAWS, seed=SEED):
    """Ratio estimate x100 with a 95% bootstrap range over questions. records: (question, num, den)."""
    clusters = defaultdict(lambda: np.zeros(2))
    for question, num, den in records:
        clusters[question] += (num, den)
    values = np.array([clusters[q] for q in sorted(clusters)])
    total = values.sum(axis=0)
    estimate = total[0] / total[1] * 100
    rng = np.random.default_rng(seed)
    sampled = values[rng.integers(len(values), size=(draws, len(values)))].sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = sampled[:, 0] / sampled[:, 1] * 100
    low, high = np.nanquantile(ratio, [0.025, 0.975])
    return float(estimate), float(low), float(high)


def difference(records, *, draws=DRAWS, seed=SEED):
    """records: (question, group 1 or 0, value). Rate(group 1) - rate(group 0), x100, bootstrap by question."""
    clusters = defaultdict(lambda: np.zeros(4))
    for question, group, value in records:
        clusters[question] += (value * group, group, value * (1 - group), 1 - group)
    values = np.array([clusters[q] for q in sorted(clusters)])

    def diff(t):
        return (t[..., 0] / t[..., 1] - t[..., 2] / t[..., 3]) * 100
    estimate = diff(values.sum(axis=0))
    rng = np.random.default_rng(seed)
    with np.errstate(invalid="ignore", divide="ignore"):
        sampled = diff(values[rng.integers(len(values), size=(draws, len(values)))].sum(axis=1))
    low, high = np.nanquantile(sampled, [0.025, 0.975])
    return float(estimate), float(low), float(high)


def marks_by_item(run):
    _, mark_paths = run_files(STUDY / "results" / run)
    out = defaultdict(dict)
    for m in all_markers(read_marks(mark_paths)):
        if m["item_id"].endswith(":nat") and m["key_version"] == "real":
            out[m["item_id"]][m["method"]] = m
    return out


def main():
    graded = {r["item_id"]: r for r in rows(STUDY / "review" / "sheet_followup.csv")}
    main_sheet = {r["item_id"]: r for r in rows(STUDY / "review" / "sheet_main.csv")}
    out = []

    def add(test, group, measure, n, estimate, lower="", upper="", rule="", passes=""):
        out.append({"test": test, "group": group, "measure": measure, "n": n, "estimate": estimate,
                    "lower": lower, "upper": upper, "rule": rule, "passes": passes})

    # H1': wrong share among name-check acceptances
    pooled = []
    for run in ("main", "holdout"):
        marks = marks_by_item(run)
        accepted = [i for i, m in marks.items() if m["m2:rules_v1"]["verdict"] == "accept"]
        fresh = [i for i in accepted if i not in main_sheet] if run == "main" else accepted
        missing = [i for i in fresh if i not in graded]
        if missing:
            raise ValueError(f"{len(missing)} {run} acceptances have no follow-up grade")
        grades = Counter(graded[i]["true_grade"] for i in fresh)
        recs = [(i.split(":")[0], int(graded[i]["true_grade"] == "wrong"), 1)
                for i in fresh if graded[i]["true_grade"] != "ambiguous"]
        pooled += recs
        n, wrong = len(recs), grades["wrong"]
        add("H1prime", run, "wrong_share_of_acceptances", n, *bootstrap(recs, None))
        add("H1prime", run, "grades", len(fresh), json.dumps(dict(grades)))
        if run == "main":
            old = [i for i in accepted if i in main_sheet]
            add("H1prime", "main_already_graded", "grades", len(old),
                json.dumps(dict(Counter(main_sheet[i]["true_grade"] for i in old))))
    n, wrong = len(pooled), sum(r[1] for r in pooled)
    upper = clopper_pearson_upper(wrong, n) * 100
    add("H1prime", "confirmatory_pool", "wrong_share_of_acceptances", n, round(100 * wrong / n, 3), "",
        round(upper, 3), "one-sided 95% Clopper-Pearson upper <= 1.0%", upper <= H1_LIMIT)
    add("H1prime", "confirmatory_pool", "bootstrap_by_question", n, *bootstrap(pooled, None))

    # Hold-out truth: graded answers; answers no marker accepted cannot be wrong approvals
    marks = marks_by_item("holdout")
    with (STUDY / "data" / "frozen" / "ambiguity_flags.csv").open(encoding="utf-8") as stream:
        flags = {r["id"]: r for r in csv.DictReader(stream)}
    truth = {}
    for item_id, m in marks.items():
        anyone = any(v["verdict"] == "accept" for v in m.values())
        if anyone and item_id not in graded:
            raise ValueError(f"Accepted hold-out answer without a grade: {item_id}")
        truth[item_id] = graded[item_id]["true_grade"] if item_id in graded else "not_accepted"

    # H1 replication
    for model in MODELS:
        recs_extra, recs_saved = [], []
        for item_id, m in marks.items():
            if truth[item_id] == "ambiguous":
                continue
            wrong = truth[item_id] == "wrong"
            m3, m4 = m[f"m3:{model}"], m[f"m4:{model}"]
            q = item_id.split(":")[0]
            recs_extra.append((q, int(wrong and m4["verdict"] == "accept") - int(wrong and m3["verdict"] == "accept"), 1))
            recs_saved.append((q, m3["model_calls"] - m4["model_calls"], 1))
        est = bootstrap(recs_extra, None)
        add("H1_replication", model, "extra_wrong_approvals", len(recs_extra), *est,
            "upper <= 1.0 per 100 and calls saved > 0", est[2] <= H1_LIMIT and bootstrap(recs_saved, None)[0] > 0)
        add("H1_replication", model, "model_calls_saved", len(recs_saved), *bootstrap(recs_saved, None))
        for method in (f"m3:{model}", f"m4:{model}"):
            recs = [(i.split(":")[0], int(truth[i] == "wrong" and marks[i][method]["verdict"] == "accept"), 1)
                    for i in marks if truth[i] != "ambiguous"]
            add("holdout_rates", method, "wrong_accepted", len(recs), *bootstrap(recs, None))
    for method in ("m1", "m2:exact", "m2:rules_v1"):
        recs = [(i.split(":")[0], int(truth[i] == "wrong" and marks[i][method]["verdict"] == "accept"), 1)
                for i in marks if truth[i] != "ambiguous"]
        add("holdout_rates", method, "wrong_accepted", len(recs), *bootstrap(recs, None))

    # H4a: error types of wrong answers accepted by at least one M3 model
    types_path = STUDY / "review" / "error_types_holdout.csv"
    types = {r["item_id"]: r["error_type"] for r in rows(types_path)} if types_path.exists() else {}
    target = [i for i in marks if truth[i] == "wrong" and any(marks[i][f"m3:{x}"]["verdict"] == "accept" for x in MODELS)]
    if types:
        missing = [i for i in target if i not in types]
        if missing:
            raise ValueError(f"{len(missing)} wrong accepted answers have no error type")
        counts = Counter(types[i] for i in target)
        add("H4a", "all", "type_counts", len(target), json.dumps(dict(counts)))
        recs = [(i.split(":")[0], int(types[i] == "lookalike"), 1) for i in target if types[i] != "key_doubt"]
        est = bootstrap(recs, None)
        add("H4a", "all", "lookalike_share", len(recs), *est, "upper < 25%", est[2] < H4A_LIMIT)
        for lang in LANGS:
            add("H4a", lang, "type_counts", sum(i.split(":")[1] == lang for i in target),
                json.dumps(dict(Counter(types[i] for i in target if i.split(":")[1] == lang))))
    else:
        add("H4a", "all", "waiting_for_error_types", len(target), "")

    # H4b: ambiguous minus clear, M3 wrong approvals, pooled over models
    def amb(item_id):
        q, lang, _ = item_id.split(":")
        return int(flags[q][f"ambiguous_{lang}"] == "True")
    for model in (*MODELS, "pooled"):
        recs = [(i.split(":")[0], amb(i), int(truth[i] == "wrong" and marks[i][f"m3:{x}"]["verdict"] == "accept"))
                for i in marks if truth[i] != "ambiguous" for x in (MODELS if model == "pooled" else (model,))]
        est = difference(recs)
        add("H4b", model, "ambiguous_minus_clear_wrong_accepted", len(recs), *est,
            "upper < +2.0 per 100 (pooled)" if model == "pooled" else "",
            est[2] < H4B_LIMIT if model == "pooled" else "")
    add("H4b", "flag", "ambiguous_answers", sum(amb(i) for i in marks), len(marks))

    with (STUDY / "results" / "holdout" / "followup_confirm.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    for row in out:
        print(row)


if __name__ == "__main__":
    main()
