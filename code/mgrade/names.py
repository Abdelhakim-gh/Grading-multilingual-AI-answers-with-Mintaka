"""Versioned spelling rules for Wikidata name comparisons."""

import unicodedata


def compatibility_normalise(text):
    return unicodedata.normalize("NFKC", text)


def collapse_spaces(text):
    return " ".join(text.split())


def strip_surrounding_punctuation(text):
    def is_boundary(char):
        return char.isspace() or unicodedata.category(char).startswith("P")

    start, end = 0, len(text)
    while start < end and is_boundary(text[start]):
        start += 1
    while end > start and is_boundary(text[end - 1]):
        end -= 1
    return text[start:end]


def remove_latin_accents(text):
    chars = []
    latin_base = False
    for char in unicodedata.normalize("NFD", text):
        if not unicodedata.category(char).startswith("M"):
            latin_base = unicodedata.name(char, "").startswith("LATIN ")
        elif latin_base:
            continue
        chars.append(char)
    return unicodedata.normalize("NFC", "".join(chars))


_ARABIC_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": ""})


def normalise_arabic(text):
    text = text.translate(_ARABIC_LETTERS)
    return "".join(
        char for char in text
        if not (
            unicodedata.category(char).startswith("M")
            and unicodedata.name(char, "").startswith("ARABIC ")
        )
    )


def normalise(text, lang, rules):
    if rules == "exact":
        return text
    if rules != "rules_v1":
        raise ValueError(f"Unknown name rules: {rules}")
    text = compatibility_normalise(text).lower()
    text = strip_surrounding_punctuation(collapse_spaces(text))
    text = remove_latin_accents(text)
    if lang == "ar":
        text = normalise_arabic(text)
    return collapse_spaces(text)
