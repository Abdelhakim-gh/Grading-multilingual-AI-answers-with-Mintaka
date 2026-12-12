"""Flag names and draw disjoint Mintaka samples before answer generation."""

from collections import Counter
from statistics import median

import numpy as np

from mgrade.index import NameIndex
from mgrade.names import normalise, remove_latin_accents
from mgrade.wikidata import entity_names

FLAGS = ("shared_name", "low_fame", "name_varies", "ar_multi")
DEV_SPLITS = {"prompt_examples": 3, "trial": 30, "difficult": 30}


def shared_name_languages(entity, index, languages):
    qid = entity.get("canonical_qid", entity["qid"])
    return {
        lang for lang in languages
        if any(
            index.candidates(lang, name, "rules_v1") - {qid}
            for name in entity_names(entity, lang)
        )
    }


def question_flags(question, entity, shared, fame_median, languages):
    names = Counter(
        remove_latin_accents(label).lower()
        for lang in languages
        if (label := question["answer_labels"].get(lang)) and label.strip()
    )
    arabic = {
        normalise(name, "ar", "rules_v1")
        for name in entity_names(entity, "ar")
    } - {""}
    count = entity.get("sitelink_count")
    return {
        "shared_name": bool(shared),
        "low_fame": count is not None and count < fame_median,
        "name_varies": question["complete_names"] and max(names.values(), default=0) < 4,
        "ar_multi": len(arabic) >= 2,
    }


def flag_pool(questions, entities, languages):
    known = [
        entities[row["answer_qid"]]["sitelink_count"]
        for row in questions
        if entities[row["answer_qid"]]["sitelink_count"] is not None
    ]
    if not known:
        raise ValueError("The eligible test pool has no recorded Wikipedia sitelink counts.")
    fame_median = median(known)
    index = NameIndex(languages, rules=("rules_v1",))
    for entity in entities.values():
        index.add_entity(entity)
    flags = {}
    checked = Counter()
    shared_counts = Counter()
    for row in questions:
        entity = entities[row["answer_qid"]]
        shared = shared_name_languages(entity, index, languages)
        flags[row["id"]] = question_flags(row, entity, shared, fame_median, languages)
        checked.update(
            lang for lang in languages
            if any(normalise(name, lang, "rules_v1") for name in entity_names(entity, lang))
        )
        shared_counts.update(shared)
    table = [
        {
            "lang": lang,
            "answers_checked": checked[lang],
            "answers_shared": shared_counts[lang],
            "share": shared_counts[lang] / checked[lang] if checked[lang] else None,
        }
        for lang in languages
    ]
    return flags, fame_median, table


def _draw(rows, size, rng, label):
    ordered = sorted(rows, key=lambda row: row["id"])
    if len(ordered) < size:
        raise ValueError(f"{label} needs {size} questions but only {len(ordered)} are available.")
    return [ordered[index] for index in rng.choice(len(ordered), size, replace=False)]


def draw_test_sample(questions, flags, settings, rng):
    topics = tuple(settings["part_b"])
    complete = [row for row in questions if row["complete_names"]]
    part_b = []
    for topic in topics:
        candidates = [row for row in complete if row["topic"] == topic]
        part_b.extend(_draw(candidates, settings["part_b"][topic], rng, f"Part B {topic}"))
    used = {row["id"] for row in part_b}
    hard = [
        row for row in complete
        if row["id"] not in used and any(flags[row["id"]][name] for name in settings["flags"])
    ]
    target_a = sum(settings["part_a"].values())
    if len(hard) < target_a:
        availability = dict(Counter(row["topic"] for row in hard))
        raise ValueError(f"Part A needs {target_a} hard questions. Available by topic: {availability}.")

    part_a = []
    pools = {}
    fill = {}
    for topic in topics:
        candidates = [row for row in hard if row["topic"] == topic]
        quota = settings["part_a"][topic]
        selected = _draw(candidates, min(quota, len(candidates)), rng, f"Part A {topic}")
        chosen = {row["id"] for row in selected}
        part_a.extend(selected)
        pools[topic] = [row for row in candidates if row["id"] not in chosen]
        fill[topic] = {"quota": quota, "available": len(candidates), "initial": len(selected), "added": 0}

    while len(part_a) < target_a:
        candidates = [topic for topic in topics if pools[topic]]
        topic = min(candidates, key=lambda name: fill[name]["added"])
        added, = _draw(pools[topic], 1, rng, f"Part A fill {topic}")
        part_a.append(added)
        pools[topic].remove(added)
        fill[topic]["added"] += 1

    assignments = []
    writers = settings["writers"]
    for part, rows in (("A", part_a), ("B", part_b)):
        for topic in topics:
            group = [row for row in rows if row["topic"] == topic]
            shuffled = _draw(group, len(group), rng, f"Part {part} writer assignment {topic}")
            for index, row in enumerate(shuffled):
                assignments.append({
                    "id": row["id"],
                    "topic": topic,
                    "part": part,
                    "writer": writers[index % len(writers)],
                    "in_shared": False,
                    "flags": "|".join(name for name in FLAGS if flags[row["id"]][name]),
                })

    for part, key in (("A", "part_a"), ("B", "part_b")):
        group = [row for row in assignments if row["part"] == part]
        for row in _draw(group, settings["shared_subsample"][key], rng, f"Shared part {part}"):
            row["in_shared"] = True
    return sorted(assignments, key=lambda row: (row["part"], row["id"])), fill


def draw_dev_splits(questions, topics, settings, rng):
    available = [row for row in questions if row["complete_names"]]
    selected = []
    for split in DEV_SPLITS:
        quota, remainder = divmod(settings[split], len(topics))
        drawn = []
        for index, topic in enumerate(topics):
            candidates = [row for row in available if row["topic"] == topic]
            drawn.extend(_draw(candidates, quota + (index < remainder), rng, f"Dev {split} {topic}"))
        used = {row["id"] for row in drawn}
        available = [row for row in available if row["id"] not in used]
        selected.extend(
            {"id": row["id"], "topic": row["topic"], "split": split}
            for row in sorted(drawn, key=lambda row: row["id"])
        )
    return selected
