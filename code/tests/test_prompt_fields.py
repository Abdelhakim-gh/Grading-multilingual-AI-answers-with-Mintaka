from pathlib import Path

from mgrade.prompts import load_prompt, prompt_paths

PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
LANGS = ("en", "fr", "ar", "de", "es")
ITEM = {"item_id": "x", "lang": "en", "question": "Q?", "answer": "A", "key_label": "K", "key_qid": "Q1",
        "swap_key_label": "S", "swap_key_qid": "Q2"}


def _user(version, key_version="real"):
    prompt = load_prompt(*prompt_paths(PROMPTS, "marker", version), "marker", LANGS)
    return prompt.messages(ITEM, key_version=key_version)[1]["content"]


def test_v0b_examples_and_key_line_use_v0b_labels():
    text = _user("v0b")
    assert "Reference: K (Wikidata Q1)" in text and "Student's answer: A" in text
    assert "Given answer:" not in text and "Answer key:" not in text and "\nVerdict:" not in text
    assert "Reference: S (Wikidata Q2)" in _user("v0b", "swap")


def test_v0_labels_unchanged():
    text = _user("v0")
    assert "Answer key: K (Wikidata Q1)" in text and "Given answer: A" in text and text.endswith("Verdict:")
