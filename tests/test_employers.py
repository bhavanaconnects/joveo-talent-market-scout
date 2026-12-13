from scout.analysis.employers import analyze_employers, normalise_employer
from tests.builders import posting


def test_legal_suffix_and_punctuation_variants_merge():
    keys = {normalise_employer(n) for n in ["Acme Pvt. Ltd.", "ACME Private Limited", "acme", "The Acme Inc"]}
    assert keys == {"acme"}


def test_distinct_companies_not_merged():
    assert normalise_employer("Acme India") != normalise_employer("Acme")
    assert normalise_employer("Acme Technologies") != normalise_employer("Acme")


def test_unknown_names():
    for n in [None, "", "  ", "Confidential", "Company Confidential"]:
        assert normalise_employer(n) == ""


def test_counts_ranking_display_name_and_shares():
    ps = [posting(id=str(i), company=c) for i, c in enumerate(
        ["Acme Pvt Ltd", "Acme Pvt Ltd", "ACME Private Limited", "Beta Corp", "Beta Corp", "Gamma", None, "Confidential"])]
    r = analyze_employers(ps)
    assert r.top[0].name == "Acme Pvt Ltd" and r.top[0].count == 3 and r.top[0].pct == 37.5
    assert [t.name for t in r.top] == ["Acme Pvt Ltd", "Beta Corp", "Gamma"]
    assert r.unique_employers == 3 and r.unnamed_postings == 2 and r.named_postings == 6
    assert r.top5_share_pct == 75.0  # 6 of 8 postings


def test_empty_input():
    r = analyze_employers([])
    assert r.top == [] and r.top5_share_pct is None and r.unique_employers == 0
