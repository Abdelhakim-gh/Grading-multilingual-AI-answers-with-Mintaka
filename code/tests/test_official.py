"""Check the Mintaka port against the original expressions on fixed examples."""

import re
import unicodedata

import pytest

from mgrade.official import calculate_em, normalize_and_tokenize_text

# Copied from Mintaka's evaluate.py, Sen et al., CC BY 4.0.
# The reference uses the original patterns with the fixture-only adapter below.
def reference_tokenize(text):
    ALPHA_NUM = r"[\p{L}\p{N}\p{M}]+"
    NON_WS = r"[^\p{Z}\p{C}]"
    _regexp = regex.compile(
        "(%s)|(%s)" % (ALPHA_NUM, NON_WS),
        flags=regex.IGNORECASE + regex.UNICODE + regex.MULTILINE,
    )
    text = unicodedata.normalize("NFD", text)
    tokens = []
    matches = [m for m in _regexp.finditer(text)]
    for i in range(len(matches)):
        token = matches[i].group()
        tokens.append(token.lower())
    return tokens


def reference_em(pred, answer, mode):
    if mode == 'text' and pred and answer:
        pred = reference_tokenize(pred)
        answer = reference_tokenize(answer)
        for i in range(0, len(pred) - len(answer) + 1):
            if answer == pred[i: i + len(answer)]:
                return True
        return False
    else:
        return int(pred == answer)


CASES = [
    ("Moldova", "Moldova", True),
    ("The answer is MOLDOVA.", "Moldova", True),
    ("Moldau", "Moldova", False),
    ("Côte d’Ivoire", "Côte d'Ivoire", False),
    ("Bogota", "Bogotá", False),
    ("bogota\u0301", "Bogotá", True),
    ("[Bogotá]", "Bogotá", True),
    ("Lyonnais", "Lyon", False),
    ("New   York", "New York", True),
    ("York, New", "New York", False),
    ("New\u00a0York", "New York", True),
    ("New\nYork", "New York", True),
    ("New\u200bYork", "New York", True),
    ("New-York", "New York", False),
    ("🎬 Example: film", "🎬", True),
    ("أحمد", "احمد", False),
    ("أَحْمَد", "أحمد", False),
    ("كتابُ", "كتاب", False),
    ("١٢", "12", False),
    ("ＡＢ", "AB", False),
    ("C++", "C", True),
    ("Chapter12", "12", False),
    ("", "", True),
    ("", "Moldova", False),
    (None, "Moldova", False),
    ("text", " ", True),
    ("ΔΟΚΙΜΉ", "δοκιμή", True),
]


class FixtureRegex:
    # Expand the five category names over the characters used by these fixtures.
    # This keeps the original regular expression and avoids importing regex or pandas.
    IGNORECASE, UNICODE, MULTILINE = 0, re.UNICODE, re.MULTILINE

    def compile(self, pattern, flags):
        alphabet = set(unicodedata.normalize("NFD", "".join(
            text for pred, gold, _ in CASES for text in (pred, gold) if text
        )))
        for kind in "LNMZC":
            chars = sorted(char for char in alphabet if unicodedata.category(char)[0] == kind)
            pattern = pattern.replace(r"\p{" + kind + "}", "".join(map(re.escape, chars)))
        return re.compile(pattern, flags)


regex = FixtureRegex()


@pytest.mark.parametrize("prediction, gold, expected", CASES)
def test_mintaka_port(prediction, gold, expected):
    for value in (prediction, gold):
        if value is not None:
            assert normalize_and_tokenize_text(value) == reference_tokenize(value)
    assert calculate_em(prediction, gold) == reference_em(prediction, gold, "text") == expected
