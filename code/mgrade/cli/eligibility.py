"""Write the eligible Mintaka pools and the topic counts."""

import argparse

from mgrade.config import load_config
from mgrade.mintaka import load_eligible
from mgrade.runlog import run_log, write_json, write_jsonl


def run(config):
    paths = config.paths
    splits = ("test", "dev")
    inputs = [paths[f"mintaka_{split}"] for split in splits]
    eligible_paths = [paths["frozen"] / f"eligible_{split}.jsonl" for split in splits]
    counts_path = paths["results"].parent / "s1_counts.json"
    info_topics = config.data.get("info_topics", {"history": "history"})
    with run_log(
        "eligibility", config, inputs=inputs, outputs=[*eligible_paths, counts_path]
    ) as counts:
        for split, source, output in zip(splits, inputs, eligible_paths):
            questions, split_counts = load_eligible(
                source, config.languages, {**config.topics, **info_topics}
            )
            counts[split] = split_counts
            write_jsonl(output, (row for row in questions if row["topic"] in config.topics))
        write_json(counts_path, counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    run(load_config(args.config))


if __name__ == "__main__":
    main()
