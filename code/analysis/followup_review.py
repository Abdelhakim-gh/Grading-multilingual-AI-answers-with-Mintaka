"""Build and merge the follow-up review batches (plans/04-followup-plan.md section 3).

    cd code && .venv/Scripts/python.exe -m analysis.followup_review build-main
    cd code && .venv/Scripts/python.exe -m analysis.followup_review build-holdout
    cd code && .venv/Scripts/python.exe -m analysis.followup_review merge

build-main:    G1 main part: main-run natural answers accepted by M2 rules_v1 with no true grade yet.
build-holdout: G1 and G2 hold-out part: hold-out answers accepted by any marker (M1, M2 either
               version, M3 any model).
Rows are shuffled with seed 20261123 and cut into batches of 50 in review/followup_batches/
(m_NN for main, h_NN for hold-out). merge writes review/sheet_followup.csv from graded_*.csv.
"""
import csv
import json
from pathlib import Path
import random
import sys

STUDY = Path(__file__).resolve().parents[2]
FOLDER = STUDY / "review" / "followup_batches"
FIELDS = ("item_id", "question", "lang", "key_label", "key_qid", "key_url", "answer", "true_qid",
          "true_grade", "answer_in_lang", "short_name", "check_seconds", "helper_proposed_qid", "note")
SEED, SIZE = 20261123, 50
MODELS = ("gemma", "qwen", "aya")


def jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def answers(run):
    return {r["item_id"]: r for m in MODELS for r in jsonl(STUDY / "results" / run / f"answers_{m}.jsonl")}


def accepted(run):
    """item_id -> set of markers that accepted it (natural answers, real key)."""
    out = {}
    for r in jsonl(STUDY / "results" / run / "marks_m1.jsonl"):
        if r["item_id"].endswith(":nat") and r.get("key_version", "real") == "real" and r["verdict"] == "accept":
            out.setdefault(r["item_id"], set()).add("m1")
    for r in jsonl(STUDY / "results" / run / "marks_m2.jsonl"):
        if r["item_id"].endswith(":nat") and r["key_version"] == "real" and r["verdict"] == "accept":
            out.setdefault(r["item_id"], set()).add(f"m2:{r['rules']}")
    for m in MODELS:
        for r in jsonl(STUDY / "results" / run / f"marks_m3_{m}.jsonl"):
            if r.get("source") == "nat" and r.get("key_version", "real") == "real" and r.get("verdict") == "correct":
                out.setdefault(r["item_id"], set()).add(f"m3:{m}")
    return out


def write_batches(prefix, ids, items):
    FOLDER.mkdir(parents=True, exist_ok=True)
    if list(FOLDER.glob(f"batch_{prefix}_*.csv")):
        raise FileExistsError(f"Batches {prefix}_* already exist")
    ids = sorted(ids)
    random.Random(SEED).shuffle(ids)
    for start in range(0, len(ids), SIZE):
        path = FOLDER / f"batch_{prefix}_{start // SIZE + 1:02d}.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            for item_id in ids[start:start + SIZE]:
                it = items[item_id]
                writer.writerow({"item_id": item_id, "question": it["question"], "lang": it["lang"],
                                 "key_label": it["key_label"], "key_qid": it["key_qid"],
                                 "key_url": "https://www.wikidata.org/wiki/" + it["key_qid"],
                                 "answer": it["answer"]})
    print(prefix, len(ids), "rows in", -(-len(ids) // SIZE), "batches")


def build_main():
    with (STUDY / "review" / "sheet_main.csv").open(encoding="utf-8") as stream:
        graded = {r["item_id"] for r in csv.DictReader(stream)}
    acc = accepted("main")
    ids = [i for i, who in acc.items() if "m2:rules_v1" in who and i not in graded]
    write_batches("m", ids, answers("main"))


def build_holdout():
    write_batches("h", list(accepted("holdout")), answers("holdout"))


def build_types():
    """Input for the error-type pass: hold-out answers graded wrong and accepted by at least one M3 model."""
    with (STUDY / "review" / "sheet_followup.csv").open(encoding="utf-8") as stream:
        graded = {r["item_id"]: r for r in csv.DictReader(stream)}
    acc = accepted("holdout")
    ids = sorted(i for i, who in acc.items()
                 if any(w.startswith("m3:") for w in who) and graded.get(i, {}).get("true_grade") == "wrong")
    random.Random(SEED).shuffle(ids)
    fields = ("item_id", "question", "lang", "key_label", "key_qid", "answer", "true_qid", "note")
    for part, start in enumerate(range(0, len(ids), SIZE), 1):
        with (FOLDER / f"types_input_{part:02d}.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows({k: graded[i][k] for k in fields} for i in ids[start:start + SIZE])
    print("types input", len(ids))


def merge():
    rows = []
    for batch in sorted(FOLDER.glob("batch_*.csv")):
        graded = FOLDER / batch.name.replace("batch_", "graded_")
        with graded.open(encoding="utf-8-sig") as stream:
            rows += list(csv.DictReader(stream))
    with (STUDY / "review" / "sheet_followup.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows({k: r.get(k, "") for k in FIELDS} for r in rows)
    print("merged", len(rows))


if __name__ == "__main__":
    {"build-main": build_main, "build-holdout": build_holdout, "build-types": build_types, "merge": merge}[sys.argv[1]]()
