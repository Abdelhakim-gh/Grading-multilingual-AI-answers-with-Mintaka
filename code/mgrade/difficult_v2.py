"""Difficult answers v2: plain Wikidata names, judged by meaning (rule fixed).

Why v2. In v1 the true grade of a constructed answer came from which Wikidata entry owns
the text. That is circular, because the study tests whether Wikidata names give a
trustworthy grade. It also produced rows such as "République française" marked wrong
for France. v2 separates the two steps:

1. Wikidata proposes candidates. Other names of the answer ("alt") come from its own
   labels and aliases in the language. Possible wrong answers ("look") are the plain
   labels of other entries returned by the saved searches for the answer's names.
   No brackets, no text in another script, no text equal to a name of the answer.
2. A judge who sees only the question, the answer key and the candidate text decides
   whether the text answers the question (correct / wrong / ambiguous) and whether a
   person could plausibly give it as an answer. The judge does not see which entry
   owns the text. The judge also checks whether the Mintaka key itself is right.
3. Selection is mechanical: for each question and language, the first-ranked "alt"
   judged correct and plausible and the first-ranked "look" judged wrong and plausible.
   A question that lacks either in any language, or whose key is not confirmed, is
   replaced by the next usable question of the same topic from a reserve order fixed
   by the seed before any judging.
"""

from collections import defaultdict
import unicodedata

import numpy as np

from mgrade.names import normalise
from mgrade.official import gold_text
from mgrade.wikidata import entity_label, entity_names

RULE = "plain_names_judged_v2"
PER_KIND = {"alt": 3, "look": 4}
NON_ENTITY_TYPES = {"Q4167410", "Q13406463", "Q3331189", "Q11266439", "Q4167836"}
CANDIDATE_FIELDS = (
    "cand_id", "question_id", "topic", "lang", "kind", "rank", "question", "question_en",
    "key_label", "key_label_en", "key_description", "text", "text_qid",
)
JUDGE_FIELDS = ("cand_id", "verdict", "plausible", "reason")
KEY_FIELDS = ("question_id", "key_ok", "reason")


def _is_arabic(text):
    return any(
        unicodedata.category(char).startswith("L") and unicodedata.name(char, "").startswith("ARABIC ")
        for char in text
    )


def usable_text(text, lang):
    return bool(text and text.strip()) and "(" not in text and ")" not in text \
        and len(text) <= 60 and _is_arabic(text) == (lang == "ar")


def edit_ratio(left, right):
    previous = list(range(len(right) + 1))
    for row, left_char in enumerate(left, start=1):
        current = [row]
        for column, right_char in enumerate(right, start=1):
            current.append(min(previous[column] + 1, current[column - 1] + 1,
                               previous[column - 1] + (left_char != right_char)))
        previous = current
    return previous[-1] / max(len(left), len(right), 1)


def _key_names(question, key, lang):
    names = {normalise(name, lang, "rules_v1") for name in entity_names(key, lang)}
    names.add(normalise(gold_text(question["answer_labels"], lang), lang, "rules_v1"))
    return names - {""}


def alt_candidates(question, key, lang):
    gold = normalise(gold_text(question["answer_labels"], lang), lang, "rules_v1")
    seen, out = {gold}, []
    for name in entity_names(key, lang):
        value = normalise(name, lang, "rules_v1")
        if value in seen or not usable_text(name, lang):
            continue
        seen.add(value)
        out.append((name, key.get("canonical_qid", key["qid"])))
        if len(out) == PER_KIND["alt"]:
            break
    return out


def look_candidates(question, key, lang, found_ids, entities):
    key_id = key.get("canonical_qid", key["qid"])
    names = _key_names(question, key, lang)
    types = set(key.get("p31") or ())
    ranked = []
    for qid in sorted(found_ids):
        other = entities.get(qid)
        if not other or other.get("missing") or other.get("canonical_qid", qid) == key_id:
            continue
        if NON_ENTITY_TYPES & set(other.get("p31") or ()):
            continue
        text = entity_label(other, lang)
        if not usable_text(text, lang):
            continue
        value = normalise(text, lang, "rules_v1")
        if value in names:
            continue
        distance = min(edit_ratio(value, name) for name in names)
        same_type = bool(types & set(other.get("p31") or ()))
        ranked.append((round(distance, 3), not same_type, -(other.get("sitelink_count") or 0), qid, text, value))
    out, seen = [], set()
    for *_, qid, text, value in sorted(ranked):
        if value in seen:
            continue
        seen.add(value)
        out.append((text, qid))
        if len(out) == PER_KIND["look"]:
            break
    return out


def found_by_answer(searches):
    found = defaultdict(set)
    for search in searches:
        for qid in search["source_qids"]:
            found[qid, search["lang"]].update(hit["id"] for hit in search["hits"])
    return found


def candidate_rows(questions, entities, searches, languages):
    found = found_by_answer(searches)
    rows = []
    for question in sorted(questions, key=lambda row: row["id"]):
        key = entities[question["answer_qid"]]
        for lang in languages:
            base = {
                "question_id": question["id"], "topic": question["topic"], "lang": lang,
                "question": question["questions"][lang], "question_en": question["questions"]["en"],
                "key_label": gold_text(question["answer_labels"], lang),
                "key_label_en": question["answer_labels"]["en"],
                "key_description": key.get("description") or "",
            }
            groups = (
                ("alt", alt_candidates(question, key, lang)),
                ("look", look_candidates(question, key, lang, found[question["answer_qid"], lang], entities)),
            )
            for kind, candidates in groups:
                for rank, (text, qid) in enumerate(candidates, start=1):
                    rows.append({
                        **base, "kind": kind, "rank": rank, "text": text, "text_qid": qid,
                        "cand_id": f"{question['id']}:{lang}:{kind}{rank}",
                    })
    return rows


def reserve_order(questions, used_ids, topics, seed):
    """Seeded order of spare dev questions per topic, fixed before any judging."""
    rng = np.random.default_rng([seed, 2])
    order = {}
    for topic in topics:
        pool = sorted(row["id"] for row in questions
                      if row["topic"] == topic and row["complete_names"] and row["id"] not in used_ids)
        order[topic] = [pool[index] for index in rng.permutation(len(pool))]
    return order


def choose(question_id, candidates, judgements, languages):
    """Return {lang: {"alt": row, "look": row}} or None if the question is not usable."""
    picked = {}
    for lang in languages:
        pair = {}
        for kind, wanted in (("alt", "correct"), ("look", "wrong")):
            options = sorted(
                (row for row in candidates
                 if row["question_id"] == question_id and row["lang"] == lang and row["kind"] == kind),
                key=lambda row: int(row["rank"]),
            )
            for row in options:
                judged = judgements.get(row["cand_id"])
                if judged and judged["verdict"] == wanted and judged["plausible"] == "yes":
                    pair[kind] = row
                    break
        if set(pair) != {"alt", "look"}:
            return None
        picked[lang] = pair
    return picked


def select(original_ids, topic_of, reserve, candidates, judgements, key_checks, languages):
    """Keep usable original questions; replace the rest from the reserve, in order."""
    def usable(qid):
        if key_checks.get(qid, {}).get("key_ok") != "yes":
            return None
        return choose(qid, candidates, judgements, languages)

    chosen, replacements, needs_judging = {}, [], []
    cursor = {topic: 0 for topic in reserve}
    for qid in sorted(original_ids, key=lambda value: (topic_of[value], value)):
        picked = usable(qid)
        if picked is not None:
            chosen[qid] = picked
            continue
        topic = topic_of[qid]
        while True:
            if cursor[topic] >= len(reserve[topic]):
                raise ValueError(f"Reserve exhausted for {topic}.")
            spare = reserve[topic][cursor[topic]]
            cursor[topic] += 1
            if spare not in key_checks:
                needs_judging.append(spare)
                break
            picked = usable(spare)
            if picked is not None:
                chosen[spare] = picked
                replacements.append({"original_id": qid, "replacement_id": spare, "topic": topic})
                break
    return chosen, replacements, needs_judging


def frozen_items(chosen, judgements, key_test_questions=10, trial_questions=2):
    ids = sorted(chosen)
    key_test = set(ids[:key_test_questions])
    trial = set(ids[:trial_questions])
    items, alt_count = [], 0
    for qid in ids:
        for lang, pair in sorted(chosen[qid].items()):
            alt_count += 1
            held = alt_count % 5 == 0
            for kind in ("alt", "look"):
                row = pair[kind]
                judged = judgements[row["cand_id"]]
                is_alt = kind == "alt"
                items.append({
                    "item_id": f"{qid}:{lang}:dif-{kind}", "question_id": qid, "topic": row["topic"],
                    "lang": lang, "question": row["question"], "key_label": row["key_label"],
                    "key_qid": pair["alt"]["text_qid"], "source": f"dif-{kind}", "part": "difficult",
                    "answer": row["text"], "true_qid": row["text_qid"],
                    "true_grade": "correct" if is_alt else "wrong",
                    "truth_source": "judge", "judge_reason": judged.get("reason", ""),
                    "cand_id": row["cand_id"],
                    "swap_key_label": pair["look"]["text"], "swap_key_qid": pair["look"]["text_qid"],
                    "key_test": qid in key_test, "trial": qid in trial,
                    "held_out_of_index": held and is_alt,
                    "held_out_qid": pair["alt"]["text_qid"] if held and is_alt else None,
                    "qualifier": "", "qualifier_source": "", "close_name_language": "",
                })
    return items


# ---------------------------------------------------------------------------
# Fill by language (rule v2.1, author decision, before any marking).
# Wikidata rarely offers a plausible wrong look-alike in all five languages of one
# question, so each language is filled on its own from the same ordered question list.

RULE_FILL = "plain_names_judged_v2.1_fill_by_language"


def best_by_slot(candidates, judgements):
    """First-ranked usable alt and look for each (question, language)."""
    best = {}
    for row in sorted(candidates, key=lambda r: (r["question_id"], r["lang"], r["kind"], int(r["rank"]))):
        judged = judgements.get(row["cand_id"])
        if not judged or judged["plausible"] != "yes":
            continue
        wanted = "correct" if row["kind"] == "alt" else "wrong"
        if judged["verdict"] == wanted:
            best.setdefault((row["question_id"], row["lang"], row["kind"]), row)
    return best


def question_order(original_ids, reserve, topic_of):
    """Per topic: the original difficult questions by ID, then the seeded reserve order."""
    order = {}
    for topic, spare in reserve.items():
        firsts = sorted(qid for qid in original_ids if topic_of[qid] == topic)
        order[topic] = firsts + [qid for qid in spare if qid not in firsts]
    return order


def fill_by_language(order, best, key_ok, languages, *, per_topic=10, pairs_per_lang=10):
    """Return chosen items as {(lang, qid): {"alt": row?, "look": row?, "pair": bool}} and shortfalls."""
    topics = sorted(order)
    pair_cap = {topic: -(-pairs_per_lang // len(topics)) for topic in topics}
    chosen, short = {}, {}
    for lang in languages:
        taken = {topic: {"alt": 0, "look": 0, "pair": 0} for topic in topics}
        total_pairs = 0
        usable = {topic: [qid for qid in order[topic] if key_ok.get(qid) == "yes"] for topic in topics}
        # 1. Full pairs for the key test, round-robin over topics in question order.
        cursor = {topic: 0 for topic in topics}
        progress = True
        while total_pairs < pairs_per_lang and progress:
            progress = False
            for topic in topics:
                if total_pairs >= pairs_per_lang or taken[topic]["pair"] >= pair_cap[topic]:
                    continue
                while cursor[topic] < len(usable[topic]):
                    qid = usable[topic][cursor[topic]]
                    cursor[topic] += 1
                    alt, look = best.get((qid, lang, "alt")), best.get((qid, lang, "look"))
                    if alt and look:
                        chosen[lang, qid] = {"alt": alt, "look": look, "pair": True}
                        for key in ("alt", "look", "pair"):
                            taken[topic][key] += 1
                        total_pairs += 1
                        progress = True
                        break
        # 2. Fill the remaining correct and wrong slots independently.
        for kind in ("alt", "look"):
            for topic in topics:
                for qid in usable[topic]:
                    if taken[topic][kind] >= per_topic:
                        break
                    row = best.get((qid, lang, kind))
                    if row is None or (lang, qid) in chosen and kind in chosen[lang, qid]:
                        continue
                    chosen.setdefault((lang, qid), {"pair": False})[kind] = row
                    taken[topic][kind] += 1
        for topic in topics:
            for kind in ("alt", "look"):
                if taken[topic][kind] < per_topic:
                    short[f"{lang}:{topic}:{kind}"] = per_topic - taken[topic][kind]
        if total_pairs < pairs_per_lang:
            short[f"{lang}:pairs"] = pairs_per_lang - total_pairs
    return chosen, short


def _signature(chosen):
    return {key: (entry.get("alt", {}).get("cand_id"), entry.get("look", {}).get("cand_id"), entry["pair"])
            for key, entry in chosen.items()}


def fill_bounds(order, pool, judgements, key_ok, languages, **fill_args):
    """Fill twice: unjudged alt rows assumed unusable, then assumed usable.

    fill_by_language is one greedy pass in a fixed question order, so if both fills agree,
    no unjudged row can change the selection. Returns (chosen, short, settled, needed);
    `needed` holds every unjudged row in a (question, language) whose alt slot the
    hopeful fill would take from an unjudged row.
    """
    unjudged = [row for row in pool if row["cand_id"] not in judgements]
    if any(row["kind"] != "alt" for row in unjudged):
        raise ValueError("Every look-alike row must be judged; the consistency rule needs them all.")
    hopeful = dict(judgements)
    for row in unjudged:
        hopeful[row["cand_id"]] = {"verdict": "correct", "plausible": "yes", "assumed": True}
    chosen, short = fill_by_language(order, best_by_slot(pool, judgements), key_ok, languages, **fill_args)
    hope, hope_short = fill_by_language(order, best_by_slot(pool, hopeful), key_ok, languages, **fill_args)
    slots = {(entry["alt"]["question_id"], lang) for (lang, _), entry in hope.items()
             if "alt" in entry and entry["alt"]["cand_id"] not in judgements}
    needed = [row for row in unjudged if (row["question_id"], row["lang"]) in slots]
    settled = _signature(chosen) == _signature(hope) and short == hope_short
    return chosen, short, settled, needed


def filled_items(chosen, judgements, languages, key_of, *, trial_pairs_per_lang=2):
    items = []
    for lang in languages:
        entries = sorted((qid, entry) for (code, qid), entry in chosen.items() if code == lang)
        alt_count, trial_pairs = 0, 0
        for qid, entry in entries:
            pair = entry["pair"]
            trial = pair and trial_pairs < trial_pairs_per_lang
            trial_pairs += trial
            for kind in ("alt", "look"):
                row = entry.get(kind)
                if row is None:
                    continue
                is_alt = kind == "alt"
                held = False
                if is_alt:
                    alt_count += 1
                    held = alt_count % 5 == 0
                look = entry.get("look") if pair else None
                items.append({
                    "item_id": f"{qid}:{lang}:dif-{kind}", "question_id": qid, "topic": row["topic"],
                    "lang": lang, "question": row["question"], "key_label": row["key_label"],
                    "key_qid": key_of[qid],
                    "source": f"dif-{kind}", "part": "difficult",
                    "answer": row["text"], "true_qid": row["text_qid"],
                    "true_grade": "correct" if is_alt else "wrong",
                    "truth_source": "judge", "judge_reason": judgements[row["cand_id"]].get("reason", ""),
                    "cand_id": row["cand_id"],
                    "swap_key_label": look["text"] if look else None,
                    "swap_key_qid": look["text_qid"] if look else None,
                    "key_test": pair, "trial": trial,
                    "held_out_of_index": held, "held_out_qid": row["text_qid"] if held else None,
                    "qualifier": "", "qualifier_source": "", "close_name_language": "",
                })
    return items
