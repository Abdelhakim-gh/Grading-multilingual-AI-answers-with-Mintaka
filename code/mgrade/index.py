"""Index the names and aliases recorded in the Wikidata export."""

from collections import defaultdict

from mgrade.names import normalise
from mgrade.runlog import read_jsonl
from mgrade.wikidata import entity_names


class NameIndex:
    def __init__(self, languages, *, cross_language_labels=False, rules=("exact", "rules_v1")):
        self.languages = tuple(languages)
        self.cross_language_labels = cross_language_labels
        self.rules = tuple(rules)
        self.names = defaultdict(set)
        self.redirects = {}

    def add(self, lang, name, qid):
        if lang not in self.languages or not name or not name.strip():
            return
        for rules in self.rules:
            if value := normalise(name, lang, rules):
                self.names[lang, rules, value].add(qid)

    def add_entity(self, entity):
        qid = entity["qid"]
        canonical = entity.get("canonical_qid", qid)
        self.redirects[qid] = canonical
        for lang in self.languages:
            for name in entity_names(entity, lang):
                self.add(lang, name, canonical)
            if self.cross_language_labels:
                for label in entity["labels"].values():
                    self.add(lang, label, canonical)

    def canonical_qid(self, qid):
        return self.redirects.get(qid, qid)

    def candidates(self, lang, name, rules):
        if rules not in self.rules:
            raise ValueError(f"Name index has no entries for rules {rules}")
        if not name or not name.strip():
            return set()
        matched = self.names.get((lang, rules, normalise(name, lang, rules)), ())
        return {self.canonical_qid(qid) for qid in matched}


def load_index(entities_path, languages, *, answer_lookup_path=None, cross_language_labels=False):
    index = NameIndex(languages, cross_language_labels=cross_language_labels)
    for entity in read_jsonl(entities_path):
        index.add_entity(entity)
    if answer_lookup_path is not None and answer_lookup_path.is_file():
        for row in read_jsonl(answer_lookup_path):
            for entity in row.get("entities", ()):
                index.add_entity(entity)
            for hit in row["hits"]:
                match = hit.get("match") or {}
                if match.get("type") in {"label", "alias"}:
                    index.add(match.get("language"), match.get("text"), hit["id"])
    return index
