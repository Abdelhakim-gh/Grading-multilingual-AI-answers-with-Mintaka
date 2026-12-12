"""Read questions with one Wikidata answer from official Mintaka files."""

import json
import re


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def load_eligible(path, languages, topics):
    with path.open(encoding="utf-8") as stream:
        raw_questions = json.load(stream)

    category_to_topic = {category: topic for topic, category in topics.items()}
    counts = {topic: {"eligible": 0, "complete_names": 0} for topic in topics}
    questions = []
    for raw in raw_questions:
        topic = category_to_topic.get(raw["category"])
        answer = raw["answer"]
        entities = answer["answer"]
        if topic is None or answer["answerType"] != "entity":
            continue
        if not isinstance(entities, list) or len(entities) != 1:
            continue
        entity = entities[0]
        qid = entity.get("name")
        if not isinstance(qid, str) or not re.fullmatch(r"Q[1-9][0-9]*", qid):
            continue

        texts = {**(raw.get("translations") or {}), "en": raw["question"]}
        if not all(has_text(texts.get(lang)) for lang in languages):
            continue
        labels = entity.get("label") or {}
        complete = all(has_text(labels.get(lang)) for lang in languages)
        counts[topic]["eligible"] += 1
        counts[topic]["complete_names"] += int(complete)
        questions.append(
            {
                "id": raw["id"],
                "category": raw["category"],
                "topic": topic,
                "complexityType": raw["complexityType"],
                "questions": {lang: texts[lang] for lang in languages},
                "answer_qid": qid,
                "answer_labels": {lang: labels.get(lang) for lang in languages},
                "complete_names": complete,
            }
        )
    return questions, counts
