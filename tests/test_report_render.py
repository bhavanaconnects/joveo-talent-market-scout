"""Phase 5: brief assembly, JSON validity, Markdown rendering and export."""
import json
from types import SimpleNamespace

from scout.config import Settings
from scout.models import HiringRequest
from scout.nodes import Deps
from scout.report.builder import compose_brief, no_data_brief
from scout.report.export import questions_markdown, save_run
from scout.report.render import render_markdown
from scout.report.schemas import MarketBrief
from tests.builders import NOW
from tests.fakes import FakeLLM
from tests.test_report_facts import PLAN, market, REQ


def deps():
    return Deps(llm=FakeLLM({"BriefNarrative": [RuntimeError("offline")]}),
                settings=Settings(_env_file=None, llm_retry_delay_seconds=0), sleep=lambda s: None, now=lambda: NOW)


def state_for(salaried=12, **kw):
    stats, ps = market(salaried=salaried, **kw)
    return {"request": REQ.model_dump(mode="json"), "search_plan": PLAN.model_dump(mode="json"),
            "postings": [p.model_dump(mode="json") for p in ps], "stats": stats.model_dump(mode="json"),
            "clarifications": [{"question": "Which discipline?", "answer": "data"}], "clarification_rounds": 1,
            "search_attempts": [{"attempt": 0, "titles": ["Data Analyst"], "location": "Bangalore",
                                 "max_days_old": 30, "pool_size": 44, "relevant": 40, "irrelevant": 4}],
            "fetch_info": {"raw_fetched_total": 44, "duplicates_removed_total": 4},
            "run_notes": ["User approved the search plan."]}


def test_brief_is_valid_json_and_round_trips():
    brief = compose_brief(state_for(), deps())
    again = MarketBrief.model_validate(json.loads(brief.model_dump_json()))
    assert again.hiring_outlook.label in ("Favourable", "Competitive", "Hard to fill")
    assert again.summary and again.insights and again.recommendations.suggested_title


def test_brief_numbers_match_the_statistics():
    state = state_for()
    brief = compose_brief(state, deps())
    s = state["stats"]
    assert brief.hiring_outlook.label == s["outlook"]["label"]
    assert (brief.hiring_outlook.score, brief.hiring_outlook.max_score) == (s["outlook"]["score"], s["outlook"]["max_score"])
    assert brief.run_notes.postings_analysed == s["overview"]["total_relevant"] == len(brief.sources)
    band = brief.recommendations.salary_band
    assert (band.low, band.high, band.median) == (s["salary"]["p25"], s["salary"]["p75"], s["salary"]["median"])
    assert brief.overall_confidence == s["confidence"]["overall"]["level"]
    assert brief.run_notes.postings_fetched == 44 and brief.run_notes.duplicates_removed == 4


def test_run_notes_carry_questions_answers_and_prior_notes():
    brief = compose_brief(state_for(), deps())
    qa = brief.run_notes.questions_and_answers[0]
    assert (qa.question, qa.answer) == ("Which discipline?", "data")
    assert "User approved the search plan." in brief.run_notes.notes
    assert any("language model was unavailable" in n for n in brief.run_notes.notes)  # LLM offline -> templates
    assert brief.narrative_source == "fallback" and brief.run_notes.assumptions


def test_every_insight_has_confidence_and_posting_count():
    brief = compose_brief(state_for(), deps())
    for i in brief.insights:
        assert i.confidence in ("High", "Medium", "Low") and i.postings_behind >= 0


def test_markdown_has_all_required_sections_and_one_outlook():
    md = render_markdown(compose_brief(state_for(), deps()))
    for heading in ("## Summary", "## Hiring outlook:", "## Key insights", "## Recommendations", "## Run notes",
                    "## Limitations", "## Sources"):
        assert heading in md
    assert sum(md.count(f"## Hiring outlook: {x}") for x in ("Favourable", "Competitive", "Hard to fill")) == 1
    assert "Which discipline?" in md and "[Low]" in md or "[Medium]" in md or "[High]" in md
    for junk in ("None", "nan", "NaN", "{", "}"):
        assert junk not in md.replace("{", "").replace("}", "") or junk in ("{", "}"), junk


def test_markdown_without_salary_data_says_so_plainly():
    md = render_markdown(compose_brief(state_for(salaried=0), deps()))
    assert "Salary band:** not available" in md


def test_no_data_brief_is_still_a_valid_report():
    state = {"request": HiringRequest(role="Data Analyst", location="Bangalore").model_dump(mode="json"),
             "run_notes": ["Market analysis failed (RuntimeError); no statistics were produced."], "postings": []}
    brief = compose_brief(state, deps())
    assert brief.data_available is False and brief.hiring_outlook.insufficient_evidence
    assert brief.hiring_outlook.label == "Competitive" and brief.hiring_outlook.confidence == "Low"
    md = render_markdown(brief)
    assert "No market statistics could be produced" in md and "Market analysis failed" in md


def test_save_run_writes_json_markdown_and_questions(tmp_path):
    state = state_for()
    brief = compose_brief(state, deps())
    state.update(brief=brief.model_dump(mode="json"), brief_markdown=render_markdown(brief))
    paths = save_run(state, str(tmp_path / "sample"))
    assert sorted(p.name for p in paths) == ["brief.json", "brief.md", "questions.md"]
    assert json.loads((tmp_path / "sample" / "brief.json").read_text(encoding="utf-8"))["role"] == "Data Analyst"
    assert "Which discipline?" in (tmp_path / "sample" / "questions.md").read_text(encoding="utf-8")


def test_questions_file_for_a_clear_request():
    text = questions_markdown({"request": {"role": "Data Analyst", "location": "Bangalore"}, "clarifications": []})
    assert "asked no questions" in text


def test_save_run_refuses_when_there_is_no_brief(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        save_run({"clarifications": []}, str(tmp_path / "x"))
