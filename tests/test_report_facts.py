"""Phase 5: deterministic insights. Every figure must trace back to postings."""
from datetime import timedelta

from scout.analysis.pipeline import analyze_postings
from scout.models import HiringRequest, SearchPlan
from scout.report.facts import MAX_IDS, build_insights, cap_level, money
from tests.builders import NOW, posting

PLAN = SearchPlan(title_variants=["Data Analyst"], location="Bangalore", country="in", currency="INR")
REQ = HiringRequest(role="Data Analyst", location="Bangalore")


def market(n=40, salaried=12, predicted=0, senior=6, desc="SQL and Excel with Power BI"):
    ps = []
    for i in range(n):
        kw = {}
        if i < salaried:
            kw = dict(salary_min=600_000 + i * 50_000, salary_max=900_000 + i * 50_000)
        elif i < salaried + predicted:
            kw = dict(salary_min=500_000, salary_max=600_000, predicted=True)
        ps.append(posting(id=f"p{i}", title=("Senior Data Analyst" if i < senior else "Data Analyst"),
                          company=f"Company {i % 9}", description=desc, created=NOW - timedelta(days=i % 20), **kw))
    stats = analyze_postings(ps, plan=PLAN, request=REQ, now=NOW, fetch_info={"raw_fetched_total": n})
    return stats, ps


def by_id(insights):
    return {i.id: i for i in insights}


def test_expected_topics_and_all_insights_traceable():
    stats, ps = market()
    ins = by_id(build_insights(stats, ps))
    assert set(ins) == {"demand", "recency", "compensation", "salary_transparency", "skills", "employers",
                        "seniority", "outlook"}
    assert all(i.traceable for i in ins.values()), [k for k, v in ins.items() if not v.traceable]
    known = {p.id for p in ps}
    assert all(set(i.posting_ids) <= known for i in ins.values())


def test_compensation_matches_statistics_and_lists_the_disclosing_postings():
    stats, ps = market(salaried=12)
    comp = by_id(build_insights(stats, ps))["compensation"]
    assert comp.postings_behind == stats.salary.disclosed_count == 12
    assert sorted(comp.posting_ids) == sorted(f"p{i}" for i in range(12))
    assert money(stats.salary.median, "INR") in comp.finding
    assert money(stats.salary.p25, "INR") in comp.finding and money(stats.salary.p75, "INR") in comp.finding


def test_confidence_is_taken_from_phase4_and_never_invented():
    stats, ps = market(salaried=12)
    ins = by_id(build_insights(stats, ps))
    assert ins["compensation"].confidence == stats.confidence.salary.level
    assert ins["skills"].confidence == stats.confidence.skills.level
    assert ins["employers"].confidence == stats.confidence.employers.level
    assert ins["outlook"].confidence == stats.confidence.outlook.level
    assert ins["seniority"].confidence in ("Low", "Medium")  # approximation: never High
    assert cap_level("High", "Medium") == "Medium" and cap_level("Low", "Medium") == "Low"


def test_no_salary_data_gives_transparency_only_and_no_fake_median():
    stats, ps = market(salaried=0)
    ins = by_id(build_insights(stats, ps))
    assert "compensation" not in ins
    assert ins["salary_transparency"].finding.startswith("None of the 40 postings")
    assert ins["salary_transparency"].posting_ids == []


def test_predicted_salaries_are_reported_but_not_counted():
    stats, ps = market(salaried=5, predicted=4)
    t = by_id(build_insights(stats, ps))["salary_transparency"]
    assert t.postings_behind == 40 and "4 more carried only an API-estimated figure" in t.finding
    assert len(t.posting_ids) == 5


def test_skill_and_employer_evidence_reproduces_every_reported_count():
    stats, ps = market()
    ins = by_id(build_insights(stats, ps))
    for s in stats.skills.technical[:5]:
        assert len(ins["skills"].evidence_by_item[s.name]) == s.count
    for e in stats.employers.top[:5]:
        assert len(ins["employers"].evidence_by_item[e.name]) == e.count


def test_empty_market_has_only_demand_and_outlook():
    stats = analyze_postings([], plan=PLAN, request=REQ, now=NOW)
    ins = build_insights(stats, [])
    assert [i.id for i in ins] == ["demand", "outlook"]
    assert ins[0].postings_behind == 0 and ins[0].confidence == "Low"
    assert "No relevant postings" in ins[0].finding


def test_small_market_is_flagged_low_confidence():
    stats, ps = market(n=6, salaried=2, senior=1)
    ins = by_id(build_insights(stats, ps))
    assert ins["demand"].confidence == "Low" and ins["compensation"].confidence == "Low"


def test_posting_ids_are_capped_but_counts_are_not():
    stats, ps = market(n=250, salaried=0)
    demand = by_id(build_insights(stats, ps))["demand"]
    assert demand.postings_behind == 250 and len(demand.posting_ids) == MAX_IDS and demand.ids_truncated


def test_money_format():
    assert money(1_450_000, "INR") == "INR 1,450,000 (14.5 lakh)"
    assert money(95_000, "USD") == "USD 95,000"
