"""Apply the frozen grading rule mechanically to the follow-up grades (no new judgement).

    cd code && .venv/Scripts/python.exe -m analysis.followup_rule_check

Rule (follow-up grading rules): `correct` means the answer names the key's own entry.
A row graded correct whose true_qid is a different real entry (not empty, not none-local) is set
to wrong. Each change is logged in review/followup_rule_fixes.csv with the original grade.
"""
import csv
from pathlib import Path

STUDY = Path(__file__).resolve().parents[2]
FOLDER = STUDY / "review" / "followup_batches"


def main():
    fixes = []
    for path in sorted(FOLDER.glob("graded_*.csv")):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            fields, rows = reader.fieldnames, list(reader)
        changed = False
        for row in rows:
            qid = row["true_qid"].strip()
            if row["true_grade"] == "correct" and qid and qid != "none-local" and qid != row["key_qid"]:
                fixes.append({"item_id": row["item_id"], "file": path.name, "key_qid": row["key_qid"],
                              "true_qid": qid, "from": "correct", "to": "wrong", "judge_note": row["note"]})
                row["true_grade"] = "wrong"
                row["note"] = (row["note"] + " [rule check: names a different entry]").strip()
                changed = True
        if changed:
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
    log = STUDY / "review" / "followup_rule_fixes.csv"
    exists = log.exists()
    with log.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("item_id", "file", "key_qid", "true_qid", "from", "to", "judge_note"))
        if not exists:
            writer.writeheader()
        writer.writerows(fixes)
    for fix in fixes:
        print(fix)
    print("fixed", len(fixes))


if __name__ == "__main__":
    main()
