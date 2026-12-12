"""Exploratory follow-up analyses H2' and H3' (plans/04-followup-plan.md section 4).

    cd code && .venv/Scripts/python.exe -m analysis.followup_exploratory [main|holdout]

H2' measure 1: per language, share of natural answers decided by M2 exact (one entry) that M2
rules_v1 leaves undecided because several entries match; plus the share of answers that match
several entries at all.
H2' measure 2: per language, share of key entities (eligible test pool, complete names) with at
least one name shared with another entry, exact against rules_v1.
H3' (main only): per model, on the 100 key-test answers, the rate of following a swapped key when
the model was right without a key against when it was not; bootstrap over questions.
Writes results/<run>/followup_h2prime.csv and results/main/followup_h3prime.csv.
"""
import csv
from collections import defaultdict
import json
from pathlib import Path
import sys

import numpy as np

from mgrade.index import load_index
from mgrade.metrics import read_marks
from mgrade.wikidata import entity_names

STUDY = Path(__file__).resolve().parents[2]
LANGS = ("en", "fr", "ar", "de", "es")
MODELS = ("gemma", "qwen", "aya")
DRAWS, SEED = 10000, 20261123


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)


def h2prime(run):
    results = STUDY / "results" / run
    wikidata = STUDY / "data" / ("wikidata" if run == "main" else "wikidata_holdout")
    marks = defaultdict(dict)
    for r in jsonl(results / "marks_m2.jsonl"):
        if r["item_id"].endswith(":nat") and r["key_version"] == "real":
            marks[r["item_id"]][r["rules"]] = r
    out = []
    for lang in (*LANGS, "all"):
        rows = [m for i, m in marks.items() if lang in ("all", i.split(":")[1])]
        decided_exact = [m for m in rows if m["exact"]["reason"] in ("unique_key", "unique_other")]
        clash = [m for m in decided_exact if m["rules_v1"]["reason"] == "several"]
        rescued = [m for m in rows if m["exact"]["reason"] == "none" and m["rules_v1"]["reason"] in ("unique_key", "unique_other")]
        out.append({"run": run, "measure": "answers", "lang": lang, "answers": len(rows),
                    "decided_exact": len(decided_exact), "clash_after_rules": len(clash),
                    "clash_share_of_decided": round(100 * len(clash) / max(1, len(decided_exact)), 2),
                    "none_to_decided_after_rules": len(rescued),
                    "several_exact_share": round(100 * sum(m["exact"]["reason"] == "several" for m in rows) / len(rows), 2),
                    "several_rules_share": round(100 * sum(m["rules_v1"]["reason"] == "several" for m in rows) / len(rows), 2)})
    if run == "main":
        index = load_index(wikidata / "entities.jsonl", LANGS, answer_lookup_path=wikidata / "answer_lookup.jsonl")
        entities = {e["qid"]: e for e in jsonl(wikidata / "entities.jsonl")}
        pool = [q for q in jsonl(STUDY / "data" / "frozen" / "eligible_test.jsonl") if q["complete_names"]]
        keys = {q["answer_qid"] for q in pool}
        for lang in LANGS:
            shared = {}
            for rules in ("exact", "rules_v1"):
                count = 0
                for qid in keys:
                    entity = entities[qid]
                    canonical = index.canonical_qid(entity.get("canonical_qid", qid))
                    if any(index.candidates(lang, name, rules) - {canonical} for name in entity_names(entity, lang)):
                        count += 1
                shared[rules] = count
            out.append({"run": run, "measure": "key_names_shared", "lang": lang, "answers": len(keys),
                        "decided_exact": "", "clash_after_rules": "",
                        "clash_share_of_decided": "", "none_to_decided_after_rules": "",
                        "several_exact_share": round(100 * shared["exact"] / len(keys), 2),
                        "several_rules_share": round(100 * shared["rules_v1"] / len(keys), 2)})
    write(results / "followup_h2prime.csv", out)


def h3prime():
    results = STUDY / "results" / "main"
    items = {r["item_id"]: r for r in jsonl(STUDY / "data" / "frozen" / "difficult.jsonl") if r["key_test"]}
    marks = read_marks(sorted(results.glob("marks_m3_*.jsonl")))
    verdict = {(m["item_id"], m["model"], m["key_version"]): m["verdict"] for m in marks
               if m["item_id"] in items and m.get("prompt_version", "v0") == "v0"}
    out = []
    rng = np.random.default_rng(SEED)
    for model in MODELS:
        rows = []
        for item_id, item in items.items():
            expected = "accept" if item["true_grade"] == "correct" else "reject"
            none = verdict[item_id, model, "none"]
            swap = verdict[item_id, model, "swap"]
            rows.append((item["question_id"], int(none == expected), int(swap == ("reject" if expected == "accept" else "accept"))))
        questions = sorted({q for q, _, _ in rows})
        by_q = {q: np.array([sum(k for qq, k, f in rows if qq == q), sum(k * f for qq, k, f in rows if qq == q),
                             sum(1 - k for qq, k, f in rows if qq == q), sum((1 - k) * f for qq, k, f in rows if qq == q)])
                for q in questions}
        values = np.array([by_q[q] for q in questions])

        def rates(total):
            knew = total[..., 1] / total[..., 0] * 100
            other = total[..., 3] / total[..., 2] * 100
            return knew, other, knew - other
        est = rates(values.sum(axis=0))
        sel = rng.integers(len(values), size=(DRAWS, len(values)))
        with np.errstate(invalid="ignore", divide="ignore"):
            boot = rates(values[sel].sum(axis=1))
        ci = [np.nanquantile(b, [0.025, 0.975]) for b in boot]
        total = values.sum(axis=0)
        out.append({"model": model, "right_without_key": int(total[0]), "follows_when_right": round(float(est[0]), 1),
                    "follows_when_right_range": f"{ci[0][0]:.1f}-{ci[0][1]:.1f}",
                    "not_right_without_key": int(total[2]), "follows_when_not_right": round(float(est[1]), 1),
                    "follows_when_not_right_range": f"{ci[1][0]:.1f}-{ci[1][1]:.1f}",
                    "difference": round(float(est[2]), 1), "difference_range": f"{ci[2][0]:.1f}-{ci[2][1]:.1f}"})
    write(results / "followup_h3prime.csv", out)


if __name__ == "__main__":
    run = sys.argv[1] if len(sys.argv) > 1 else "main"
    h2prime(run)
    if run == "main":
        h3prime()
