import json
import time
from datetime import timedelta

from scout.analysis.confidence import build_confidence, sample_confidence
from scout.analysis.pipeline import analyze_postings
from scout.analysis.schemas import MarketStats
from scout.models import HiringRequest, SearchPlan
from tests.builders import NOW, posting

PLAN = SearchPlan(title_variants=["Data Analyst", "Business Analyst"], location="Bangalore", country="in",
                  currency="INR", max_days_old=30)


def make(n, salary_every=2):
    out = []
    for i in range(n):
        has = salary_every and i % salary_every == 0
        out.append(posting(
            id=str(i), title=("Senior " if i % 5 == 0 else "") + "Data Analyst", company=f"Company {i % 9} Pvt Ltd",
            location="Bengaluru, Karnataka" if i % 2 else "Pune", description="SQL, Python and Excel; strong communication",
            salary_min=600000 + i * 1000 if has else None, salary_max=800000 + i * 1000 if has else None,
            created=NOW - timedelta(days=i % 28)))
    return out


def run(ps, **kw):
    kw.setdefault("now", NOW)
    return analyze_postings(ps, plan=PLAN, request=HiringRequest(role="Data Analyst", location="Bangalore"), **kw)


def test_realistic_run_is_consistent():
    s = run(make(60))
    assert s.overview.total_relevant == 60 and s.salary.total_postings == 60 and s.salary.disclosed_count == 30
    assert s.salary.disclosure_pct == 50.0 and s.currency == "INR"
    assert s.skills.technical[0].pct == 100.0 and s.skills.professional[0].name == "Communication"
    assert s.employers.unique_employers == 9 and s.outlook.label in {"Favourable", "Competitive", "Hard to fill"}
    assert s.confidence.overall.level == "Medium"


def test_json_round_trip_and_checkpoint_safe():
    s = run(make(40))
    blob = s.model_dump_json()
    assert MarketStats.model_validate_json(blob) == s
    json.loads(json.dumps(s.model_dump(mode="json")))  # plain JSON types only


def test_deterministic_for_same_input_and_clock():
    assert run(make(50)).model_dump() == run(make(50)).model_dump()


def test_empty_dataset():
    s = run([])
    assert s.overview.total_relevant == 0 and s.salary.median is None and s.salary.disclosure_pct is None
    assert s.skills.technical == [] and s.employers.top == []
    assert s.outlook.insufficient_evidence and s.confidence.overall.level == "Low"
    assert any("No relevant postings" in l for l in s.limitations)


def test_small_dataset_flagged():
    s = run(make(6))
    assert s.confidence.overall.level == "Low" and any("Small sample" in l for l in s.limitations)


def test_no_salaries_anywhere():
    s = run(make(40, salary_every=0))
    assert s.salary.median is None and s.salary.disclosure_pct == 0.0
    assert s.confidence.salary.level == "Low"
    assert any("Only 0.0% of postings disclose salary" in l for l in s.limitations)


def test_more_than_200_postings_fully_analysed_and_fast():
    t = time.time()
    s = run(make(600))
    assert s.overview.total_relevant == 600 and s.salary.disclosed_count == 300
    assert s.confidence.overall.level == "High" and time.time() - t < 3


def test_no_currency_skips_salary_instead_of_guessing():
    plan = PLAN.model_copy(update={"currency": ""})
    s = analyze_postings(make(10), plan=plan, now=NOW)
    assert s.salary is None


def test_request_preferences_become_limitations():
    req = HiringRequest(role="Data Analyst", location="Bangalore", experience_level="senior", work_mode="remote", currency="USD")
    s = analyze_postings(make(40), plan=PLAN, request=req, now=NOW)
    text = " ".join(s.limitations)
    assert "experience level" in text and "work mode" in text and "USD" in text


def test_assumptions_document_conversion_rules():
    text = " ".join(run(make(10)).assumptions)
    assert "no currency conversion" in text and "2080" in text and "PERCENTILE.INC" in text


def test_search_insufficient_noted():
    s = run(make(12), search_sufficient=False, retry_count=2)
    assert any("target was not reached" in l for l in s.limitations)
    assert any("broadening" in r for r in s.confidence.overall.reasons)


def test_confidence_levels_have_reasons():
    c = build_confidence(n=120, min_target=25, search_sufficient=True, retries_used=0, disclosed=40, disclosure_pct=33.0,
                         skills_analyzed=120, median_chars=300, named_employers=120, signals_available=5)
    assert c.overall.level == "High" and c.salary.level == "High"
    assert c.skills.level == "Medium" and "short" in " ".join(c.skills.reasons)  # snippet descriptions cap skills at Medium
    assert sample_confidence(0, 25, True, 0).level == "Low"
