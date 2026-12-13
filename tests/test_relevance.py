from scout.analysis.relevance import filter_relevant, is_relevant


def test_matches_with_extra_words_and_plurals():
    assert is_relevant("Senior Data Analyst - Reporting", ["data analyst"])
    assert is_relevant("Data Analysts", ["data analyst"])
    assert is_relevant("Analyst, Data", ["Data Analyst"])


def test_rejects_other_roles():
    assert not is_relevant("Data Engineer", ["data analyst"])
    assert not is_relevant("Sales Executive", ["data analyst", "business analyst"])


def test_any_variant_can_match():
    assert is_relevant("Business Analyst", ["data analyst", "business analyst"])


def test_empty_variants_match_nothing():
    assert not is_relevant("Data Analyst", [])
    assert not is_relevant("Data Analyst", ["   "])


def test_filter_splits(make_posting):
    ps = [make_posting(id="1", title="Data Analyst"), make_posting(id="2", title="Chef")]
    rel, irr = filter_relevant(ps, ["data analyst"])
    assert [p.id for p in rel] == ["1"] and [p.id for p in irr] == ["2"]
