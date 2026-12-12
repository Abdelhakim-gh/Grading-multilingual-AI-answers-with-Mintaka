"""Fetch and save the Wikidata reference data for eligible Mintaka questions."""

import argparse
from datetime import datetime, timezone

from mgrade.config import load_config
from mgrade.runlog import checksums, read_jsonl, run_log, write_json, write_jsonl
from mgrade.wikidata import WikidataClient, entity_names


def run(config, *, split="both", limit=None, client=None):
    paths = config.paths
    splits = ("dev", "test") if split == "both" else (split,)
    inputs = [paths["frozen"] / f"eligible_{name}.jsonl" for name in splits]

    target = paths["wikidata"]
    if limit is not None:
        target /= f"dry-run-{split}-{limit}"
    elif split != "both":
        target /= split
    entities_path = target / "entities.jsonl"
    search_path = target / "search.jsonl"
    manifest_path = target / "MANIFEST.json"
    if client is None:
        client = WikidataClient(config["http"], config.languages, paths["wikidata"] / "raw")

    with run_log(
        "fetch_wikidata", config, inputs=inputs, outputs=[entities_path, search_path, manifest_path]
    ) as counts:
        questions = sorted(
            (row for path in inputs for row in read_jsonl(path)),
            key=lambda row: row["id"],
        )
        if limit is not None:
            questions = questions[:limit]
        answer_ids = {row["answer_qid"] for row in questions}
        counts.update(split=split, limit=limit, questions=len(questions), answer_ids=len(answer_ids))
        try:
            answers = client.get_entities(answer_ids)
            queries = {}
            for qid, entity in answers.items():
                for lang in config.languages:
                    for name in entity_names(entity, lang):
                        queries.setdefault((lang, name), set()).add(qid)

            searches = []
            found_ids = set()
            for (lang, name), source_ids in sorted(queries.items()):
                hits = client.search(name, lang)
                searches.append({"lang": lang, "name": name, "source_qids": sorted(source_ids), "hits": hits})
                found_ids.update(hit["id"] for hit in hits)

            lookalikes = client.get_entities(found_ids - answer_ids)
        finally:
            counts.update(client.counts)

        counts.update(
            searches=len(searches),
            lookalike_ids=len(lookalikes),
            missing_answers=sum(record["missing"] for record in answers.values()),
            missing_lookalikes=sum(record["missing"] for record in lookalikes.values()),
        )
        rows = [
            dict(record, role=role)
            for role, records in (("answer", answers), ("lookalike", lookalikes))
            for record in records.values()
        ]
        write_jsonl(entities_path, sorted(rows, key=lambda row: row["qid"]))
        write_jsonl(search_path, searches)
        write_json(manifest_path, {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "endpoint": config["http"]["wikidata_api"],
            "languages": config.languages,
            "counts": counts,
            "inputs": checksums(inputs),
            "outputs": checksums([entities_path, search_path]),
        })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--split", choices=("dev", "test", "both"), default="both")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    run(load_config(args.config), split=args.split, limit=args.limit)


if __name__ == "__main__":
    main()
