"""Second-grader checks of the follow-up grades by Grader C.

    cd code && .venv/Scripts/python.exe -m analysis.followup_recheck build   # hold-out sample (already built)
    cd code && .venv/Scripts/python.exe -m analysis.followup_recheck score

Check A: a seeded 50 (seed 20261124) of the 707 Grader B hold-out grades (rows h_*), after the rule check,
re-graded blind by Grader C in review/followup_batches/graded_recheck.csv.
Check B: a seeded 50 (seed 20261124) of the 192 Grader A grades of main-run name-check acceptances (rows m_*),
re-graded blind by Grader C in review/followup_batches/graded_recheck_main.csv.
Both checks used the same grading rules and saw no earlier grade.
Writes results/holdout/followup_recheck.json.
"""
import csv
import json
import random
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parents[2]
FOLDER = STUDY / "review" / "followup_batches"
FIELDS = ("item_id", "question", "lang", "key_label", "key_qid", "key_url", "answer", "true_qid",
          "true_grade", "answer_in_lang", "short_name", "check_seconds", "helper_proposed_qid", "note")
CHECKS = {"A_holdout": ("graded_h_*.csv", "graded_recheck.csv"),
          "B_main": ("graded_m_*.csv", "graded_recheck_main.csv")}


def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def grades(pattern):
    return {r["item_id"]: r for path in sorted(FOLDER.glob(pattern)) for r in rows(path)}


def build():
    batch = FOLDER / "batch_recheck.csv"
    if batch.exists():
        raise FileExistsError(batch)
    first = grades("graded_h_*.csv")
    sample = random.Random(20261124).sample(sorted(first), 50)
    with batch.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        for item_id in sample:
            writer.writerow({k: first[item_id][k] for k in FIELDS[:7]})


def score():
    out = {}
    for name, (pattern, graded) in CHECKS.items():
        first = grades(pattern)
        second = rows(FOLDER / graded)
        pairs = [(first[r["item_id"]]["true_grade"], r["true_grade"].strip().lower()) for r in second]
        out[name] = {
            "n": len(pairs), "agree": sum(a == b for a, b in pairs),
            "first_grades": {g: sum(a == g for a, _ in pairs) for g in ("correct", "wrong", "ambiguous")},
            "disagreements": [{"item_id": r["item_id"], "first": first[r["item_id"]]["true_grade"],
                               "grader_c": r["true_grade"], "answer": r["answer"], "key": r["key_label"],
                               "first_note": first[r["item_id"]]["note"], "grader_c_note": r["note"]}
                              for r in second if first[r["item_id"]]["true_grade"] != r["true_grade"].strip().lower()],
        }
        print(f"{name}: Grader C agrees on {out[name]['agree']} of {out[name]['n']}")
        for d in out[name]["disagreements"]:
            print("  ", d)
    (STUDY / "results" / "holdout" / "followup_recheck.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    {"build": build, "score": score}[sys.argv[1]]()
