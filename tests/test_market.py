from datetime import timedelta

from scout.analysis.market import (
    ENTRY, MANAGEMENT, SENIOR, UNSPECIFIED, build_overview, classify_seniority,
    classify_work_mode, location_key, recent_activity, title_distribution,
)
from tests.builders import NOW, posting


def test_title_distribution_uses_most_specific_variant():
    ps = [posting(id="1", title="Senior Business Data Analyst"), posting(id="2", title="Data Analyst"),
          posting(id="3", title="Business Analyst")]
    d = {i.name: i.count for i in title_distribution(ps, ["Data Analyst", "Business Analyst", "Business Data Analyst"])}
    assert d == {"Business Data Analyst": 1, "Data Analyst": 1, "Business Analyst": 1}


def test_seniority_classification():
    assert classify_seniority("Senior Data Analyst") == SENIOR
    assert classify_seniority("Analytics Manager") == MANAGEMENT
    assert classify_seniority("Senior Manager, Data") == MANAGEMENT
    assert classify_seniority("Junior Data Analyst") == ENTRY
    assert classify_seniority("Data Analyst") == UNSPECIFIED


def test_work_mode_keywords():
    assert classify_work_mode(posting(description="This is a hybrid role")) == "Hybrid"
    assert classify_work_mode(posting(description="Work from home available")) == "Remote"
    assert classify_work_mode(posting(description="On-site at our office")) == "On-site"
    assert classify_work_mode(posting(description="SQL")) == "Not stated"


def test_location_aliases_merge_and_unknown_counted():
    assert location_key("Bengaluru, Karnataka") == location_key("Bangalore") == "bangalore"
    ps = [posting(id="1", location="Bengaluru, Karnataka"), posting(id="2", location="Bangalore"),
          posting(id="3", location="Pune, Maharashtra"), posting(id="4", location=None)]
    o = build_overview(ps, ["Data Analyst"], NOW)
    assert [(l.name, l.count) for l in o.locations] == [("Bangalore", 2), ("Pune", 1)]
    assert o.unknown_location_postings == 1


def test_recent_activity_windows():
    ps = [posting(id="1", created=NOW - timedelta(days=1)), posting(id="2", created=NOW - timedelta(days=6)),
          posting(id="3", created=NOW - timedelta(days=10)), posting(id="4", created=NOW - timedelta(days=40)),
          posting(id="5", created=None)]
    r = recent_activity(ps, NOW)
    assert (r.last_7_days, r.last_14_days, r.last_30_days) == (2, 3, 3)
    assert r.dated_postings == 4 and r.undated_postings == 1 and r.share_last_7_days_pct == 50.0
    assert r.median_age_days == 8.0


def test_future_dated_posting_is_clamped_not_negative():
    r = recent_activity([posting(created=NOW + timedelta(days=2))], NOW)
    assert r.last_7_days == 1 and r.median_age_days == 0.0


def test_all_undated_gives_none_not_zero():
    r = recent_activity([posting(created=None)], NOW)
    assert r.share_last_7_days_pct is None and r.median_age_days is None and r.newest_posted is None
