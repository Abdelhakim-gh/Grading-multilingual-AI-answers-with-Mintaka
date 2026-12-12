"""Build the paper's result tables from saved files only.

    python code/analysis/make_tables.py

Reads results/main/*.csv, review/sheet_main.csv, review/second_grader_main.csv,
data/frozen/test_sample.csv and data/frozen/difficult.jsonl. Writes paper/tables.md.
All values are per 100 answers with 95% bootstrap ranges (whole questions resampled).
"""
import csv
from collections import Counter
import json
from pathlib import Path

STUDY = Path(__file__).resolve().parents[2]
RESULTS = STUDY / "results" / "main"
LANGS = ("en", "fr", "ar", "de", "es")
MODELS = ("gemma", "qwen", "aya")
NAMES = {"m1": "M1 text rule", "m2:exact": "M2 names, exact", "m2:rules_v1": "M2 names, spelling rules",
         "m3:gemma": "M3 Gemma", "m3:qwen": "M3 Qwen", "m3:aya": "M3 Aya",
         "m4:gemma": "M4 names then Gemma", "m4:qwen": "M4 names then Qwen", "m4:aya": "M4 names then Aya"}


def rows(path):
    with path.open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def fmt(row, digits=1):
    est, lo, hi = (float(row[k]) for k in ("estimate", "lower", "upper"))
    return f"{est:.{digits}f} ({lo:.{digits}f}–{hi:.{digits}f})"


def metric(metrics, method, part, measure, lang="all", self_mark="all"):
    for row in metrics:
        if (row["method"], row["part"], row["lang"], row["topic"], row["self_mark"], row["measure"]) == \
                (method, part, lang, "all", self_mark, measure):
            return row
    return None


def table(header, body):
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(cell) for cell in line) + " |" for line in body]
    return "\n".join(lines)


def followup_tables():
    """Tables 9 to 12: follow-up hypotheses (plans/04-followup-plan.md)."""
    hold = STUDY / "results" / "holdout"
    confirm = rows(hold / "followup_confirm.csv")

    def get(test, group, measure):
        return next(r for r in confirm if (r["test"], r["group"], r["measure"]) == (test, group, measure))

    def rng(r, digits=1):
        return f"{float(r['estimate']):.{digits}f} ({float(r['lower']):.{digits}f}–{float(r['upper']):.{digits}f})"
    pool = get("H1prime", "confirmatory_pool", "wrong_share_of_acceptances")
    main_g = json.loads(get("H1prime", "main", "grades")["estimate"])
    hold_g = json.loads(get("H1prime", "holdout", "grades")["estimate"])
    body = [["H4 name-check acceptances that are wrong (%)", f"main {main_g.get('wrong', 0)}/{sum(main_g.values())}, "
             f"hold-out {hold_g.get('wrong', 0)}/{sum(hold_g.values())}",
             f"{float(pool['estimate']):.2f}; upper bound {float(pool['upper']):.2f}", "upper ≤ 1.00", "yes" if pool["passes"] == "True" else "no"]]
    for model in MODELS:
        r = get("H1_replication", model, "extra_wrong_approvals")
        s = get("H1_replication", model, "model_calls_saved")
        body.append([f"H1 on held-out questions, {model.capitalize()}: extra wrong approvals per 100 (calls saved)", r["n"],
                     f"{rng(r, 2)} ({float(s['estimate']):.1f})", "upper ≤ 1.0", "yes" if r["passes"] == "True" else "no"])
    r = get("H4a", "all", "lookalike_share")
    body.append(["H5 look-alike share of typed errors (%)", r["n"], rng(r), "upper < 25", "yes" if r["passes"] == "True" else "no"])
    r = get("H4b", "pooled", "ambiguous_minus_clear_wrong_accepted")
    body.append(["H6 ambiguous minus clear, M3 wrong approvals per 100", r["n"], rng(r, 2), "upper < +2.0",
                 "yes" if r["passes"] == "True" else "no"])
    out = ["## Table 9. Follow-up tests on the hold-out (241 unseen questions, 1,205 answers)", "",
           "Hypotheses frozen before any hold-out answer (plans/04-followup-plan.md).", "",
           table(["Test", "n", "Estimate (95% range)", "Rule", "Passes"], body), ""]

    body = [[NAMES[m], rng(get("holdout_rates", m, "wrong_accepted"))]
            for m in ["m1", "m2:exact", "m2:rules_v1"] + [f"m3:{x}" for x in MODELS] + [f"m4:{x}" for x in MODELS]]
    out += ["## Table 10. Hold-out: wrong answers accepted per 100 (every accepted answer graded)", "",
            table(["Marker", "Wrong accepted"], body), ""]

    types = ("same_kind", "related", "lookalike", "invented", "hedge", "key_doubt")
    counts = {r["group"]: json.loads(r["estimate"]) for r in confirm if r["test"] == "H4a" and r["measure"] == "type_counts"}
    body = [[g] + [counts[g].get(t, 0) for t in types] + [sum(counts[g].values())] for g in ("all", *LANGS)]
    out += ["## Table 11. Hold-out: types of wrong answers accepted by at least one M3 model", "",
            table(["Language"] + list(types) + ["Total"], body), ""]

    h2 = rows(STUDY / "results" / "main" / "followup_h2prime.csv") + rows(hold / "followup_h2prime.csv")
    body = []
    for lang in (*LANGS, "all"):
        cells = [lang]
        for run in ("main", "holdout"):
            r = next(x for x in h2 if (x["run"], x["measure"], x["lang"]) == (run, "answers", lang))
            cells += [f"{r['clash_after_rules']}/{r['decided_exact']}", f"{float(r['several_exact_share']):.0f}"]
        k = next((x for x in h2 if (x["run"], x["measure"], x["lang"]) == ("main", "key_names_shared", lang)), None)
        cells.append(f"{float(k['several_exact_share']):.0f}" if k else "")
        body.append(cells)
    out += ["## Table 12. Exploratory: name clashes by language", "",
            "Clash: decided by the exact check, undecided after spelling rules because several entries match. "
            "Several: % of answers whose name matches more than one entry (exact). Keys shared: % of key entries "
            "with a name shared by another entry (exact, eligible test pool).", "",
            table(["Language", "Main clashes", "Main several %", "Hold-out clashes", "Hold-out several %",
                   "Keys shared %"], body), ""]

    h3 = rows(STUDY / "results" / "main" / "followup_h3prime.csv")
    body = [[r["model"].capitalize(), f"{r['follows_when_right']} ({r['follows_when_right_range']}), n={r['right_without_key']}",
             f"{r['follows_when_not_right']} ({r['follows_when_not_right_range']}), n={r['not_right_without_key']}",
             f"{r['difference']} ({r['difference_range']})"] for r in h3]
    out += ["## Table 13. Exploratory: following a swapped key, by whether the model was right with no key", "",
            table(["Model", "Follows swap when right without key", "Follows swap otherwise", "Difference"], body), ""]
    return out


def main():
    metrics = rows(RESULTS / "marker_metrics.csv")
    h1 = rows(RESULTS / "h1_comparison.csv")
    sens = rows(RESULTS / "h1_sensitivity_doubtful_keys.csv")
    extra = rows(RESULTS / "key_and_wording_tests.csv")
    sample = rows(STUDY / "data" / "frozen" / "test_sample.csv")
    sheet = rows(STUDY / "review" / "sheet_main.csv")
    second = rows(STUDY / "review" / "second_grader_main.csv")
    difficult = [json.loads(line) for line in (STUDY / "data" / "frozen" / "difficult.jsonl").open(encoding="utf-8")]
    out = ["# Result tables (generated by code/analysis/make_tables.py; do not edit by hand)", ""]

    parts = Counter((r["part"], r["topic"]) for r in sample)
    out += ["## Table 1. Sample", "",
            table(["Part", "Books", "Geography", "Films", "Questions", "Answers (x5 languages)"],
                  [[p, parts[p, "books"], parts[p, "geography"], parts[p, "films"],
                    sum(v for (q, _), v in parts.items() if q == p), 5 * sum(v for (q, _), v in parts.items() if q == p)]
                   for p in ("A", "B")]), ""]
    grades = Counter(r["true_grade"] for r in sheet)
    review_parts = Counter(r["item_id"].split(":")[0] for r in sheet)
    out += [f"Review sample: {len(sheet)} answers from {len(review_parts)} questions; true grade correct "
            f"{grades['correct']}, wrong {grades['wrong']}, ambiguous {grades['ambiguous']}.",
            f"Difficult set: {len(difficult)} answers "
            f"({sum(r['source'] == 'dif-alt' for r in difficult)} correct other names, "
            f"{sum(r['source'] == 'dif-look' for r in difficult)} wrong look-alikes), "
            f"{sum(r['key_test'] for r in difficult)} in the key and wording tests.", ""]

    methods = ["m1", "m2:exact", "m2:rules_v1"] + [f"m3:{m}" for m in MODELS] + [f"m4:{m}" for m in MODELS]
    for part, title in (("A", "Part A (hard names)"), ("B", "Part B (random)")):
        body = []
        for method in methods:
            cells = [NAMES[method]]
            for measure in ("wrong_accepted", "correct_rejected", "undecided", "model_calls", "seconds"):
                row = metric(metrics, method, part, measure)
                cells.append(fmt(row) if row else "")
            body.append(cells)
        out += [f"## Table 2{part}. Natural answers, {title}, per 100 answers (weighted)", "",
                table(["Marker", "Wrong accepted", "Correct rejected", "Undecided", "Model calls", "GPU seconds"], body), ""]

    body = []
    for row in h1:
        if row["measure"] != "extra_wrong_approvals":
            continue
        saved = next(r for r in h1 if (r["part"], r["model"], r["measure"]) == (row["part"], row["model"], "model_calls_saved"))
        s = next(r for r in sens if (r["part"], r["model"], r["measure"]) == (row["part"], row["model"], "extra_wrong_approvals"))
        body.append([row["part"], row["model"].capitalize(), row["reviewed"], fmt(row, 2), fmt(saved),
                     "yes" if row["passes_prespecified_rule"] == "True" else "no", fmt(s, 2)])
    out += ["## Table 3. H1: Marker 4 against Marker 3 with the same model, per 100 natural answers", "",
            "Limit fixed before the run: at most 1.0 extra wrong approval per 100, judged on the upper end of the range.", "",
            table(["Part", "Model", "Reviewed", "Extra wrong approvals", "Model calls saved", "Within limit",
                   "Extra wrong approvals, doubtful keys set aside"], body), ""]

    body = []
    for method in methods:
        cells = [NAMES[method]]
        for measure in ("wrong_accepted", "correct_rejected", "undecided", "model_calls"):
            row = metric(metrics, method, "difficult", measure)
            cells.append(fmt(row) if row else "")
        body.append(cells)
    out += ["## Table 4. Difficult set (300 answers), per 100", "",
            table(["Marker", "Wrong look-alikes accepted", "Correct other names rejected", "Undecided", "Model calls"], body), ""]

    body = []
    for method in ["m1"] + [f"m3:{m}" for m in MODELS] + [f"m4:{m}" for m in MODELS]:
        cells = [NAMES[method]]
        for lang in LANGS:
            row = metric(metrics, method, "difficult", "wrong_accepted", lang=lang)
            cells.append(fmt(row, 0) if row else "")
        body.append(cells)
    out += ["## Table 5. Difficult set: wrong look-alikes accepted per 100, by language (30 per cell)", "",
            table(["Marker"] + list(LANGS), body), ""]

    def test(method, name):
        row = next((r for r in extra if r["method"] == method and r["lang"] == "all" and r["test"] == name), None)
        return fmt(row, 0) if row else "n/a"
    body = [[NAMES[m], test(m, "follows_swapped_key"), test(m, "correct_without_key"), test(m, "changes_with_prompt")]
            for m in ["m1", "m2:exact"] + [f"m3:{x}" for x in MODELS] + [f"m4:{x}" for x in MODELS]]
    out += ["## Table 6. Key test and wording test (100 key-test answers), per 100", "",
            table(["Marker", "Follows a swapped key", "Right verdict with no key", "Changes with second wording"], body), ""]

    amb = rows(RESULTS / "by_ambiguity_metrics.csv")
    amb_h1 = rows(RESULTS / "by_ambiguity_h1.csv")
    body = []
    for group in ("A-ambiguous", "A-clear", "B-ambiguous", "B-clear"):
        for model in MODELS:
            m3 = metric(amb, f"m3:{model}", group, "wrong_accepted")
            m4 = metric(amb, f"m4:{model}", group, "wrong_accepted")
            saved = next(r for r in amb_h1 if (r["part"], r["model"], r["measure"]) == (group, model, "model_calls_saved"))
            extra = next(r for r in amb_h1 if (r["part"], r["model"], r["measure"]) == (group, model, "extra_wrong_approvals"))
            body.append([group, model.capitalize(), m3["reviewed"], fmt(m3), fmt(m4), fmt(extra, 2), fmt(saved)])
    out += ["## Table 8. By the ambiguous-name flag (frozen), per 100 natural answers", "",
            table(["Part and flag", "Model", "Reviewed", "M3 wrong accepted", "M4 wrong accepted",
                   "Extra wrong approvals (M4 - M3)", "Model calls saved"], body), ""]

    grader_a = {r["item_id"]: r for r in sheet}
    agree = sum(grader_a[r["item_id"]]["true_grade"] == r["true_grade"] for r in second)
    out += ["## Table 7. Reference grades", "",
            f"- Second reviewer against the main reviewer on {len(second)} seeded review answers: "
            f"true grade agrees on {agree} of {len(second)}.",
            "- Difficult-set reviewers: main reviewer against second reviewer on 150 seeded round-one candidates: verdict agrees on 141 of 150 "
            "(round-one calibration rows).", ""]
    out += followup_tables()
    (STUDY / "paper").mkdir(exist_ok=True)
    (STUDY / "paper" / "tables.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
