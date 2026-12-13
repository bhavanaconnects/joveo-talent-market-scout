"""A clarifying question answered with nothing must not loop, burn LLM calls, or crash the run."""
from langgraph.types import Command

from scout.models import ClarityAssessment, HiringRequest, SearchPlanDraft
from scout.nodes import _is_blank
from scout.report.export import questions_markdown
from tests.fakes import search_call
from tests.test_graph_flow import cfg, default_llm, make_app, pending, start

UNCLEAR = ClarityAssessment(is_clear=False, questions=["Which discipline?", "Whole state or a city?"])
US_PLAN = SearchPlanDraft(title_variants=["Engineer"], location="Texas", country="us")


def engineer_llm(**over):
    structured = {"ClarityAssessment": [UNCLEAR], "SearchPlanDraft": [US_PLAN],
                  "HiringRequest": [HiringRequest(role="Engineer", location="Texas")]}
    structured.update(over)
    return default_llm(structured=structured, tool_calls=[search_call("engineer", "Texas", "us")])


def test_is_blank_only_matches_content_free_answers():
    assert _is_blank("") and _is_blank("   ") and _is_blank("?") and _is_blank(" - . ")
    assert not _is_blank("any") and not _is_blank("Austin") and not _is_blank("C++")


def test_blank_answers_do_not_repeat_the_questions(monkeypatch):
    llm = engineer_llm()
    app = make_app(llm, monkeypatch)
    start(app, cfg("blank"), role="Engineer", location="Texas")
    assert pending(app, cfg("blank"))[0]["type"] == "clarification"

    app.invoke(Command(resume=["", "  "]), cfg("blank"))

    final = app.get_state(cfg("blank")).values
    assert not pending(app, cfg("blank"))  # no second pause with the same questions
    assert final["clarification_rounds"] == 1
    assert final["status"] == "fetched"
    assert final["request"]["role"] == "Engineer"  # unchanged, never invented
    assert final["answers_unusable"] is False  # consumed
    assert any("No usable answer" in n for n in final["run_notes"])
    assert llm.calls.count("ClarityAssessment") == 1  # not asked again
    assert "HiringRequest" not in llm.calls  # nothing to merge, so no LLM call


def test_blank_answers_are_still_recorded_for_the_run_notes(monkeypatch):
    app = make_app(engineer_llm(), monkeypatch)
    start(app, cfg("rec"), role="Engineer", location="Texas")
    app.invoke(Command(resume=["", ""]), cfg("rec"))
    final = app.get_state(cfg("rec")).values
    assert [c["answer"] for c in final["clarifications"]] == ["", ""]
    brief = final["brief"]  # the brief's run notes must show the questions that went unanswered
    assert len(brief["run_notes"]["questions_and_answers"]) == 2
    assert any("No usable answer" in n for n in brief["run_notes"]["notes"])


def test_one_real_answer_is_still_merged(monkeypatch):
    llm = engineer_llm(HiringRequest=[HiringRequest(role="software engineer", location="Texas")],
                       ClarityAssessment=[UNCLEAR, ClarityAssessment(is_clear=True)])
    app = make_app(llm, monkeypatch)
    start(app, cfg("part"), role="Engineer", location="Texas")
    app.invoke(Command(resume=["software", ""]), cfg("part"))
    final = app.get_state(cfg("part")).values
    assert final["request"]["role"] == "software engineer"
    assert "HiringRequest" in llm.calls
    assert final["status"] == "fetched"


def test_blank_answer_for_a_missing_required_field_is_asked_again(monkeypatch):
    """No location at all: a blank reply cannot be assumed away, so the agent asks once more."""
    llm = engineer_llm(ClarityAssessment=[ClarityAssessment(is_clear=False, questions=["Which city?"])])
    app = make_app(llm, monkeypatch)
    start(app, cfg("miss"), role="Engineer", location="")
    app.invoke(Command(resume=[""]), cfg("miss"))
    snap = app.get_state(cfg("miss"))
    assert snap.next == ("ask_user",)  # asked again, not silently searched
    assert pending(app, cfg("miss"))[0]["round"] == 2


def test_blank_answers_survive_a_sqlite_restart(monkeypatch, tmp_path):
    from scout.checkpoint import make_sqlite_checkpointer

    db = str(tmp_path / "blank.sqlite")
    app1 = make_app(engineer_llm(), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    start(app1, cfg("persist"), role="Engineer", location="Texas")

    app2 = make_app(engineer_llm(), monkeypatch, checkpointer=make_sqlite_checkpointer(db))
    app2.invoke(Command(resume=[""]), cfg("persist"))
    assert app2.get_state(cfg("persist")).values["status"] == "fetched"


def test_questions_markdown_says_when_nothing_was_answered():
    text = questions_markdown({
        "request": {"role": "Engineer", "location": "Texas"}, "clarification_rounds": 1,
        "clarifications": [{"question": "Which discipline?", "answer": ""},
                           {"question": "Which city?", "answer": "Austin"}],
    })
    assert "_(no answer given)_" in text
    assert "**A:** Austin" in text
    assert "**A:** \n" not in text
