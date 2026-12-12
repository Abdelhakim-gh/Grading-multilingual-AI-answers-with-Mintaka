"""Draw a blind, weighted sample of the natural answers."""

from collections import defaultdict

import numpy as np

from mgrade.difficult import BASE_URL

REVIEW_FIELDS = (
    "item_id", "question", "lang", "key_label", "key_qid", "key_url", "answer",
    "true_qid", "true_grade", "answer_in_lang", "short_name", "check_seconds",
    "helper_proposed_qid", "note",
)
WEIGHT_FIELDS = ("item_id", "stratum", "pattern", "inclusion_probability")
HELPER_LANGUAGES = {"de", "es"}


def draw_review(items, marks, settings, seed):
    by_item = defaultdict(list)
    for mark in marks:
        by_item[mark["item_id"]].append(mark)
    strata = {"all_agree": [], "disagree": []}
    for item in sorted(items, key=lambda item: item["item_id"]):
        item_marks = by_item[item["item_id"]]
        if not item_marks:
            raise ValueError(f"No marks for review item {item['item_id']}.")
        verdicts = {row["verdict"] for row in item_marks}
        pattern = "|".join(
            f"{row['method']}={row['verdict']}"
            for row in sorted(item_marks, key=lambda row: row["method"])
        )
        stratum = "all_agree" if len(verdicts) == 1 else "disagree"
        strata[stratum].append((item, pattern))

    size = min(settings["sample_size"], len(items))
    if size < 1:
        raise ValueError("A review sample needs at least one item.")
    counts = {name: len(rows) for name, rows in strata.items()}
    target = int(np.ceil(settings["min_all_agree_share"] * size))
    # Give each nonempty stratum a chance of being sampled.
    minimum = max(int(counts["all_agree"] > 0), size - counts["disagree"])
    maximum = min(counts["all_agree"], size - int(counts["disagree"] > 0))
    if minimum > maximum:
        raise ValueError("The review sample is too small to represent both strata.")
    agree = max(minimum, min(target, maximum))
    rng = np.random.default_rng(seed)

    review, weights = [], []
    for stratum, quota in (("all_agree", agree), ("disagree", size - agree)):
        pool = strata[stratum]
        for position in rng.choice(len(pool), quota, replace=False):
            item, pattern = pool[position]
            review.append({
                "item_id": item["item_id"], "question": item["question"], "lang": item["lang"],
                "key_label": item["key_label"], "key_qid": item["key_qid"],
                "key_url": BASE_URL + item["key_qid"], "answer": item["answer"],
            })
            weights.append({
                "item_id": item["item_id"], "stratum": stratum, "pattern": pattern,
                "inclusion_probability": quota / len(pool),
            })
    review = [review[index] for index in rng.permutation(len(review))]
    calibration_pool = [row for row in review if row["lang"] not in HELPER_LANGUAGES]
    calibration_size = min(settings.get("calibration_size", 30), len(calibration_pool))
    calibration = [
        calibration_pool[index] for index in rng.choice(
            len(calibration_pool), calibration_size, replace=False,
        )
    ]
    return review, weights, calibration
