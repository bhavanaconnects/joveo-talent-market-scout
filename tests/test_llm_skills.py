"""Step 4: batching, verification of LLM skills, merging and the graph fan-out."""
from scout.analysis.llm_skills import BatchSkills, ground, make_batches, merge_batches
from scout.analysis.skills import analyze_skills
from scout.report.schemas import MarketBrief
from tests.builders import posting
from tests.test_graph_flow import cfg, default_llm, start
from tests.test_report_graph import make_app


def test_large_result_sets_are_split_without_loss():
    batches = make_batches(list(range(450)), 30)
    assert len(batches) == 15 and sum(batches, []) == list(range(450))


def test_only_skills_written_in_the_posting_are_kept():
    p = posting(id="1", description="We use Postgres and Snowflake.")
    found = ground([p], BatchSkills.model_validate({"postings": [
        {"id": "1", "technical": ["Postgres", "Snowflake", "Kubernetes"]},
        {"id": "made-up", "technical": ["Snowflake"]}]}))
    assert found == {"1": {"PostgreSQL": "technical", "Snowflake": "technical"}}


def test_spellings_merge_and_count_once_per_posting():
    merged = merge_batches([{"skills": {"1": {"Snowflake": "technical"}}},
                            {"skills": {"2": {"snowflake": "technical"}}},
                            {"skills": {"3": {"Snowflake": "technical"}}}])
    postings = [posting(id=i, description="Snowflake") for i in ("1", "2", "3")]
    stats = analyze_skills(postings, extra=merged)
    assert [(s.name, s.count) for s in stats.technical] == [("Snowflake", 3)]


def test_graph_runs_one_llm_call_per_batch_and_stays_traceable(monkeypatch):
    reply = {"postings": [{"id": "data analyst-0", "technical": ["SQL", "Snowflake"]}]}
    llm = default_llm(structured={"BatchSkills": [reply]})
    app = make_app(llm, monkeypatch, llm_batch_size=30)
    start(app, cfg("s4"))
    values = app.get_state(cfg("s4")).values
    assert llm.calls.count("BatchSkills") == 2  # 40 postings
    assert len(values["batch_results"]) == 2
    brief = MarketBrief.model_validate(values["brief"])
    assert all(i.traceable for i in brief.insights)
    assert "Snowflake" not in [s["name"] for s in values["stats"]["skills"]["technical"]]
