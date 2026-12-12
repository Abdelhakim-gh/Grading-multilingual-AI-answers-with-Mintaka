"""Draw the hold-out sample (plans/04-followup-plan.md section 2) and write its answer items.

    cd code && .venv/Scripts/python.exe -m analysis.holdout_items

Hold-out = every eligible test question with complete names that is not in test_sample.csv.
Writers: shuffle within topic with seed 20261123, cycle gemma, qwen, aya (as in the main run).
Writes data/frozen/holdout_sample.csv and data/frozen/holdout_items.jsonl (refuses to overwrite)
and prints the counts.
"""
import csv
import json
from pathlib import Path

import numpy as np

from mgrade.official import gold_text

STUDY = Path(__file__).resolve().parents[2]
FROZEN = STUDY / "data" / "frozen"
SEED = 20261123
LANGS = ("en", "fr", "ar", "de", "es")
TOPICS = ("books", "geography", "films")
WRITERS = ("gemma", "qwen", "aya")


def main():
    sample_out, items_out = FROZEN / "holdout_sample.csv", FROZEN / "holdout_items.jsonl"
    for path in (sample_out, items_out):
        if path.exists():
            raise FileExistsError(f"Hold-out already drawn: {path}")
    pool = [json.loads(line) for line in (FROZEN / "eligible_test.jsonl").open(encoding="utf-8")]
    with (FROZEN / "test_sample.csv").open(encoding="utf-8", newline="") as stream:
        used = {row["id"] for row in csv.DictReader(stream)}
    with (FROZEN / "dev_splits.csv").open(encoding="utf-8", newline="") as stream:
        dev = {row["id"] for row in csv.DictReader(stream)}
    left = [q for q in pool if q["complete_names"] and q["id"] not in used]
    assert not {q["id"] for q in left} & dev
    rng = np.random.default_rng(SEED)
    sample = []
    for topic in TOPICS:
        group = sorted((q for q in left if q["topic"] == topic), key=lambda q: q["id"])
        for index, offset in enumerate(rng.permutation(len(group))):
            sample.append({"id": group[offset]["id"], "topic": topic, "part": "H",
                           "writer": WRITERS[index % len(WRITERS)]})
    sample.sort(key=lambda row: row["id"])
    questions = {q["id"]: q for q in left}
    items = []
    for row in sample:
        q = questions[row["id"]]
        for lang in LANGS:
            items.append({
                "item_id": f"{row['id']}:{lang}:nat", "question_id": row["id"], "topic": row["topic"],
                "part": "H", "in_shared": False, "source": "nat", "writer": row["writer"], "lang": lang,
                "question": q["questions"][lang], "key_label": gold_text(q["answer_labels"], lang),
                "key_qid": q["answer_qid"],
            })
    assert all(item["key_label"] for item in items)
    with sample_out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("id", "topic", "part", "writer"))
        writer.writeheader()
        writer.writerows(sample)
    with items_out.open("w", encoding="utf-8") as stream:
        for item in items:
            stream.write(json.dumps(item, ensure_ascii=False) + "\n")
    counts = {t: sum(r["topic"] == t for r in sample) for t in TOPICS}
    writers = {w: sum(r["writer"] == w for r in sample) for w in WRITERS}
    print(f"Drawn {len(sample)} questions {counts}, writers {writers}, {len(items)} items.")


if __name__ == "__main__":
    main()
