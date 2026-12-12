"""Save the stricter ambiguous-name flag for every eligible test and dev question."""

import argparse
from collections import Counter
import csv

from mgrade.ambiguity import flag_rows
from mgrade.cli.select import write_table
from mgrade.config import load_config
from mgrade.runlog import checksums, read_jsonl, run_log, write_json


def run(config):
    paths = config.paths
    test_path = paths["frozen"] / "eligible_test.jsonl"
    entity_path = paths["wikidata"] / "entities.jsonl"
    search_path = paths["wikidata"] / "search.jsonl"
    sample_path = paths["frozen"] / "test_sample.csv"
    out_path = paths["frozen"] / "ambiguity_flags.csv"
    manifest_path = paths["frozen"] / "ambiguity_MANIFEST.json"
    if out_path.exists():
        raise FileExistsError(f"Ambiguity flags are already frozen: {out_path}")
    inputs = [test_path, entity_path, search_path, sample_path]
    with run_log("ambiguity", config, inputs=inputs, outputs=[out_path, manifest_path]) as counts:
        languages = config.languages
        entities = {row["qid"]: row for row in read_jsonl(entity_path)}
        pool = [row for row in read_jsonl(test_path) if row["complete_names"]]
        rows = flag_rows(pool, entities, read_jsonl(search_path), languages)
        with sample_path.open(encoding="utf-8", newline="") as stream:
            sample = {row["id"]: row for row in csv.DictReader(stream)}
        for row in rows:
            row["part"] = sample[row["id"]]["part"] if row["id"] in sample else ""
        fields = ["id", "topic", "part", "ambiguous_any"]
        for lang in languages:
            fields += [f"ambiguous_{lang}", f"same_type_{lang}", f"not_top_{lang}"]
        drawn = [row for row in rows if row["part"]]
        counts.update(
            pool=len(rows),
            pool_ambiguous=sum(row["ambiguous_any"] for row in rows),
            sample=len(drawn),
            sample_ambiguous={
                part: sum(row["ambiguous_any"] for row in drawn if row["part"] == part)
                for part in ("A", "B")
            },
            sample_parts=dict(Counter(row["part"] for row in drawn)),
            sample_answers_ambiguous={
                lang: sum(row[f"ambiguous_{lang}"] for row in drawn) for lang in languages
            },
            missing_label_search={
                lang: sum(row[f"not_top_{lang}"] == "" for row in rows) for lang in languages
            },
        )
        write_table(out_path, rows, fields)
        write_json(manifest_path, {
            "rule": "ambiguous_v1 (same_type OR not_top), fixed before any model answer",
            "inputs": checksums([config.source, *inputs]),
            "outputs": checksums([out_path]),
            "counts": counts,
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    run(load_config(parser.parse_args().config))


if __name__ == "__main__":
    main()
