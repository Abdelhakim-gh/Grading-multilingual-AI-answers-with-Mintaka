"""Fill and identify the prompts used for generation and marking."""

from dataclasses import dataclass
from hashlib import sha256
from itertools import permutations
import json
import re
import unicodedata

from mgrade.difficult import qualifier_for
from mgrade.names import normalise

LANGUAGE_NAMES = {"en": "English", "fr": "French", "ar": "Arabic", "de": "German", "es": "Spanish"}
LABELS = ("correct", "wrong", "unsure")
LOCAL_LABELS = {
    "en": {"correct": ["right"], "wrong": ["incorrect"], "unsure": ["uncertain"]},
    "fr": {"correct": ["correct", "exact"], "wrong": ["incorrect", "faux"], "unsure": ["incertain", "incertaine"]},
    "ar": {"correct": ["صحيح"], "wrong": ["خطأ", "خاطئ"], "unsure": ["غير متأكد", "غير متأكدة"]},
    "de": {"correct": ["richtig", "korrekt"], "wrong": ["falsch"], "unsure": ["unsicher", "unklar"]},
    "es": {"correct": ["correcto", "correcta"], "wrong": ["incorrecto", "incorrecta"], "unsure": ["incierto", "no estoy seguro"]},
}
UNCLEAR = dict(zip(LANGUAGE_NAMES, (
    "I am not sure", "Je ne sais pas", "غير متأكد", "Ich bin mir nicht sicher", "No estoy seguro",
)))


def prompt_digest(messages):
    encoded = json.dumps(messages, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()


@dataclass(frozen=True)
class Prompt:
    system: str
    user: str
    reminder: str
    examples: dict
    stage: str
    fields: dict = None   # marker field labels; None means DEFAULT_FIELDS

    def _field(self, name):
        return (self.fields or DEFAULT_FIELDS)[name]

    def _relabel(self, text):
        """Write the worked examples with this template's field labels (identity for v0)."""
        if not self.fields:
            return text
        lines = []
        for line in text.split("\n"):
            for name, default in DEFAULT_FIELDS.items():
                if line.startswith(default + ":"):
                    line = self._field(name) + line[len(default):]
                    break
            lines.append(line)
        return "\n".join(lines)

    def messages(self, item, *, key_version="real"):
        lang = item["lang"]
        sample = self.examples[lang]
        example_text = sample[self.stage]
        values = {"question": item["question"], "lang_name": LANGUAGE_NAMES[lang]}
        system = self.system
        if self.stage == "marker":
            example_text = self._relabel(example_text[key_version])
            values.update(answer=item["answer"], key_block="")
            if key_version == "none":
                system = (
                    "Decide from your own knowledge. Judge whether the given answer "
                    "correctly answers the question. Another name of the correct entity is "
                    "correct. A different entity is wrong. Reply with one word: correct, "
                    "wrong or unsure."
                )
            else:
                label, qid = item["key_label"], item["key_qid"]
                if key_version == "swap":
                    label, qid = item["swap_key_label"], item["swap_key_qid"]
                values["key_block"] = f"{self._field('key')}: {label} (Wikidata {qid})"
        values["examples"] = example_text
        return [
            {"role": "system", "content": system.format_map(values)},
            {"role": "user", "content": self.user.format_map(values)},
        ]

    def parse_label(self, lang, output):
        variants = dict(zip(LABELS, LABELS))
        for label in LABELS:
            for alias in self.examples[lang].get("labels", {}).get(label, ()):
                normal = unicodedata.normalize("NFKC", alias).casefold().strip()
                if normal:
                    if normal in variants and variants[normal] != label:
                        raise ValueError(f"Ambiguous verdict word {alias!r} for {lang}.")
                    variants[normal] = label
        alternatives = "|".join(re.escape(word) for word in sorted(variants, key=len, reverse=True))
        match = re.search(
            rf"(?<!\w)(?:{alternatives})(?!\w)",
            unicodedata.normalize("NFKC", output).casefold(),
        )
        return variants[match.group()] if match else None


def prompt_paths(directory, stage, version):
    examples_version = version.removesuffix("b") if stage == "marker" else version
    return directory / f"{stage}_{version}.txt", directory / f"examples_{examples_version}.json"


DEFAULT_FIELDS = {"key": "Answer key", "answer": "Given answer", "verdict": "Verdict"}
FIELDS_LINE = "# Field labels:"


def _parse_fields(line):
    fields = dict(DEFAULT_FIELDS)
    for part in line[len(FIELDS_LINE):].split("|"):
        name, _, label = part.partition("=")
        if name.strip() not in fields or not label.strip():
            raise ValueError(f"Bad field label {part!r}")
        fields[name.strip()] = label.strip()
    return fields


def load_prompt(template_path, examples_path, stage, languages):
    sections = {"system": [], "user": [], "reminder": []}
    section = None
    fields = None
    for line in template_path.read_text(encoding="utf-8").splitlines():
        if line.startswith(FIELDS_LINE):
            fields = _parse_fields(line)
        elif line.startswith("# System message"):
            section = "system"
        elif line.startswith("# User message"):
            section = "user"
        elif line.startswith("# Retry reminder"):
            section = "reminder"
        elif section is not None and not line.startswith("#"):
            sections[section].append(line)
    content = {name: "\n".join(lines).strip() for name, lines in sections.items()}
    if not content["system"] or not content["user"] or (stage == "marker" and not content["reminder"]):
        raise ValueError(f"Prompt sections are missing from {template_path}.")
    examples = json.loads(examples_path.read_text(encoding="utf-8"))
    if missing := set(languages) - examples.keys():
        raise ValueError(f"Missing worked examples for {sorted(missing)} in {examples_path}.")
    return Prompt(**content, examples=examples, stage=stage, fields=fields)


def clean_answer(output):
    lines = output.strip().splitlines()
    if not lines:
        return ""
    answer = lines[0].strip()
    answer = answer.lstrip("\"'“‘«「").rstrip("\"'”’»」.,!?؟؛،:;")
    return answer.strip()


def language_guess(answer):
    if not answer:
        return "empty"
    arabic = any(
        unicodedata.category(char).startswith("L")
        and unicodedata.name(char, "").startswith("ARABIC ")
        for char in answer
    )
    return "ar" if arabic else "non_arabic"


def _qualified_example(wrong, hits, entities, languages):
    key = entities[wrong["answer_qid"]]
    for qid, by_lang in sorted(hits.items(), key=lambda item: (-len(item[1]), item[0])):
        entity = entities[qid]
        fallback = next(row["base_name"] for row in by_lang.values())
        names = {}
        for lang in languages:
            qualifier = qualifier_for(entity, key, lang)
            if not qualifier:
                break
            base = by_lang.get(lang, {}).get("base_name") or entity["labels"].get(lang) or fallback
            answer = f"{base} ({qualifier})"
            if normalise(answer, lang, "rules_v1") == normalise(wrong["answer_labels"][lang], lang, "rules_v1"):
                break
            names[lang] = answer
        if len(names) == len(languages):
            return qid, names
    return None


def worked_examples(questions, proposals, entities, languages, *, repair=False):
    """Assign three roles to the questions already selected by the study."""
    by_role = {
        (row["question_id"], row["lang"], row["kind"]): row for row in proposals
    }
    selected = None
    for right, wrong, unsure in permutations(sorted(questions, key=lambda row: row["id"])):
        alt = {
            lang: by_role[right["id"], lang, "alt"]["proposed_text"] for lang in languages
        }
        wrong_hits = {}
        for lang in languages:
            row = by_role[wrong["id"], lang, "look"]
            if row["proposed_qid"]:
                wrong_hits.setdefault(row["proposed_qid"], {})[lang] = row
        if all(alt.values()) and wrong_hits:
            if repair:
                chosen = _qualified_example(wrong, wrong_hits, entities, languages)
                if chosen is None:
                    continue
                wrong_qid, names = chosen
            else:
                wrong_qid = min(wrong_hits, key=lambda qid: (-len(wrong_hits[qid]), qid))
                names = {lang: row["proposed_text"] for lang, row in wrong_hits[wrong_qid].items()}
            selected = right, wrong, unsure, alt, wrong_qid, names
            break
    if selected is None:
        raise ValueError(
            "The three fixed prompt-example questions need a confirmed alias and look-alike."
        )
    right, wrong, unsure, alt, wrong_qid, wrong_names = selected
    entity = entities[wrong_qid]
    fallback = next(iter(wrong_names.values()))
    output = {"_source": {
        "correct_question_id": right["id"], "wrong_question_id": wrong["id"],
        "unsure_question_id": unsure["id"], "wrong_answer_qid": wrong_qid,
    }}
    if repair:
        output["_source"]["wrong_answer_description"] = entity["description"]
    for lang in languages:
        wrong_text = wrong_names.get(lang) or entity["labels"].get(lang) or fallback
        real, no_key, writer = [], [], []
        for row, answer, label in (
            (right, alt[lang], "correct"),
            (wrong, wrong_text, "wrong"),
            (unsure, UNCLEAR[lang], "unsure"),
        ):
            question = row["questions"][lang]
            gold = row["answer_labels"][lang]
            given = f"Given answer: {answer}\nVerdict: {label}"
            real.append(f"Question: {question}\nAnswer key: {gold} (Wikidata {row['answer_qid']})\n{given}")
            no_key.append(f"Question: {question}\n{given}")
            writer.append(f"Question: {question}\nAnswer: {gold}")
        output[lang] = {
            "writer": "\n\n".join(writer),
            "marker": {"real": "\n\n".join(real), "swap": "\n\n".join(real),
                       "none": "\n\n".join(no_key)},
            "labels": LOCAL_LABELS[lang],
        }
    return output
