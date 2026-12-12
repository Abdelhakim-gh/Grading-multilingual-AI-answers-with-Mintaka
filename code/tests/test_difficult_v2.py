from mgrade.difficult_v2 import (
    alt_candidates, candidate_rows, frozen_items, look_candidates, reserve_order, select, usable_text,
)

LANGS = ("en", "ar")


def entity(qid, labels, aliases=None, p31=(), count=5):
    return {"qid": qid, "canonical_qid": qid, "labels": labels, "aliases": aliases or {},
            "p31": list(p31), "sitelink_count": count, "description": f"desc {qid}"}


def question(qid, answer, topic="geography"):
    return {"id": qid, "topic": topic, "answer_qid": answer, "complete_names": True,
            "questions": {"en": f"Q {qid}?", "ar": f"س {qid}؟"},
            "answer_labels": {"en": "Maryland", "ar": "ماريلند"}}


ENTITIES = {
    "Q1": entity("Q1", {"en": "Maryland", "ar": "ماريلند"},
                 {"en": ["MD", "State of Maryland", "Maryland (state)"], "ar": ["Maryland", "ميريلاند"]}, ["Q35657"]),
    "Q2": entity("Q2", {"en": "Maryland County", "ar": "مقاطعة ماريلاند"}, p31=["Q1"]),
    "Q3": entity("Q3", {"en": "Maryland"}, p31=["Q4167410"]),           # disambiguation page
    "Q4": entity("Q4", {"en": "Marylands"}, p31=["Q35657"]),
    "Q5": entity("Q5", {"en": "Maryland, Liberia (county)"}),
}


def test_candidates_are_plain_same_script_and_distinct_from_key():
    q = question("a", "Q1")
    alts = [text for text, _ in alt_candidates(q, ENTITIES["Q1"], "en")]
    assert alts == ["MD", "State of Maryland"]                  # bracketed alias dropped
    assert [t for t, _ in alt_candidates(q, ENTITIES["Q1"], "ar")] == ["ميريلاند"]  # Latin alias dropped
    looks = [text for text, _ in look_candidates(q, ENTITIES["Q1"], "en", {"Q2", "Q3", "Q4", "Q5"}, ENTITIES)]
    assert looks == ["Marylands", "Maryland County"]             # closest first; no disambiguation, no brackets
    assert not usable_text("Maryland (condado, Liberia)", "es")


def _judge(rows, wrong_ok=True):
    out = {}
    for row in rows:
        verdict = "correct" if row["kind"] == "alt" else "wrong"
        out[row["cand_id"]] = {"verdict": verdict, "plausible": "yes", "reason": "test"}
    return out


def test_selection_replaces_bad_key_and_unusable_questions_in_reserve_order():
    questions = [question(q, "Q1") for q in ("a", "b", "c", "d")]
    searches = [{"lang": lang, "name": "Maryland", "source_qids": ["Q1"], "hits": [{"id": "Q2"}, {"id": "Q4"}]}
                for lang in LANGS]
    rows = candidate_rows(questions, ENTITIES, searches, LANGS)
    judged = _judge(rows)
    # In question b every Arabic look-alike is judged to be a correct answer, so b is unusable.
    for row in rows:
        if row["question_id"] == "b" and row["lang"] == "ar" and row["kind"] == "look":
            judged[row["cand_id"]]["verdict"] = "correct"
    checks = {"a": {"key_ok": "no"}, "b": {"key_ok": "yes"}, "c": {"key_ok": "yes"}, "d": {"key_ok": "yes"}}
    topic_of = {q["id"]: q["topic"] for q in questions}
    chosen, replacements, needs = select(["a", "b"], topic_of, {"geography": ["c", "d"]}, rows, judged, checks, LANGS)
    assert needs == []
    assert sorted(chosen) == ["c", "d"]
    assert replacements == [
        {"original_id": "a", "replacement_id": "c", "topic": "geography"},
        {"original_id": "b", "replacement_id": "d", "topic": "geography"},
    ]
    items = frozen_items(chosen, judged, key_test_questions=1, trial_questions=1)
    assert len(items) == 2 * 2 * 2
    assert {row["true_grade"] for row in items if row["source"] == "dif-look"} == {"wrong"}
    assert all(row["key_test"] == (row["question_id"] == "c") for row in items)
    alt = next(row for row in items if row["item_id"] == "c:en:dif-alt")
    assert alt["swap_key_label"] == next(r for r in items if r["item_id"] == "c:en:dif-look")["answer"]


def test_selection_asks_for_more_judging_when_reserve_unjudged():
    questions = [question("a", "Q1")]
    rows = candidate_rows(questions, ENTITIES, [], LANGS)   # no searches, so no look-alikes
    chosen, _, needs = select(["a"], {"a": "geography", "z": "geography"}, {"geography": ["z"]},
                              rows, _judge(rows), {"a": {"key_ok": "yes"}}, LANGS)
    assert chosen == {} and needs == ["z"]


def test_reserve_order_is_seeded_and_excludes_used():
    questions = [question(q, "Q1") for q in "abcdef"]
    first = reserve_order(questions, {"a"}, ("geography",), 7)
    assert first == reserve_order(questions, {"a"}, ("geography",), 7)
    assert "a" not in first["geography"] and len(first["geography"]) == 5


def test_fill_by_language_takes_pairs_first_then_fills_each_kind():
    from mgrade.difficult_v2 import best_by_slot, fill_by_language, filled_items
    questions = [question(q, "Q1") for q in ("a", "b", "c")]
    searches = [{"lang": lang, "name": "Maryland", "source_qids": ["Q1"], "hits": [{"id": "Q2"}, {"id": "Q4"}]}
                for lang in LANGS]
    rows = candidate_rows(questions, ENTITIES, searches, LANGS)
    judged = _judge(rows)
    # Question a has no usable Arabic look-alike; c's key is wrong.
    for row in rows:
        if row["question_id"] == "a" and row["lang"] == "ar" and row["kind"] == "look":
            judged[row["cand_id"]]["plausible"] = "no"
    best = best_by_slot(rows, judged)
    chosen, short = fill_by_language({"geography": ["a", "b", "c"]}, best,
                                     {"a": "yes", "b": "yes", "c": "no"}, LANGS, per_topic=2, pairs_per_lang=1)
    assert chosen["en", "a"]["pair"] and chosen["ar", "b"]["pair"]
    assert "look" not in chosen["ar", "a"] and chosen["ar", "a"]["alt"]
    assert ("en", "c") not in chosen
    assert short == {"ar:geography:look": 1}
    items = filled_items(chosen, judged, LANGS, {"a": "Q1", "b": "Q1", "c": "Q1"}, trial_pairs_per_lang=1)
    pairs = [row for row in items if row["key_test"]]
    assert all(row["swap_key_label"] for row in pairs)
    assert all(row["swap_key_label"] is None for row in items if not row["key_test"])
    assert sum(row["trial"] for row in items) == 4          # one pair per language


def test_fill_bounds_lists_only_alts_that_can_change_the_selection():
    from mgrade.difficult_v2 import fill_bounds
    questions = [question(q, "Q1") for q in ("a", "b", "c")]
    searches = [{"lang": lang, "name": "Maryland", "source_qids": ["Q1"], "hits": [{"id": "Q2"}, {"id": "Q4"}]}
                for lang in LANGS]
    rows = candidate_rows(questions, ENTITIES, searches, LANGS)
    order = {"geography": ["a", "b", "c"]}
    key_ok = {"a": "yes", "b": "yes", "c": "yes"}
    args = dict(per_topic=1, pairs_per_lang=1)
    full = _judge(rows)
    # Fully judged: settled, nothing needed.
    chosen, short, settled, needed = fill_bounds(order, rows, full, key_ok, LANGS, **args)
    assert settled and needed == [] and short == {}
    # Alts of b and c unjudged: question a fills every quota, so they cannot matter.
    partial = {k: v for k, v in full.items() if not (k.split(":")[0] in "bc" and ":alt" in k)}
    chosen2, _, settled, needed = fill_bounds(order, rows, partial, key_ok, LANGS, **args)
    assert settled and needed == [] and _sig(chosen2) == _sig(chosen)
    # Alts of a unjudged: the hopeful fill would use them, so they are needed.
    partial = {k: v for k, v in full.items() if not (k.startswith("a:") and ":alt" in k)}
    _, _, settled, needed = fill_bounds(order, rows, partial, key_ok, LANGS, **args)
    assert not settled and {r["question_id"] for r in needed} == {"a"} and all(r["kind"] == "alt" for r in needed)
    # An unjudged higher-ranked alt above a judged one also matters.
    first_alt = next(r["cand_id"] for r in rows if r["question_id"] == "a" and r["lang"] == "en" and r["rank"] in (1, "1")
                     and r["kind"] == "alt")
    partial = {k: v for k, v in full.items() if k != first_alt}
    _, _, settled, needed = fill_bounds(order, rows, partial, key_ok, LANGS, **args)
    assert not settled and [r["cand_id"] for r in needed] == [first_alt]


def _sig(chosen):
    from mgrade.difficult_v2 import _signature
    return _signature(chosen)
