"""Save a Wikidata search for every distinct answer and language."""

import argparse
from pathlib import Path
from time import perf_counter

from mgrade.config import load_config
from mgrade.runlog import read_jsonl, run_log, write_jsonl
from mgrade.wikidata import WikidataClient


def run(config, item_paths, *, client=None):
    paths = config.paths
    entities_path = paths["wikidata"] / "entities.jsonl"
    output = paths["wikidata"] / "answer_lookup.jsonl"
    if client is None:
        client = WikidataClient(config["http"], config.languages, paths["wikidata"] / "raw")
    inputs = [*item_paths, entities_path]
    if output.is_file():
        inputs.append(output)
    with run_log("lookup_answers", config, inputs=inputs, outputs=[output]) as counts:
        saved = {(row["lang"], row["name"]): row for row in read_jsonl(output)} if output.exists() else {}
        known = {row["qid"] for row in read_jsonl(entities_path)}
        known.update(entity["qid"] for row in saved.values() for entity in row.get("entities", ()))
        queries = {
            (row["lang"], row["answer"])
            for path in item_paths for row in read_jsonl(path)
        }
        additions = []
        new_ids = set()
        try:
            for lang, name in sorted(queries - saved.keys()):
                start = perf_counter()
                hits = client.search(name, lang) if name.strip() else []
                seconds = perf_counter() - start if name.strip() else 0
                new_ids.update(hit["id"] for hit in hits)
                additions.append({
                    "lang": lang, "name": name, "hits": hits, "lookup_seconds": seconds,
                    "status": "searched" if name.strip() else "empty_answer",
                })
            start = perf_counter()
            details = client.get_entities(new_ids - known)
            counts["entity_fetch_seconds"] = perf_counter() - start
        finally:
            counts.update(client.counts)
        for row in additions:
            row["entities"] = [
                details[hit["id"]] for hit in row["hits"] if hit["id"] in details
            ]
        counts.update(requested=len(queries), added=len(additions), new_entities=len(details))
        write_jsonl(output, [*saved.values(), *additions])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--items", type=Path, action="append", required=True)
    args = parser.parse_args()
    run(load_config(args.config), args.items)


if __name__ == "__main__":
    main()
