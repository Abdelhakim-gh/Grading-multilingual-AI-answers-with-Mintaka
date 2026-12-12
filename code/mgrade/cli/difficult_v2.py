"""Difficult answers v2.1: build judge inputs, then freeze the judged selection.

    python -m mgrade.cli.difficult_v2 --config config/trial.yaml candidates --reserve 5
    python -m mgrade.cli.difficult_v2 --config config/trial.yaml candidates --reserve 45 --round r2
    python -m mgrade.cli.difficult_v2 --config config/trial.yaml candidates --reserve 75 --round r3 --topic films
    (judges write review/difficult_v2/judged[_<round>]_<lang>.csv and key_checks[_<round>].csv)
    python -m mgrade.cli.difficult_v2 --config config/trial.yaml plan --out FILE
    python -m mgrade.cli.difficult_v2 --config config/trial.yaml select
"""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path

from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.difficult_v2 import (
    CANDIDATE_FIELDS, RULE, RULE_FILL, best_by_slot, candidate_rows, fill_bounds, filled_items,
    question_order, reserve_order,
)
from mgrade.prompts import LOCAL_LABELS, UNCLEAR
from mgrade.runlog import checksums, read_jsonl, run_log, sha256, write_json, write_jsonl

JUDGE_INPUT_FIELDS = (
    "cand_id", "lang", "question", "question_en", "key_label", "key_label_en", "key_description", "text",
)

# Worked examples (fixed). No example question has a plausible wrong look-alike
# in all five languages, so the wrong example uses the other option of a comparison
# question, named as that language's question names it (Wikidata Q265954, the novel).
EXAMPLES = {
    "correct": "0df8aad7", "wrong": "3b4ea56d", "non_answer": "7ebba131",
    "wrong_answer_qid": "Q265954",
    "wrong_answer": {"en": "Slaughterhouse Five", "fr": "Abattoir 5", "ar": "المسلخ الخامس",
                     "de": "Slaughterhouse Five", "es": "Matadero cinco"},
}


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _paths(config):
    paths = config.paths
    folder = paths["review"] / "difficult_v2"
    return {
        "folder": folder,
        "dev": paths["frozen"] / "eligible_dev.jsonl",
        "splits": paths["frozen"] / "dev_splits.csv",
        "entities": paths["wikidata"] / "entities.jsonl",
        "searches": paths["wikidata"] / "search.jsonl",
        "export_manifest": paths["wikidata"] / "MANIFEST.json",
        "reserve": folder / "reserve_order.json",
        "candidates": folder / "candidates.csv",
        "frozen": paths["frozen"] / "difficult.jsonl",
        "trial": paths["frozen"] / "difficult_trial.jsonl",
        "selection": paths["frozen"] / "difficult_selection_v2.json",
        "examples": paths["prompts"] / "examples_v0.json",
    }


def _suffix(round_name):
    return f"_{round_name}" if round_name else ""


def candidates(config, *, reserve_size, round_name="", topic=None):
    p = _paths(config)
    languages = config.languages
    suffix = _suffix(round_name)
    key_input = p["folder"] / f"key_check_input{suffix}.csv"
    with run_log("difficult_v2_candidates", config,
                 inputs=[p["dev"], p["splits"], p["entities"], p["searches"], p["export_manifest"]],
                 outputs=[p["reserve"], p["candidates"], key_input]) as counts:
        dev = list(read_jsonl(p["dev"]))
        by_id = {row["id"]: row for row in dev}
        splits = _rows(p["splits"])
        if p["reserve"].exists():
            order = json.loads(p["reserve"].read_text(encoding="utf-8"))["order"]
        else:
            order = reserve_order(dev, {row["id"] for row in splits}, tuple(config.topics), config.seed)
            write_json(p["reserve"], {"rule": RULE, "seed": config.seed,
                                      "dev_splits_sha256": sha256(p["splits"]), "order": order})
        wanted = [row["id"] for row in splits if row["split"] in ("difficult", "prompt_examples")]
        for name, ids in order.items():
            if topic is None or name == topic:
                wanted += ids[:reserve_size]
        entities = {row["qid"]: row for row in read_jsonl(p["entities"])}
        questions = [by_id[qid] for qid in sorted(set(wanted))]
        rows = candidate_rows(questions, entities, read_jsonl(p["searches"]), languages)
        old = _rows(p["candidates"]) if p["candidates"].exists() else []
        done = {row["cand_id"] for row in old}
        old_questions = {row["question_id"] for row in old}
        new = [row for row in rows if row["cand_id"] not in done and row["question_id"] not in old_questions]
        write_table(p["candidates"], old + new, CANDIDATE_FIELDS)
        for lang in languages:
            write_table(p["folder"] / f"judge_input{suffix}_{lang}.csv",
                        [{f: row[f] for f in JUDGE_INPUT_FIELDS} for row in new if row["lang"] == lang],
                        JUDGE_INPUT_FIELDS)
        new_questions = [q for q in questions if q["id"] not in old_questions]
        write_table(key_input, [{
            "question_id": q["id"], "topic": q["topic"], "question_en": q["questions"]["en"],
            "key_label_en": q["answer_labels"]["en"], "key_qid": q["answer_qid"],
            "key_description": entities[q["answer_qid"]].get("description") or "",
        } for q in new_questions], ("question_id", "topic", "question_en", "key_label_en", "key_qid",
                                    "key_description"))
        counts.update(questions=len(questions), new_questions=len(new_questions),
                      candidates=len(old) + len(new), new=len(new),
                      by_kind=dict(Counter(row["kind"] for row in new)))


def _judgements(folder, languages):
    judged, paths = {}, []
    for lang in languages:
        for path in sorted(folder.glob(f"judged*_{lang}.csv")):
            paths.append(path)
            for row in _rows(path):
                verdict = row["verdict"].strip().lower()
                plausible = row["plausible"].strip().lower()
                if verdict not in {"correct", "wrong", "ambiguous"} or plausible not in {"yes", "no"}:
                    raise ValueError(f"Bad judgement for {row['cand_id']}: {verdict!r}, {plausible!r}")
                if row["cand_id"] in judged:
                    raise ValueError(f"Judged twice: {row['cand_id']}")
                judged[row["cand_id"]] = {**row, "verdict": verdict, "plausible": plausible}
    return judged, paths


def _key_checks(folder):
    checks, paths = {}, sorted(folder.glob("key_checks*.csv"))
    for path in paths:
        for row in _rows(path):
            checks[row["question_id"]] = row["key_ok"].strip().lower()
    return checks, paths


def _examples(by_id, cands, judged, languages):
    right = EXAMPLES["correct"]
    best = best_by_slot([row for row in cands if row["question_id"] == right], judged)
    output = {"_source": {"rule": RULE_FILL, **{k: v for k, v in EXAMPLES.items() if k != "wrong_answer"}}}
    for lang in languages:
        alt = best.get((right, lang, "alt"))
        if alt is None:
            raise ValueError(f"No judged correct other name for the worked example in {lang}.")
        real, none, writer = [], [], []
        for qid, answer, label in (
            (right, alt["text"], "correct"),
            (EXAMPLES["wrong"], EXAMPLES["wrong_answer"][lang], "wrong"),
            (EXAMPLES["non_answer"], UNCLEAR[lang], "wrong"),
        ):
            question = by_id[qid]["questions"][lang]
            gold = by_id[qid]["answer_labels"][lang]
            given = f"Given answer: {answer}\nVerdict: {label}"
            real.append(f"Question: {question}\nAnswer key: {gold} (Wikidata {by_id[qid]['answer_qid']})\n{given}")
            none.append(f"Question: {question}\n{given}")
        # Writer examples do not depend on the marker roles: always in sorted question order.
        for qid in sorted((EXAMPLES["correct"], EXAMPLES["wrong"], EXAMPLES["non_answer"])):
            writer.append(f"Question: {by_id[qid]['questions'][lang]}\nAnswer: {by_id[qid]['answer_labels'][lang]}")
        output[lang] = {"writer": "\n\n".join(writer),
                        "marker": {"real": "\n\n".join(real), "swap": "\n\n".join(real), "none": "\n\n".join(none)},
                        "labels": LOCAL_LABELS[lang]}
    return output


def _fill_plan(p, config):
    """Load everything and run fill_bounds (see mgrade.difficult_v2)."""
    languages = config.languages
    judged, judged_paths = _judgements(p["folder"], languages)
    key_ok, key_paths = _key_checks(p["folder"])
    dev = {row["id"]: row for row in read_jsonl(p["dev"])}
    splits = _rows(p["splits"])
    reserve = json.loads(p["reserve"].read_text(encoding="utf-8"))
    if reserve["dev_splits_sha256"] != sha256(p["splits"]):
        raise ValueError("The development splits changed after the reserve order was fixed.")
    cands = _rows(p["candidates"])
    if extra := sorted(judged.keys() - {row["cand_id"] for row in cands}):
        raise ValueError(f"{len(extra)} judgements match no candidate. First: {extra[0]}")
    if missing := sorted({row["question_id"] for row in cands} - key_ok.keys()):
        raise ValueError(f"{len(missing)} questions have no key check. First: {missing[0]}")
    # Consistency rule: a look-alike entry is used as a wrong answer only if every
    # judgement of that entry within the same question, in any language, says wrong.
    disputed = {(row["question_id"], row["text_qid"]) for row in cands
                if row["kind"] == "look" and row["cand_id"] in judged
                and judged[row["cand_id"]]["verdict"] != "wrong"}
    usable_judged = dict(judged)
    for row in cands:
        if row["kind"] == "look" and (row["question_id"], row["text_qid"]) in disputed \
                and row["cand_id"] in judged and judged[row["cand_id"]]["verdict"] == "wrong":
            usable_judged[row["cand_id"]] = {**judged[row["cand_id"]], "verdict": "disputed"}
    examples = {row["id"] for row in splits if row["split"] == "prompt_examples"}
    original = [row["id"] for row in splits if row["split"] == "difficult"]
    topic_of = {qid: row["topic"] for qid, row in dev.items()}
    order = question_order(original, reserve["order"], topic_of)
    judged_questions = {row["question_id"] for row in cands}
    order = {topic: [qid for qid in ids if qid in judged_questions and qid not in examples]
             for topic, ids in order.items()}
    pool = [row for row in cands if row["question_id"] not in examples]
    unjudged = [row for row in pool if row["cand_id"] not in judged]
    chosen, short, settled, needed = fill_bounds(order, pool, usable_judged, key_ok, languages)
    return {"judged": judged, "judged_paths": judged_paths, "key_ok": key_ok, "key_paths": key_paths,
            "dev": dev, "splits": splits, "cands": cands, "usable_judged": usable_judged,
            "chosen": chosen, "short": short, "settled": settled, "needed": needed,
            "unjudged": unjudged, "judged_questions": judged_questions}


def plan_cmd(config, out):
    p = _paths(config)
    plan = _fill_plan(p, config)
    write_table(out, [{f: row[f] for f in JUDGE_INPUT_FIELDS} for row in plan["needed"]], JUDGE_INPUT_FIELDS)
    print(json.dumps({"settled": plan["settled"], "unjudged": len(plan["unjudged"]),
                      "needed": len(plan["needed"]), "shortfall_if_none_usable": plan["short"]}, indent=1))


def select_cmd(config):
    p = _paths(config)
    languages = config.languages
    plan = _fill_plan(p, config)
    judged, key_ok, cands, dev = plan["judged"], plan["key_ok"], plan["cands"], plan["dev"]
    judged_questions = plan["judged_questions"]
    inputs = [p["dev"], p["splits"], p["reserve"], p["candidates"], *plan["key_paths"], *plan["judged_paths"]]
    outputs = [p["frozen"], p["trial"], p["selection"], p["examples"]]
    with run_log("difficult_v2_select", config, inputs=inputs, outputs=outputs) as counts:
        if p["frozen"].exists():
            raise FileExistsError(f"The difficult set is already frozen: {p['frozen']}")
        if not plan["settled"]:
            raise SystemExit(f"{len(plan['needed'])} unjudged candidates could still change the selection; run plan.")
        chosen, short = plan["chosen"], plan["short"]
        counts.update(shortfall=short, unjudged_not_needed=len(plan["unjudged"]),
                      disputed_look_rows=sum(v["verdict"] == "disputed" for v in plan["usable_judged"].values()))
        if short:
            raise SystemExit(f"Not enough judged items yet: {short}")
        key_of = {qid: row["answer_qid"] for qid, row in dev.items()}
        items = filled_items(chosen, judged, languages, key_of)
        worked = _examples(dev, cands, judged, languages)
        write_jsonl(p["frozen"], items)
        write_jsonl(p["trial"], [row for row in items if row["trial"]])
        write_json(p["examples"], worked)
        verdicts = Counter((row["kind"], judged[row["cand_id"]]["verdict"], judged[row["cand_id"]]["plausible"])
                           for row in cands if row["cand_id"] in judged)
        counts.update(
            items=len(items), questions=len({row["question_id"] for row in items}),
            by_lang_kind={f"{l}:{k}": n for (l, k), n in sorted(Counter((r["lang"], r["source"]) for r in items).items())},
            key_test=sum(row["key_test"] for row in items), trial=sum(row["trial"] for row in items),
            held_out=sum(row["held_out_of_index"] for row in items),
            key_not_ok=sorted(q for q in judged_questions if key_ok.get(q) != "yes"),
            verdicts={"|".join(key): value for key, value in sorted(verdicts.items())},
        )
        write_json(p["selection"], {
            "rule": RULE_FILL, "seed": config.seed,
            "judge": "Round 1: Grader B. Round 2: Grader A, same rules.",
            "inputs": checksums(inputs), "outputs": checksums([p["frozen"], p["trial"], p["examples"]]),
            "counts": counts,
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("candidates")
    build.add_argument("--reserve", type=int, default=5, help="reserve questions per topic, counted from the start")
    build.add_argument("--round", default="", help="suffix for this round's judge input files")
    build.add_argument("--topic", help="extend only this topic's reserve (the others keep their questions)")
    plan = sub.add_parser("plan", help="list the unjudged candidates that could still change the selection")
    plan.add_argument("--out", required=True)
    sub.add_parser("select")
    args = parser.parse_args()
    config = load_config(args.config)
    if args.command == "candidates":
        candidates(config, reserve_size=args.reserve, round_name=args.round, topic=args.topic)
    elif args.command == "plan":
        plan_cmd(config, Path(args.out))
    else:
        select_cmd(config)


if __name__ == "__main__":
    main()
