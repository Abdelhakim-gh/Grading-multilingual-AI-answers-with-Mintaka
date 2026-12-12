"""Grade answer items with the Mintaka and Wikidata name rules."""

from time import thread_time

from mgrade.official import calculate_em, gold_text


def marker1(item):
    start = thread_time()
    labels = item.get("key_labels", {})
    gold = gold_text(labels, item["lang"]) or item.get("key_label")
    if item.get("key_version") == "none" or gold is None:
        verdict, reason = "undecided", "no_key"
    elif calculate_em(item["answer"], gold):
        verdict, reason = "accept", "text_match"
    else:
        verdict, reason = "reject", "text_mismatch"
    return {
        "verdict": verdict,
        "reason": reason,
        "matched_qids": [],
        "cpu_seconds": thread_time() - start,
    }


def marker2(item, index, rules):
    start = thread_time()
    matches = index.candidates(item["lang"], item["answer"], rules)
    if item.get("held_out_of_index"):
        matches.discard(index.canonical_qid(item["held_out_qid"]))
    key = item.get("key_qid")
    if item.get("key_version") == "none" or key is None:
        verdict, reason = "undecided", "no_key"
    elif not matches:
        verdict, reason = "undecided", "none"
    elif len(matches) > 1:
        verdict, reason = "undecided", "several"
    elif index.canonical_qid(key) in matches:
        verdict, reason = "accept", "unique_key"
    else:
        verdict, reason = "reject", "unique_other"
    return {
        "verdict": verdict,
        "reason": reason,
        "matched_qids": sorted(matches),
        "cpu_seconds": thread_time() - start,
    }
