"""Draw the fixed test and dev samples using the saved Wikidata export."""

import argparse
from collections import Counter
import csv
import json

import numpy as np

from mgrade.config import load_config
from mgrade.runlog import atomic_text, checksums, read_jsonl, run_log, sha256, write_json
from mgrade.select import DEV_SPLITS, FLAGS, draw_dev_splits, draw_test_sample, flag_pool


def write_table(path, rows, fields):
    with atomic_text(path) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run(config):
    paths = config.paths
    test_path = paths["frozen"] / "eligible_test.jsonl"
    dev_path = paths["frozen"] / "eligible_dev.jsonl"
    entity_path = paths["wikidata"] / "entities.jsonl"
    export_manifest = paths["wikidata"] / "MANIFEST.json"
    sample_path = paths["frozen"] / "test_sample.csv"
    splits_path = paths["frozen"] / "dev_splits.csv"
    counts_path = paths["results"].parent / "s3_shared_name_table.csv"
    manifest_path = paths["frozen"] / "MANIFEST.json"
    inputs = [test_path, dev_path, entity_path, export_manifest]
    outputs = [sample_path, splits_path, counts_path]
    with run_log("select", config, inputs=inputs, outputs=[*outputs, manifest_path]) as counts:
        with export_manifest.open(encoding="utf-8") as stream:
            export = json.load(stream)
        if export["counts"]["split"] != "both" or export["counts"]["limit"] is not None:
            raise ValueError("Selection needs the full Wikidata export for both Mintaka splits.")
        if sha256(entity_path) != export["outputs"].get(str(entity_path)):
            raise ValueError("Wikidata entity data do not match the export manifest.")
        for path in (test_path, dev_path):
            if sha256(path) != export["inputs"].get(str(path)):
                raise ValueError(f"Eligible pool changed after the Wikidata export: {path}")

        test = list(read_jsonl(test_path))
        dev = list(read_jsonl(dev_path))
        if len({row["id"] for row in test + dev}) != len(test) + len(dev):
            raise ValueError("Duplicate question IDs in the Mintaka pools.")
        entities = {row["qid"]: row for row in read_jsonl(entity_path)}
        missing = {row["answer_qid"] for row in test + dev} - entities.keys()
        if missing:
            raise ValueError(f"Wikidata export has no records for {len(missing)} answer IDs.")

        flags, fame_median, shared = flag_pool(test, entities, config.languages)
        rng = np.random.default_rng(config.seed)
        sample, fill = draw_test_sample(test, flags, config["sample"], rng)
        dev_settings = config.data.get("dev_splits", DEV_SPLITS)
        splits = draw_dev_splits(dev, tuple(config.topics), dev_settings, rng)

        counts.update(
            tests=len(sample),
            dev=len(splits),
            part=dict(Counter(row["part"] for row in sample)),
            topic=dict(Counter(row["topic"] for row in sample)),
            writer=dict(Counter(row["writer"] for row in sample)),
            flag={name: sum(flags[row["id"]][name] for row in sample) for name in FLAGS},
            shared=sum(row["in_shared"] for row in sample),
            dev_split=dict(Counter(row["split"] for row in splits)),
        )
        write_table(sample_path, sample, ("id", "topic", "part", "writer", "in_shared", "flags"))
        write_table(splits_path, splits, ("id", "topic", "split"))
        write_table(counts_path, shared, ("lang", "answers_checked", "answers_shared", "share"))
        write_json(manifest_path, {
            "seed": config.seed,
            "rules": "rules_v1",
            "median_sitelink_count": fame_median,
            "inputs": checksums([config.source, *inputs]),
            "outputs": checksums(outputs),
            "counts": counts,
            "part_a_fill": fill,
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    run(load_config(args.config))


if __name__ == "__main__":
    main()
