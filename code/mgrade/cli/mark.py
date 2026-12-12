"""Mark a saved answer file with one local model and one key version."""

import argparse
from pathlib import Path

from mgrade.config import load_config
from mgrade.ollama import run_model
from mgrade.runlog import read_jsonl


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--items", type=Path, action="append", required=True)
    parser.add_argument("--prompt-version")
    parser.add_argument("--key-version", choices=("real", "none", "swap"), default="real")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--key-test-only", action="store_true",
                        help="mark only key-test items (the 100 items of the key and wording tests)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    config = load_config(args.config)
    items = [row for path in args.items for row in read_jsonl(path)]
    if args.key_version != "real" or args.key_test_only:
        items = [row for row in items if row.get("key_test")]
    if config["ollama"].get("design") == "shared" and args.model != "qwen":
        items = [row for row in items if row.get("source") != "nat" or row["in_shared"]]
    try:
        run_model(
            config, "marker", args.model, items, sources=args.items,
            version=args.prompt_version, key_version=args.key_version, limit=args.limit,
        )
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
