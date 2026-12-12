"""Score saved answer items with Mintaka's text rule and the Wikidata name rules."""

import argparse
from collections import Counter
from pathlib import Path

from mgrade.config import load_config
from mgrade.index import load_index
from mgrade.markers import marker1, marker2
from mgrade.official import gold_text
from mgrade.runlog import read_jsonl, run_log, write_jsonl


def _with_mintaka_key(item, gold_questions):
    if item.get("key_version") == "none":
        return item
    question = gold_questions.get(item["question_id"])
    if question is not None and question["answer_qid"] == item["key_qid"]:
        item = {**item, "key_labels": question["answer_labels"]}
    gold = gold_text(item.get("key_labels", {}), item["lang"]) or item.get("key_label")
    if gold is None:
        raise ValueError(f"Missing Mintaka key label for {item['item_id']}")
    return item


def _key_versions(item):
    yield item
    if item.get("key_test") and item.get("key_version", "real") == "real":
        yield {**item, "key_version": "none", "key_qid": None, "key_label": None}
        yield {**item, "key_version": "swap", "key_qid": item["swap_key_qid"],
               "key_label": item["swap_key_label"]}


def run(config, items_path):
    paths = config.paths
    if isinstance(items_path, (str, Path)):
        items_path = [items_path]
    items_paths = [Path(path).resolve() for path in items_path]
    entities_path = paths["wikidata"] / "entities.jsonl"
    lookup_path = paths["wikidata"] / "answer_lookup.jsonl"
    question_paths = [
        paths["frozen"] / f"eligible_{split}.jsonl" for split in ("dev", "test")
        if (paths["frozen"] / f"eligible_{split}.jsonl").is_file()
    ]
    m1_path = paths["results"] / "marks_m1.jsonl"
    m2_path = paths["results"] / "marks_m2.jsonl"
    settings = config["names"]
    cross_language = settings["cross_language_labels"]
    with run_log(
        "score_names",
        config,
        inputs=[*items_paths, entities_path, lookup_path, *question_paths],
        outputs=[m1_path, m2_path],
    ) as counts:
        index = load_index(
            entities_path,
            config.languages,
            answer_lookup_path=lookup_path,
            cross_language_labels=cross_language,
        )
        questions = {
            row["id"]: row for path in question_paths for row in read_jsonl(path)
        }
        m1, m2 = [], []
        items = (item for path in items_paths for row in read_jsonl(path) for item in _key_versions(row))
        for item in items:
            item = _with_mintaka_key(item, questions)
            base = {
                "item_id": item["item_id"],
                "question_id": item["question_id"],
                "lang": item["lang"],
                "key_version": item.get("key_version", "real"),
            }
            m1.append({**base, "marker": "m1", **marker1(item)})
            for rules in settings["rules"]:
                m2.append({
                    **base,
                    "marker": "m2",
                    "rules": rules,
                    "cross_language_labels": cross_language,
                    **marker2(item, index, rules),
                })
        counts.update(items=len(m1), marker1=Counter(row["verdict"] for row in m1))
        counts["answer_lookup_present"] = lookup_path.is_file()
        counts["marker2"] = {
            rules: Counter(row["verdict"] for row in m2 if row["rules"] == rules)
            for rules in settings["rules"]
        }
        write_jsonl(m1_path, m1)
        write_jsonl(m2_path, m2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--items", type=Path, action="append", required=True)
    args = parser.parse_args()
    run(load_config(args.config), args.items)


if __name__ == "__main__":
    main()
