"""Prepare the difficult-answer review sheet or finalise the confirmed pairs."""

import argparse
from collections import Counter
import csv
import json

from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.difficult import FIELDS, finalise, propose, rebuild_selection
from mgrade.prompts import worked_examples
from mgrade.runlog import read_jsonl, run_log, sha256, write_json, write_jsonl


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _rebuild(config, paths):
    splits_path = paths["frozen"] / "dev_splits.csv"
    dev_path = paths["frozen"] / "eligible_dev.jsonl"
    entity_path = paths["wikidata"] / "entities.jsonl"
    search_path = paths["wikidata"] / "search.jsonl"
    review = paths["review"] / "difficult_candidates.csv"
    revision = paths["frozen"] / "difficult_selection.json"
    examples_path = paths["prompts"] / "examples_v0.json"
    if (paths["frozen"] / "difficult.jsonl").exists() or any(
        paths["results"].parent.glob("*/*_*.jsonl")
    ):
        raise ValueError("Rebuild the unconfirmed difficult cases before running the experiment.")
    if review.exists() and any(
        row.get(field, "").strip() for row in rows(review)
        for field in ("author_ok", "author_replacement", "author_replacement_qid")
    ):
        raise ValueError("The sheet has author edits. Preserve those edits before rebuilding it.")

    with run_log(
        "rebuild_difficult", config,
        inputs=[dev_path, splits_path, entity_path, search_path, review, examples_path],
        outputs=[review, revision, examples_path],
    ) as counts:
        split_rows = rows(splits_path)
        questions = [row for row in read_jsonl(dev_path) if row["complete_names"]]
        entities = {r["qid"]: r for r in read_jsonl(entity_path)}
        proposals = propose(
            questions, entities, read_jsonl(search_path), config.languages, repair=True,
        )
        rebuilt, selected, replacements = rebuild_selection(
            questions, split_rows, proposals, config.seed,
        )
        if len(rebuilt) != len(selected) * 2 * len(config.languages):
            raise ValueError("The rebuilt sheet does not have one pair per question and language.")
        example_ids = {r["id"] for r in split_rows if r["split"] == "prompt_examples"}
        examples = worked_examples(
            [row for row in questions if row["id"] in example_ids],
            [row for row in proposals if row["question_id"] in example_ids],
            entities, config.languages, repair=True,
        )
        counts.update(
            questions=len(selected), rows=len(rebuilt), replacements=len(replacements),
            status=Counter(row["status"] for row in rebuilt),
        )
        write_table(review, rebuilt, FIELDS)
        write_json(examples_path, examples)
        write_json(revision, {
            "rule": "qualified_lookalikes_v1", "seed": config.seed,
            "original_dev_split_sha256": sha256(splits_path),
            "question_ids": selected,
            "replacements": replacements,
            "generated_review_sha256": sha256(review),
            "worked_examples_sha256": sha256(examples_path),
        })


def run(config, *, confirmed=False):
    paths = config.paths
    entity_path = paths["wikidata"] / "entities.jsonl"
    search_path = paths["wikidata"] / "search.jsonl"
    dev_path = paths["frozen"] / "eligible_dev.jsonl"
    splits_path = paths["frozen"] / "dev_splits.csv"
    review = paths["review"] / "difficult_candidates.csv"
    frozen = paths["frozen"] / "difficult.jsonl"
    revision = paths["frozen"] / "difficult_selection.json"
    inputs = [entity_path, search_path, dev_path, splits_path]
    if confirmed:
        inputs.append(review)
        if revision.is_file():
            inputs.append(revision)
    with run_log("difficult", config, inputs=inputs, outputs=[frozen if confirmed else review]) as counts:
        selected = {row["id"] for row in rows(splits_path) if row["split"] == "difficult"}
        if revision.is_file():
            with revision.open(encoding="utf-8") as stream:
                revised = json.load(stream)
            if revised["original_dev_split_sha256"] != sha256(splits_path):
                raise ValueError("The original development splits changed after the difficult set was rebuilt.")
            selected = set(revised["question_ids"])
        entities = {row["qid"]: row for row in read_jsonl(entity_path)}
        questions = [row for row in read_jsonl(dev_path) if row["id"] in selected]
        if len(questions) != len(selected) or not selected:
            raise ValueError("The difficult dev split does not match the eligible dev questions.")
        if confirmed:
            reviewed = rows(review)
            expected = {
                f"{question_id}:{lang}:dif-{kind}"
                for question_id in selected for lang in config.languages for kind in ("alt", "look")
            }
            if len(reviewed) != len(expected) or {row["item_id"] for row in reviewed} != expected:
                raise ValueError("The review sheet must contain every item from the fixed difficult split.")
            key_test_count = config.data.get("difficult", {}).get("key_test_items", 100)
            result = finalise(
                reviewed, entities, key_test_questions=key_test_count // (2 * len(config.languages)),
                require_distinct=revision.is_file(),
            )
            counts.update(confirmed=len(result), key_test=sum(row["key_test"] for row in result))
            write_jsonl(frozen, result)
        else:
            if review.exists():
                raise FileExistsError(f"Review sheet already exists: {review}")
            proposals = propose(questions, entities, read_jsonl(search_path), config.languages)
            counts.update(proposals=len(proposals), status=Counter(row["status"] for row in proposals))
            write_table(review, proposals, FIELDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--finalise", action="store_true")
    mode.add_argument("--rebuild", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    if args.rebuild:
        _rebuild(config, config.paths)
    else:
        run(config, confirmed=args.finalise)


if __name__ == "__main__":
    main()
