from mgrade.ambiguity import flag_rows

LANGS = ("en", "de")


def entity(qid, labels, aliases=None, p31=()):
    return {"qid": qid, "canonical_qid": qid, "labels": labels, "aliases": aliases or {},
            "p31": list(p31), "sitelink_count": 5}


def test_same_type_and_search_rank():
    entities = {
        "Q1": entity("Q1", {"en": "Georgia", "de": "Georgien"}, p31=["Q6256"]),
        "Q2": entity("Q2", {"en": "Georgia", "de": "Georgia"}, p31=["Q35657"]),
        "Q3": entity("Q3", {"en": "Georgia"}, p31=["Q6256"]),
        "Q10": entity("Q10", {"en": "Soul", "de": "Soul"}, p31=["Q11424"]),
        "Q11": entity("Q11", {"en": "soul", "de": "Soul"}, p31=["Q188451"]),
        "Q20": entity("Q20", {"en": "Bogotá", "de": "Bogotá"}, p31=["Q515"]),
    }
    questions = [
        {"id": "a", "topic": "geography", "answer_qid": "Q1"},
        {"id": "b", "topic": "films", "answer_qid": "Q10"},
        {"id": "c", "topic": "geography", "answer_qid": "Q20"},
    ]
    searches = [
        {"lang": "en", "name": "Georgia", "hits": [{"id": "Q1"}, {"id": "Q2"}]},
        {"lang": "en", "name": "Soul", "hits": [{"id": "Q11"}, {"id": "Q10"}]},
        {"lang": "de", "name": "Soul", "hits": [{"id": "Q10"}]},
        {"lang": "en", "name": "Bogotá", "hits": [{"id": "Q20"}]},
        {"lang": "de", "name": "Bogotá", "hits": [{"id": "Q20"}]},
    ]
    rows = {row["id"]: row for row in flag_rows(questions, entities, searches, LANGS)}
    # Georgia: another country-typed entry shares the English name; the US state does not count.
    assert rows["a"]["same_type_en"] is True
    assert rows["a"]["not_top_en"] is False
    assert rows["a"]["not_top_de"] == ""          # no saved search for the German label
    assert rows["a"]["ambiguous_de"] is False
    # Soul the film: music genre shares the name but not the type; search ranks the genre first.
    assert rows["b"]["same_type_en"] is False
    assert rows["b"]["not_top_en"] is True
    assert rows["b"]["ambiguous_en"] is True and rows["b"]["ambiguous_de"] is False
    assert rows["b"]["ambiguous_any"] is True
    assert rows["c"]["ambiguous_any"] is False
