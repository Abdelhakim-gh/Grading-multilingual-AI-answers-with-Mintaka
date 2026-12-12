import json
from pathlib import Path

from mgrade.cli.eligibility import run
from mgrade.config import load_config
from mgrade.mintaka import load_eligible
from mgrade.runlog import read_jsonl, sha256

FIXTURE = Path(__file__).parent / "fixtures" / "mintaka.json"
LANGUAGES = ("en", "fr", "ar", "de", "es")
TOPICS = {"books": "books", "geography": "geography", "films": "movies"}


def test_mintaka_eligibility():
    rows, counts = load_eligible(FIXTURE, LANGUAGES, TOPICS)
    assert [row["id"] for row in rows] == ["valid", "no-label"]
    assert rows[0]["questions"]["ar"] == "أي فيلم؟"
    assert rows[0]["answer_qid"] == "Q123"
    assert rows[0]["complete_names"]
    assert rows[1]["answer_labels"]["es"] is None
    assert not rows[1]["complete_names"]
    assert counts == {
        "books": {"eligible": 1, "complete_names": 0},
        "geography": {"eligible": 0, "complete_names": 0},
        "films": {"eligible": 1, "complete_names": 1},
    }


def test_eligibility_outputs_and_log(tmp_path):
    source = tmp_path / "code/config/trial.yaml"
    source.parent.mkdir(parents=True)
    source.write_text(
        json.dumps({
            "seed": 123,
            "languages": LANGUAGES,
            "topics": TOPICS,
            "paths": {
                "mintaka_test": str(FIXTURE),
                "mintaka_dev": str(FIXTURE),
                "frozen": "data/frozen",
                "results": "results/trial",
                "logs": "logs",
            },
        }),
        encoding="utf-8",
    )
    config = load_config(source)
    run(config)
    output = config.paths["frozen"] / "eligible_test.jsonl"
    assert len(list(read_jsonl(output))) == 2
    counts = json.loads((tmp_path / "results/s1_counts.json").read_text(encoding="utf-8"))
    assert counts["test"]["history"]["eligible"] == 0
    log_path, = config.paths["logs"].glob("eligibility-*.json")
    log = json.loads(log_path.read_text(encoding="utf-8"))
    assert log["inputs"][str(FIXTURE)] == sha256(FIXTURE)
    assert log["outputs"][str(output)] == sha256(output)
    assert log["counts"] == counts
