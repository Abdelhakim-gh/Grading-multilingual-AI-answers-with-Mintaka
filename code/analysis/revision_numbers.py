"""Numbers added in revision v1.2 after the first review round (archive/paper/review/review-round1.md). Saved files only.

    cd code && .venv/Scripts/python.exe -m analysis.revision_numbers

Writes results/revision_numbers.json and paper/latex/tables/tab_lang.md / tab_selfmark.md / tab_lang_difficult.md
(LaTeX versions too). Each block names the review finding it answers.
"""
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

from analysis.followup_confirm import bootstrap, clopper_pearson_upper, difference
from mgrade.metrics import all_markers, read_marks, run_files
from mgrade.wikidata import entity_names

STUDY = Path(__file__).resolve().parents[2]
MAIN, HOLD = STUDY / "results" / "main", STUDY / "results" / "holdout"
MODELS = ("gemma", "qwen", "aya")
LANGS = ("en", "fr", "ar", "de", "es")
LANG_NAMES = {"en": "English", "fr": "French", "ar": "Arabic", "de": "German", "es": "Spanish"}


def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def marks_by_item(run, source="nat"):
    _, paths = run_files(STUDY / "results" / run)
    out = defaultdict(dict)
    for m in all_markers(read_marks(paths)):
        if m["key_version"] == "real" and m.get("prompt_version", "v0") == "v0" and m["item_id"].endswith(":" + source) \
                or (source != "nat" and m["key_version"] == "real" and m.get("prompt_version", "v0") == "v0"
                    and ":dif-" in m["item_id"]):
            out[m["item_id"]][m["method"]] = m
    return out


def cp_lower(k, n, alpha=0.025):
    """Two-sided 95% Clopper-Pearson lower bound (bisection)."""
    if k == 0:
        return 0.0
    def tail(p):   # P(X >= k)
        return 1 - sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k))
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if tail(mid) > alpha else (mid, hi)
    return hi


def render(colspec, header, body, note=""):
    from analysis.make_latex import render as r
    return r(colspec, header, body, note)


def main():
    out = {}
    sheet = {r["item_id"]: r["true_grade"] for r in rows(STUDY / "review" / "sheet_main.csv")}
    follow = {r["item_id"]: r["true_grade"] for r in rows(STUDY / "review" / "sheet_followup.csv")}
    weights = {r["item_id"]: 1 / float(r["inclusion_probability"]) for r in rows(MAIN / "review_weights.csv")}
    strata = defaultdict(lambda: [0, 0.0])
    for r in rows(MAIN / "review_weights.csv"):
        strata[r["stratum"]][0] += 1
        strata[r["stratum"]][1] = float(r["inclusion_probability"])
    out["M2_review_strata"] = {k: {"sampled": v[0], "inclusion_probability": v[1], "population": round(v[0] / v[1])}
                               for k, v in strata.items()}

    main_marks, hold_marks = marks_by_item("main"), marks_by_item("holdout")
    part = {r["id"]: r["part"] for r in rows(STUDY / "data" / "frozen" / "test_sample.csv")}

    # M1: exact count of M4 extra wrong approvals in the main run (all M2 acceptances graded)
    truth_main = {**sheet, **follow}
    acc = [i for i, m in main_marks.items() if m["m2:rules_v1"]["verdict"] == "accept"]
    out["M1_main_m2_acceptances"] = {"n": len(acc), "graded": sum(i in truth_main for i in acc),
                                     "wrong": sum(truth_main.get(i) == "wrong" for i in acc)}
    exact_extra = {}
    for run, marks, truth in (("main", main_marks, truth_main), ("holdout", hold_marks, follow)):
        for model in MODELS:
            extra = sum(1 for i, m in marks.items() if truth.get(i) == "wrong" and m[f"m4:{model}"]["verdict"] == "accept"
                        and m[f"m3:{model}"]["verdict"] != "accept")
            exact_extra[f"{run}:{model}"] = extra
    out["M1_exact_extra_wrong_approvals"] = exact_extra
    share = (len(acc) + sum(m["m2:rules_v1"]["verdict"] == "accept" for m in hold_marks.values())) / (len(main_marks) + len(hold_marks))
    out["M1_h1prime_based_bound_per100"] = {"acceptance_share": share, "bound_per100": 1.488 * share}

    # C1 / M12 / m8: H1' sensitivity and the planned extra reports
    out["C1_h1prime_alternative"] = {"wrong": 0, "n": 317, "bound_pct": clopper_pearson_upper(0, 317) * 100}
    out["M12_h1prime_with_42"] = {"wrong": 1, "n": 359, "bound_pct": clopper_pearson_upper(1, 359) * 100}
    out["m8_holdout_zero_of_125_bound_pct"] = clopper_pearson_upper(0, 125) * 100

    # M7: exact coverage, calls and seconds over all answers
    cov = {}
    for label, marks, sel in (("A", main_marks, lambda i: part[i.split(":")[0]] == "A"),
                              ("B", main_marks, lambda i: part[i.split(":")[0]] == "B"),
                              ("holdout", hold_marks, lambda i: True)):
        ids = [i for i in marks if sel(i)]
        n = len(ids)
        c = {"answers": n}
        for rules in ("exact", "rules_v1"):
            c[f"undecided_{rules}_pct"] = 100 * sum(marks[i][f"m2:{rules}"]["verdict"] == "undecided" for i in ids) / n
        for model in MODELS:
            m3c = sum(marks[i][f"m3:{model}"]["model_calls"] for i in ids)
            m4c = sum(marks[i][f"m4:{model}"]["model_calls"] for i in ids)
            m3s = sum(marks[i][f"m3:{model}"]["seconds"] for i in ids)
            m4s = sum(marks[i][f"m4:{model}"]["seconds"] for i in ids)
            c[model] = {"m3_calls_per100": 100 * m3c / n, "m4_calls_per100": 100 * m4c / n,
                        "saved_per100": 100 * (m3c - m4c) / n, "m3_seconds_per100": 100 * m3s / n, "m4_seconds_per100": 100 * m4s / n}
        cov[label] = c
    out["M7_exact_coverage"] = cov

    # M6: difficult set per 100 look-alikes / per 100 correct names; base rate of natural answers
    difficult = {r["item_id"]: r for r in jsonl(STUDY / "data" / "frozen" / "difficult.jsonl")}
    dif_marks = marks_by_item("main", source="dif")
    dif = {}
    for method in ("m1", "m2:exact", "m2:rules_v1", *[f"m3:{m}" for m in MODELS], *[f"m4:{m}" for m in MODELS]):
        look = [i for i, r in difficult.items() if r["source"] == "dif-look"]
        alt = [i for i, r in difficult.items() if r["source"] == "dif-alt"]
        la = sum(dif_marks[i][method]["verdict"] == "accept" for i in look)
        ar = sum(dif_marks[i][method]["verdict"] == "reject" for i in alt)
        aa = sum(dif_marks[i][method]["verdict"] == "accept" for i in alt)
        dif[method] = {"lookalikes": len(look), "lookalikes_accepted": la, "lookalike_accept_pct": 100 * la / len(look),
                       "correct": len(alt), "correct_rejected": ar, "correct_reject_pct": 100 * ar / len(alt),
                       "correct_accepted": aa, "correct_accept_pct": 100 * aa / len(alt)}
        dif[method]["by_lang_lookalike_accepted"] = {l: sum(dif_marks[i][method]["verdict"] == "accept"
                                                            for i in look if difficult[i]["lang"] == l) for l in LANGS}
    out["M6_difficult_counts"] = dif
    held = [i for i, r in difficult.items() if r.get("held_out_of_index")]
    out["m7_gap_test"] = {"held_out_names": len(held),
                          **{rules: {v: sum(dif_marks[i][f"m2:{rules}"]["verdict"] == v for i in held) for v in ("accept", "reject", "undecided")}
                             for rules in ("exact", "rules_v1")}}
    out["m6_difficult_questions"] = {"questions": len({r["question_id"] for r in difficult.values()}),
                                     "key_test_questions": len({r["question_id"] for r in difficult.values() if r["key_test"]})}
    base = {}
    for p in ("A", "B"):
        ids = [i for i in sheet if part[i.split(":")[0]] == p and sheet[i] != "ambiguous"]
        w = sum(weights[i] for i in ids)
        wrong = sum(weights[i] for i in ids if sheet[i] == "wrong")
        base[p] = {"weighted_wrong_pct": 100 * wrong / w}
        for method in ("m1", *[f"m3:{m}" for m in MODELS], *[f"m4:{m}" for m in MODELS]):
            wa = sum(weights[i] for i in ids if sheet[i] == "wrong" and main_marks[i][method]["verdict"] == "accept")
            base[p][method + "_share_of_wrong_accepted_pct"] = 100 * wa / wrong
    out["M6_base_rate_main"] = base

    # M8: per-language exact wrong approvals on the hold-out (every accepted answer graded)
    types = {r["item_id"]: r["error_type"] for r in rows(STUDY / "review" / "error_types_holdout.csv")}
    lang = {}
    for l in (*LANGS, "all"):
        ids = [i for i in hold_marks if follow.get(i) != "ambiguous" and (l == "all" or i.split(":")[1] == l)]
        d = {"answers": len(ids)}
        for method in ("m1", "m2:rules_v1", *[f"m3:{m}" for m in MODELS], *[f"m4:{m}" for m in MODELS]):
            k = sum(follow.get(i) == "wrong" and hold_marks[i][method]["verdict"] == "accept" for i in ids)
            kd = sum(follow.get(i) == "wrong" and hold_marks[i][method]["verdict"] == "accept" and types.get(i) != "key_doubt" for i in ids)
            d[method] = {"wrong_accepted": k, "per100": 100 * k / len(ids), "without_key_doubt": kd, "per100_without_key_doubt": 100 * kd / len(ids)}
        lang[l] = d
    out["M8_holdout_by_language"] = lang
    mm = rows(MAIN / "marker_metrics.csv")
    main_lang = {}
    for p in ("A", "B"):
        for l in LANGS:
            for method in [f"m3:{m}" for m in MODELS]:
                r = next(x for x in mm if (x["method"], x["part"], x["lang"], x["topic"], x["self_mark"], x["measure"])
                         == (method, p, l, "all", "all", "wrong_accepted"))
                main_lang[f"{p}:{l}:{method}"] = {k: r[k] for k in ("reviewed", "estimate", "lower", "upper")}
    out["M8_main_by_language_weighted"] = main_lang

    # M9: self against other marking (weighted, main run)
    selfm = {}
    for p in ("A", "B"):
        for method in [f"m3:{m}" for m in MODELS]:
            for who in ("self", "other"):
                r = next(x for x in mm if (x["method"], x["part"], x["lang"], x["topic"], x["self_mark"], x["measure"])
                         == (method, p, "all", "all", who, "wrong_accepted"))
                selfm[f"{p}:{method}:{who}"] = {k: r[k] for k in ("reviewed", "estimate", "lower", "upper")}
    out["M9_self_other"] = selfm

    # M3: H4b per model and per language
    flags = {r["id"]: r for r in rows(STUDY / "data" / "frozen" / "ambiguity_flags.csv")}
    def amb(i):
        q, l, _ = i.split(":")
        return int(flags[q][f"ambiguous_{l}"] == "True")
    h4b = {}
    for l in (*LANGS, "all"):
        for model in (*MODELS, "pooled"):
            recs = [(i.split(":")[0], amb(i), int(follow.get(i) == "wrong" and hold_marks[i][f"m3:{x}"]["verdict"] == "accept"))
                    for i in hold_marks if follow.get(i) != "ambiguous" and (l == "all" or i.split(":")[1] == l)
                    for x in (MODELS if model == "pooled" else (model,))]
            est = difference(recs)
            h4b[f"{l}:{model}"] = {"estimate": est[0], "lower": est[1], "upper": est[2]}
    out["M3_h4b_detail"] = h4b

    # M10: Wikidata lookup time
    main_lookup = {(r["lang"], r["name"]): r for r in jsonl(STUDY / "data" / "wikidata" / "answer_lookup.jsonl")}
    hold_lookup = {(r["lang"], r["name"]): r for r in jsonl(STUDY / "data" / "wikidata_holdout" / "answer_lookup.jsonl")}
    added = [r for k, r in hold_lookup.items() if k not in main_lookup]
    out["M10_lookup"] = {"main_lookups": len(main_lookup), "main_hours": sum(r.get("lookup_seconds", 0) for r in main_lookup.values()) / 3600,
                         "holdout_new_lookups": len(added), "holdout_hours": sum(r.get("lookup_seconds", 0) for r in added) / 3600}

    # M15: name coverage of the index by language
    entities = jsonl(STUDY / "data" / "wikidata" / "entities.jsonl")
    out["M15_index_names"] = {"entities": len(entities),
                              **{l: sum(bool(entity_names(e, l)) for e in entities) for l in LANGS},
                              "with_mul": sum(bool((e.get("labels") or {}).get("mul") or (e.get("aliases") or {}).get("mul")) for e in entities)}

    # M11: exact intervals for judge agreement
    out["M11_agreement_cp_lower_pct"] = {f"{k}/{n}": cp_lower(k, n) * 100 for k, n in ((49, 50), (50, 50), (100, 100), (141, 150))}

    # m13: cost totals into a results file
    answers = sum(len(jsonl(MAIN / f"answers_{m}.jsonl")) for m in MODELS)
    calls = secs = 0
    for m in MODELS:
        for r in jsonl(MAIN / f"answers_{m}.jsonl") + jsonl(MAIN / f"marks_m3_{m}.jsonl"):
            calls += len(r.get("attempts", [])) or 1
            secs += r.get("wall_seconds", 0)
    out["m13_cost"] = {"answers": answers, "calls": calls, "hours": secs / 3600, "seconds_per_call": secs / calls}

    # m7: doubtful-key sensitivity, how many answers removed
    sens = rows(MAIN / "h1_sensitivity_doubtful_keys.csv")
    h1 = rows(MAIN / "h1_comparison.csv")
    out["m7_doubtful_removed"] = {f"{r['part']}:{r['model']}": int(r["reviewed"]) - int(s["reviewed"])
                                  for r in h1 if r["measure"] == "extra_wrong_approvals"
                                  for s in sens if (s["part"], s["model"], s["measure"]) == (r["part"], r["model"], r["measure"])}
    # ---- v1.3 additions (second review, archive/paper/review/review-round2.md) ----
    # N2: name-check outcome by language (decided, no match, several), all answers
    cover = {}
    for run, marks in (("main", main_marks), ("holdout", hold_marks)):
        for l in (*LANGS, "all"):
            ids = [i for i in marks if l == "all" or i.split(":")[1] == l]
            reasons = [marks[i]["m2:rules_v1"]["reason"] for i in ids]
            cover[f"{run}:{l}"] = {"answers": len(ids),
                                   "decided_pct": 100 * sum(r in ("unique_key", "unique_other") for r in reasons) / len(ids),
                                   "none_pct": 100 * sum(r == "none" for r in reasons) / len(ids),
                                   "several_pct": 100 * sum(r == "several" for r in reasons) / len(ids)}
    out["N2_namecheck_by_language"] = cover
    # N2 / M8: writers' accuracy by language (main run, weighted, both parts pooled)
    acc_lang = {}
    for l in (*LANGS, "all"):
        ids = [i for i in sheet if sheet[i] != "ambiguous" and (l == "all" or i.split(":")[1] == l)]
        w = sum(weights[i] for i in ids)
        acc_lang[l] = {"reviewed": len(ids), "weighted_wrong_pct": 100 * sum(weights[i] for i in ids if sheet[i] == "wrong") / w}
    out["N2_writer_wrong_by_language_main"] = acc_lang
    # N2: held-out, wrong answers some marker accepted, and how many of them each model accepted
    cond = {}
    for l in (*LANGS, "all"):
        wrong = [i for i in hold_marks if follow.get(i) == "wrong" and (l == "all" or i.split(":")[1] == l)]
        cond[l] = {"graded_wrong": len(wrong), **{m: sum(hold_marks[i][f"m3:{m}"]["verdict"] == "accept" for i in wrong) for m in MODELS}}
    out["N2_holdout_wrong_and_model_acceptances"] = cond
    # N7: H2' on its frozen measures
    h2 = rows(MAIN / "followup_h2prime.csv") + rows(HOLD / "followup_h2prime.csv")
    m1 = {f"{r['run']}:{r['lang']}": f"{r['clash_after_rules']} of {r['decided_exact']}" for r in h2 if r["measure"] == "answers"}
    m2 = {r["lang"]: round(float(r["several_rules_share"]) - float(r["several_exact_share"]), 2)
          for r in h2 if r["measure"] == "key_names_shared"}
    out["N7_h2prime_frozen_measures"] = {"measure1_clash_of_decided": m1, "measure2_key_share_change_points": m2}
    # N11: GPU seconds saved by the cascade over the main run, per model
    out["N11_gpu_hours_saved_main"] = {m: sum(main_marks[i][f"m3:{m}"]["seconds"] - main_marks[i][f"m4:{m}"]["seconds"]
                                              for i in main_marks) / 3600 for m in MODELS}
    # N9: language-neutral names in Arabic script
    from mgrade.wikidata import _is_arabic
    mul_names = [(e["qid"], n) for e in entities for n in
                 ([((e.get("labels") or {}).get("mul") or "")] + list((e.get("aliases") or {}).get("mul") or [])) if n]
    out["N9_mul_names"] = {"names": len(mul_names), "arabic_script": sum(_is_arabic(n) for _, n in mul_names),
                           "arabic_script_entities": len({q for q, n in mul_names if _is_arabic(n)})}
    # N3: exact undecided share and model calls for every marker, natural answers
    natural_exact = {}
    for label, sel in (("A", lambda i: part[i.split(":")[0]] == "A"), ("B", lambda i: part[i.split(":")[0]] == "B")):
        ids = [i for i in main_marks if sel(i)]
        for method in ("m1", "m2:exact", "m2:rules_v1", *[f"m3:{m}" for m in MODELS], *[f"m4:{m}" for m in MODELS]):
            natural_exact[f"{label}:{method}"] = {
                "undecided_pct": 100 * sum(main_marks[i][method]["verdict"] == "undecided" for i in ids) / len(ids),
                "calls_per100": 100 * sum(main_marks[i][method]["model_calls"] for i in ids) / len(ids)}
    out["N3_natural_exact"] = natural_exact
    # N5: difficult set per 100 look-alikes / per 100 correct names, with ranges over questions
    dif_rates = {}
    for method in ("m1", "m2:exact", "m2:rules_v1", *[f"m3:{m}" for m in MODELS], *[f"m4:{m}" for m in MODELS]):
        look = [(difficult[i]["question_id"], int(dif_marks[i][method]["verdict"] == "accept"), 1)
                for i in difficult if difficult[i]["source"] == "dif-look"]
        alt = [(difficult[i]["question_id"], int(dif_marks[i][method]["verdict"] == "reject"), 1)
               for i in difficult if difficult[i]["source"] == "dif-alt"]
        und = [(difficult[i]["question_id"], int(dif_marks[i][method]["verdict"] == "undecided"), 1) for i in difficult]
        calls = [(difficult[i]["question_id"], dif_marks[i][method]["model_calls"], 1) for i in difficult]
        dif_rates[method] = {"lookalike_accept": bootstrap(look, None), "correct_reject": bootstrap(alt, None),
                             "undecided": bootstrap(und, None), "calls_per100": bootstrap(calls, None)}
    out["N5_difficult_rates"] = dif_rates
    # N14: one-sided 95% lower bounds for agreement
    out["N14_agreement_one_sided_lower_pct"] = {f"{k}/{n}": cp_lower(k, n, alpha=0.05) * 100 for k, n in ((49, 50), (50, 50))}

    (STUDY / "results" / "revision_numbers.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")

    # appendix tables
    tdir = STUDY / "paper" / "latex" / "tables"
    body = []
    for l in (*LANGS, "all"):
        d = lang[l]
        body.append([LANG_NAMES.get(l, "All")] + [f"{d[m]['wrong_accepted']} ({d[m]['per100']:.1f})" for m in
                                                   ("m1", "m2:rules_v1", "m3:gemma", "m3:qwen", "m3:aya", "m4:gemma", "m4:qwen", "m4:aya")])
    tex, md = render("lcccccccc", ["Language", "M1", "M2", "M3 Gemma", "M3 Qwen", "M3 Aya", "M4 Gemma", "M4 Qwen", "M4 Aya"], body,
                     "Held-out questions, 1,204 answers (one graded ambiguous is left out). Every answer that any marker accepted was graded; "
                     "answers that no marker accepted cannot be wrong approvals and were not graded. Wrong answers accepted, with the "
                     "rate per 100 answers in brackets.")
    (tdir / "tab_lang.tex").write_text(tex, encoding="utf-8"); (tdir / "tab_lang.md").write_text(md, encoding="utf-8")
    body = []
    for p in ("A", "B"):
        for m in MODELS:
            s, o = selfm[f"{p}:m3:{m}:self"], selfm[f"{p}:m3:{m}:other"]
            body.append([f"Part {p}, M3 {m.capitalize()}", f"{float(s['estimate']):.1f} ({float(s['lower']):.1f} to {float(s['upper']):.1f}), n = {s['reviewed']}",
                         f"{float(o['estimate']):.1f} ({float(o['lower']):.1f} to {float(o['upper']):.1f}), n = {o['reviewed']}"])
    tex, md = render("lcc", ["Marker", "Own answers", "Other models' answers"], body,
                     "Wrong answers accepted per 100 natural answers in the main run, weighted, with 95% ranges; n is the number of reviewed answers.")
    (tdir / "tab_selfmark.tex").write_text(tex, encoding="utf-8"); (tdir / "tab_selfmark.md").write_text(md, encoding="utf-8")
    body = [[name] + [f"{dif[m]['by_lang_lookalike_accepted'][l]}" for l in LANGS] + [f"{dif[m]['lookalikes_accepted']} of {dif[m]['lookalikes']}"]
            for m, name in (("m1", "M1 text rule"), ("m2:rules_v1", "M2 names, spelling rules"), ("m3:gemma", "M3 Gemma"),
                            ("m3:qwen", "M3 Qwen"), ("m3:aya", "M3 Aya"), ("m4:gemma", "M4 Gemma"), ("m4:qwen", "M4 Qwen"), ("m4:aya", "M4 Aya"))]
    tex, md = render("lcccccc", ["Marker", "English", "French", "Arabic", "German", "Spanish", "All"], body,
                     "Wrong look-alikes accepted out of 30 per language. Each language subset uses its own development questions, so "
                     "differences between languages are confounded with differences between questions.")
    (tdir / "tab_lang_difficult.tex").write_text(tex, encoding="utf-8"); (tdir / "tab_lang_difficult.md").write_text(md, encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("M8_main_by_language_weighted", "M3_h4b_detail", "M9_self_other",
                                                                  "M6_difficult_counts", "M8_holdout_by_language")}, indent=1)[:6000])


if __name__ == "__main__":
    main()
