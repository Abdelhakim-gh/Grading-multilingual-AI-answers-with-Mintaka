"""Synthetic Ollama responses and prompts. No HTTP calls are made."""

import json
from pathlib import Path

import pytest

from mgrade.config import load_config
from mgrade.ollama import OllamaClient, run_model
from mgrade.prompts import clean_answer, language_guess, load_prompt, worked_examples
from mgrade.runlog import read_jsonl

TEMPLATES = Path(__file__).resolve().parents[1] / "prompts"


class Response:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class Session:
    def __init__(self, outputs=()):
        self.outputs = iter(outputs)
        self.posts = []
        self.gets = []

    def get(self, url, **kwargs):
        self.gets.append(url)
        return Response({"models": [{"name": "test:1", "digest": "test-digest"}]})

    def post(self, url, *, json, **kwargs):
        self.posts.append((url, json))
        return Response({
            "done": True, "message": {"content": next(self.outputs)},
            "load_duration": 7, "prompt_eval_count": 12, "prompt_eval_duration": 40,
            "eval_count": 2, "eval_duration": 5, "total_duration": 52,
        })


def study(tmp_path):
    path = tmp_path / "code/config/trial.yaml"
    path.parent.mkdir(parents=True)
    settings = {
        "url": "http://127.0.0.1:11434", "models": {"gemma": "test:1"},
        "options": {"temperature": 0, "seed": 20261119, "think": False},
        "num_predict": {"writer": 32, "marker": 16}, "keep_alive": "30m",
        "prompt_version": "v0",
    }
    path.write_text(json.dumps({
        "ollama": settings, "languages": ["fr"],
        "paths": {"prompts": "prompts", "results": "results", "logs": "logs"},
    }), encoding="utf-8")
    config = load_config(path)
    directory = config.paths["prompts"]
    directory.mkdir()
    for name in ("marker_v0.txt", "writer_v0.txt"):
        (directory / name).write_bytes((TEMPLATES / name).read_bytes())
    examples = directory / "examples_v0.json"
    examples.write_text(json.dumps({
        "fr": {
            "marker": {"real": "Real example", "none": "No-key example", "swap": "Swap example"},
            "writer": "Writer example",
            "labels": {"correct": ["exact"], "wrong": ["incorrect"], "unsure": ["incertain"]},
        },
    }), encoding="utf-8")
    item = {
        "item_id": "x:fr:nat", "lang": "fr", "question": "Quel pays ?",
        "answer": "Moldavie", "key_label": "Moldavie", "key_qid": "Q217",
        "swap_key_label": "France", "swap_key_qid": "Q142",
    }
    return config, item


def test_key_versions_and_labels(tmp_path):
    config, item = study(tmp_path)
    directory = config.paths["prompts"]
    prompt = load_prompt(directory / "marker_v0.txt", directory / "examples_v0.json", "marker", ["fr"])
    assert "Moldavie (Wikidata Q217)" in prompt.messages(item)[1]["content"]
    assert "France (Wikidata Q142)" in prompt.messages(item, key_version="swap")[1]["content"]
    none = prompt.messages(item, key_version="none")
    assert "your own knowledge" in none[0]["content"]
    assert "Wikidata" not in none[1]["content"]
    assert prompt.parse_label("fr", "INCORRECT, maybe correct.") == "wrong"
    assert prompt.parse_label("fr", "Exact.") == "correct"
    assert prompt.parse_label("fr", "exacting") is None
    assert clean_answer(' «Moldavie.»\nExplication') == "Moldavie"
    assert language_guess("المغرب") == "ar"
    assert language_guess("France") == "non_arabic"


def test_retry_timing_and_resume(tmp_path):
    config, item = study(tmp_path)
    session = Session(["Could be", "INCERTAIN"])
    client = OllamaClient(config["ollama"], session=session)
    path = run_model(config, "marker", "gemma", [item], sources=[], client=client)
    row, = read_jsonl(path)
    assert row["retry_count"] == 1
    assert row["verdict"] == "unsure"
    assert row["wall_seconds"] == sum(call["wall_seconds"] for call in row["attempts"])
    assert row["attempts"][0]["load_duration"] == 7
    assert row["attempts"][1]["total_duration"] == 52
    assert row["attempts"][1]["prompt_sha256"] != row["prompt_sha256"]
    assert len(session.gets) == 1
    assert all(not body["think"] and not body["stream"] for _, body in session.posts)
    assert session.posts[0][1]["options"]["num_predict"] == 16

    with path.open("ab") as stream:
        stream.write(b'{"interrupted":')
    resumed = Session()
    run_model(config, "marker", "gemma", [item], sources=[],
              client=OllamaClient(config["ollama"], session=resumed))
    assert list(read_jsonl(path)) == [row]
    assert not resumed.posts

    with pytest.raises(ValueError, match="Saved response settings changed"):
        run_model(config, "marker", "gemma", [{**item, "answer": "Other"}], sources=[],
                  client=OllamaClient(config["ollama"], session=resumed))


def test_writer_and_unparsed_marker(tmp_path):
    config, item = study(tmp_path)
    session = Session(["«Moldavie»\nExplanation", "maybe", "maybe"])
    client = OllamaClient(config["ollama"], session=session)
    answer_path = run_model(config, "writer", "gemma", [item], sources=[], client=client)
    answer, = read_jsonl(answer_path)
    assert answer["answer"] == "Moldavie"
    assert session.posts[0][1]["options"]["num_predict"] == 32
    marks_path = run_model(config, "marker", "gemma", [answer], sources=[], client=client)
    mark, = read_jsonl(marks_path)
    assert mark["verdict"] == "unparsed"
    assert len(mark["attempts"]) == 2


def test_worked_examples_use_the_fixed_questions():
    questions = [
        {"id": identifier, "answer_qid": qid, "questions": {"en": question},
         "answer_labels": {"en": label}}
        for identifier, qid, question, label in (
            ("a", "Q1", "Which work?", "Example"),
            ("b", "Q2", "Which country?", "Country A"),
            ("c", "Q3", "Which film?", "Film A"),
        )
    ]
    proposals = [
        {"question_id": question["id"], "kind": kind, "lang": "en",
         "proposed_qid": qid, "proposed_text": label}
        for question, answers in zip(questions, (
            (("alt", "Q1", "Alternate title"), ("look", "", "")),
            (("alt", "", ""), ("look", "Q20", "Country B")),
            (("alt", "", ""), ("look", "", "")),
        ))
        for kind, qid, label in answers
    ]
    examples = worked_examples(questions[::-1], proposals, {"Q20": {"labels": {}}}, ("en",))
    assert examples["_source"]["wrong_question_id"] == "b"
    assert examples["_source"]["correct_question_id"] == "a"
    assert "Given answer: Country B\nVerdict: wrong" in examples["en"]["marker"]["real"]
    assert "Wikidata" not in examples["en"]["marker"]["none"]


def test_worked_example_distinguishes_an_adaptation_from_its_novel():
    questions = [
        {"id": idx, "answer_qid": qid, "questions": {"en": f"Question {idx}"},
         "answer_labels": {"en": label}}
        for idx, qid, label in (("a", "Q1", "Place"), ("b", "Q2", "Shared Title"), ("c", "Q3", "Person"))
    ]
    proposals = [
        {"question_id": q["id"], "lang": "en", "kind": kind,
         "proposed_text": text, "proposed_qid": qid, "base_name": base}
        for q, examples in zip(questions, (
            (("alt", "Place Name", "Q1", ""), ("look", "", "", "")),
            (("alt", "", "", ""), ("look", "Shared Title", "Q4", "Shared Title")),
            (("alt", "", "", ""), ("look", "", "", "")),
        ))
        for kind, text, qid, base in examples
    ]
    entities = {
        "Q2": {"description": "novel by Example"},
        "Q4": {"description": "Broadway adaptation of a novel", "labels": {"en": "Shared Title"}},
    }
    built = worked_examples(questions, proposals, entities, ("en",), repair=True)
    assert "Given answer: Shared Title (Broadway adaptation)" in built["en"]["marker"]["real"]
    assert "\nGiven answer: Shared Title\nVerdict: wrong" not in built["en"]["marker"]["real"]


def test_server_error_is_retried_and_counted():
    class Flaky:
        def __init__(self):
            self.calls = 0

        def post(self, url, *, json, **kwargs):
            self.calls += 1
            if self.calls == 1:
                response = Response({})
                response.status_code = 500
                return response
            response = Response({"done": True, "message": {"content": "correct"}})
            response.status_code = 200
            return response

    settings = {"url": "http://x", "options": {"temperature": 0}, "num_predict": {"marker": 4}, "keep_alive": "1m"}
    session = Flaky()
    result = OllamaClient(settings, session=session).chat("m", [{"role": "user", "content": "q"}], "marker",
                                                           server_waits=(0,))
    assert session.calls == 2 and result["server_errors"] == 1 and result["raw_output"] == "correct"
