"""Phase 5: the LLM writes prose, Python validates it. Invented numbers must never get through."""
from datetime import datetime, timezone

from scout.analysis.pipeline import analyze_postings
from scout.config import Settings
from scout.models import HiringRequest, SearchPlan
from scout.nodes import Deps
from scout.report.builder import title_options
from scout.report.facts import build_insights
from scout.report.narrative import (
    build_context, fallback_summary, numeric_tokens, sentences, unverified_numbers, validate_narrative,
    write_narrative,
)
from scout.report.schemas import BriefNarrative, InsightNarrative
from tests.builders import NOW, posting
from tests.fakes import FakeLLM
from tests.test_report_facts import market


def ctx_for(**kw):
    stats, ps = market(**kw)
    return build_context(stats, build_insights(stats, ps), title_options(stats)), stats


def good(ctx, **over):
    base = dict(
        summary="There are 40 relevant postings for Data Analyst in Bangalore. Pay is disclosed in 30% of them.",
        insights=[InsightNarrative(id="demand", implication="The market is active enough to be worth a campaign.")],
        suggested_title="Data Analyst", lead_skills=["SQL", "Excel", "Power BI"],
        recommendation_rationale="Data Analyst is the most common title and these skills appear most often.",
        outlook_reason="Few signals point to scarce talent, so hiring should be manageable.")
    base.update(over)
    return BriefNarrative(**base)


def test_valid_narrative_is_accepted_verbatim():
    ctx, _ = ctx_for()
    n = validate_narrative(good(ctx), ctx)
    assert n.source == "llm" and n.notes == []
    assert n.summary.startswith("There are 40 relevant postings")
    assert n.implications["demand"].startswith("The market is active")
    assert n.lead_skills == ["SQL", "Excel", "Power BI"]


def test_invented_number_in_summary_is_rejected_and_replaced():
    ctx, stats = ctx_for()
    bad = good(ctx, summary="Demand grew 340% this year. It is a great market for hiring.")
    n = validate_narrative(bad, ctx)
    assert n.summary == fallback_summary(stats) and "340" not in n.summary
    assert any("summary" in note and "not in the analysis" in note for note in n.notes)
    assert not any("340" in note for note in n.notes)  # a rejected number is never repeated in the brief
    assert n.source == "mixed"


def test_summary_must_be_two_or_three_sentences():
    ctx, _ = ctx_for()
    one = validate_narrative(good(ctx, summary="There are 40 relevant postings."), ctx)
    four = validate_narrative(good(ctx, summary="A. B. C. D."), ctx)
    assert any("2-3 sentences" in n for n in one.notes + four.notes)
    assert 2 <= len(sentences(one.summary)) <= 3


def test_wrong_outlook_label_is_rejected():
    ctx, stats = ctx_for()
    assert stats.outlook.label != "Hard to fill"
    n = validate_narrative(good(ctx, outlook_reason="This role will be Hard to fill for most employers."), ctx)
    assert "Hard to fill" not in n.outlook_reason and any("outlook reason" in x for x in n.notes)


def test_title_and_skills_must_come_from_the_options():
    ctx, _ = ctx_for()
    n = validate_narrative(good(ctx, suggested_title="Chief Data Wizard", lead_skills=["Kubernetes", "Rust", "Go"]), ctx)
    assert n.suggested_title == "Data Analyst"  # most frequent observed title
    assert all(s in {x for x, _ in ctx.skill_options} for s in n.lead_skills) and n.lead_skills


def test_implication_with_new_number_is_dropped_but_finding_survives():
    ctx, _ = ctx_for()
    n = validate_narrative(good(ctx, insights=[
        InsightNarrative(id="demand", implication="This is 3x bigger than Mumbai, with 777 openings."),
        InsightNarrative(id="skills", implication="SQL is the baseline requirement here."),
        InsightNarrative(id="nonexistent", implication="Ignored.")]), ctx)
    assert "demand" not in n.implications and "skills" in n.implications and "nonexistent" not in n.implications


def test_outlook_reason_is_cut_to_one_sentence():
    ctx, _ = ctx_for()
    n = validate_narrative(good(ctx, outlook_reason="Signals are mild.\nSupply is unknown. More text here."), ctx)
    assert n.outlook_reason == "Signals are mild." and "\n" not in n.outlook_reason


def test_number_matching_ignores_formatting():
    assert numeric_tokens("INR 1,450,000 (14.50 lakh)") == numeric_tokens("1450000 and 14.5")
    allowed = numeric_tokens("68 postings, 33.8%")
    assert unverified_numbers("68 postings and 33.8%", allowed) == []
    assert unverified_numbers("69 postings", allowed) == ["69"]
    assert unverified_numbers("top 3 skills", allowed) == []  # bare 1-5 are counting words


def deps(llm):
    return Deps(llm=llm, settings=Settings(_env_file=None, llm_retry_delay_seconds=0), sleep=lambda s: None)


def test_llm_failure_gives_template_prose_and_a_note():
    ctx, _ = ctx_for()
    llm = FakeLLM({"BriefNarrative": [RuntimeError("provider exploded")]})
    n = write_narrative(ctx, deps(llm))
    assert n.source == "fallback" and n.summary and n.lead_skills
    assert any("unavailable" in x for x in n.notes)


def test_llm_not_called_when_there_is_nothing_to_describe():
    stats = analyze_postings([], plan=SearchPlan(title_variants=["Data Analyst"], location="Bangalore", country="in",
                                                 currency="INR"), request=HiringRequest(role="Data Analyst", location="Bangalore"),
                             now=NOW)
    ctx = build_context(stats, build_insights(stats, []), title_options(stats))
    llm = FakeLLM({"BriefNarrative": [BriefNarrative(summary="x")]})
    n = write_narrative(ctx, deps(llm))
    assert llm.calls == [] and n.source == "fallback" and "No relevant postings" in n.summary
