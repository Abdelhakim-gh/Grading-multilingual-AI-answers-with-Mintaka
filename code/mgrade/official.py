"""Text exact-match rule used by the official Mintaka scorer."""

# Adapted from normalize_and_tokenize_text and calculate_em by Sen et al.,
# Mintaka, https://github.com/amazon-science/mintaka/blob/main/evaluate.py.
# Licensed under CC BY 4.0. This port uses the Python standard library.

import unicodedata


def normalize_and_tokenize_text(text):
    tokens = []
    word = []
    for char in unicodedata.normalize("NFD", text):
        category = unicodedata.category(char)[0]
        if category in "LNM":
            word.append(char)
            continue
        if word:
            tokens.append("".join(word).lower())
            word.clear()
        if category not in "ZC":
            tokens.append(char.lower())
    if word:
        tokens.append("".join(word).lower())
    return tokens


def calculate_em(prediction, answer):
    if prediction and answer:
        predicted = normalize_and_tokenize_text(prediction)
        expected = normalize_and_tokenize_text(answer)
        return any(
            expected == predicted[start : start + len(expected)]
            for start in range(len(predicted) - len(expected) + 1)
        )
    return int(prediction == answer)


def gold_text(labels, lang):
    return labels.get(lang) or labels.get("en")
