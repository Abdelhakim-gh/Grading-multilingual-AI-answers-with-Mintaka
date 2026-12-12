"""Generate short answers with one model on its assigned Mintaka questions."""

import argparse
from collections import defaultdict
import csv
from pathlib import Path

import numpy as np

from mgrade.config import load_config
from mgrade.difficult import propose
from mgrade.ollama import run_model
from mgrade.official import gold_text
from mgrade.prompts import worked_examples
from mgrade.runlog import read_jsonl, run_log, write_json


def prepare_examples(config):
    paths = config.paths
    example_path = paths["prompts"] / "examples_v0.json"
    if example_path.exists():
        raise FileExistsError(f"Draft examples already exist: {example_path}.")
    pool = paths["frozen"] / "eligible_dev.jsonl"
    split = paths["frozen"] / "dev_splits.csv"
    entities_path = paths["wikidata"] / "entities.jsonl"
    searches_path = paths["wikidata"] / "search.jsonl"
    with run_log(
        "prepare_examples", config, inputs=[pool, split, entities_path, searches_path],
        outputs=[example_path],
    ) as counts:
        with split.open(encoding="utf-8", newline="") as stream:
            ids = {row["id"] for row in csv.DictReader(stream) if row["split"] == "prompt_examples"}
        questions = [row for row in read_jsonl(pool) if row["id"] in ids]
        if len(questions) != 3:
            raise ValueError("The fixed dev split must provide three prompt-example questions.")
        entities = {row["qid"]: row for row in read_jsonl(entities_path)}
        proposals = propose(questions, entities, read_jsonl(searches_path), config.languages)
        examples = worked_examples(questions, proposals, entities, config.languages)
        counts["questions"] = len(questions)
        write_json(example_path, examples)


def assigned_items(config):
    frozen = config.paths["frozen"]
    trial = config["run_name"] == "trial"
    pools = frozen / ("eligible_dev.jsonl" if trial else "eligible_test.jsonl")
    splits = frozen / ("dev_splits.csv" if trial else "test_sample.csv")
    questions = {row["id"]: row for row in read_jsonl(pools)}
    with splits.open(encoding="utf-8", newline="") as stream:
        selection = list(csv.DictReader(stream))
    if trial:
        by_topic = defaultdict(list)
        for row in selection:
            if row["split"] == "trial":
                by_topic[row["topic"]].append(row)
        rng = np.random.default_rng(config.seed)
        writers = tuple(config["ollama"]["models"])
        selection = []
        for topic in config.topics:
            candidates = sorted(by_topic[topic], key=lambda row: row["id"])
            for index, offset in enumerate(rng.permutation(len(candidates))):
                selection.append({**candidates[offset], "writer": writers[index % len(writers)]})

    items = []
    for row in sorted(selection, key=lambda item: item["id"]):
        question = questions[row["id"]]
        for lang in config.languages:
            items.append({
                "item_id": f"{row['id']}:{lang}:nat", "question_id": row["id"],
                "topic": row["topic"], "part": row.get("part", "trial"),
                "in_shared": row.get("in_shared", "").lower() == "true",
                "source": "nat", "writer": row["writer"], "lang": lang,
                "question": question["questions"][lang],
                "key_label": gold_text(question["answer_labels"], lang),
                "key_qid": question["answer_qid"],
            })
    return items, [pools, splits]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--model")
    parser.add_argument("--prepare-examples", action="store_true")
    parser.add_argument("--items", type=Path)
    parser.add_argument("--prompt-version")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    config = load_config(args.config)
    if args.prepare_examples:
        prepare_examples(config)
        return
    if args.model is None:
        parser.error("--model is required when generating answers")
    if args.items is None:
        items, sources = assigned_items(config)
    else:
        items, sources = list(read_jsonl(args.items)), [args.items]
    eligible = [row for row in items if row["writer"] == args.model]
    try:
        run_model(
            config, "writer", args.model, eligible, sources=sources,
            version=args.prompt_version, limit=args.limit,
        )
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
