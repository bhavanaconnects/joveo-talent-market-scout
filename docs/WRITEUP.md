# Talent Market Scout Agent: Write-up

A human-in-the-loop agent built with Python, LangGraph and LangChain. It turns a hiring request into an evidence-backed talent market brief from real Adzuna job postings.

## 1. Architecture

One `StateGraph` over a typed `ScoutState` (`TypedDict`). The state holds the request, clarification answers, search plan, postings, batch results, statistics, the brief and run notes. All of it is JSON-serialisable, so checkpoints survive restarts; fields several nodes add to (`clarifications`, `batch_results`, `run_notes`) use reducers.

Flow: `intake -> assess_request -> (ask_user -> merge_answers -> assess_request) | plan_search -> approve_plan -> fetch_postings -> filter_postings -> (broaden_search, max 2 times) -> analyze_batch (parallel, via Send) -> analyze_market -> write_brief`. Routing lives in conditional edges, not inside nodes. The Adzuna API is a LangChain `@tool` bound to the model, which chooses queries and title variants; the code enforces the approved location and caps the calls.

**Key decision: computation is separate from interpretation.** Python calculates every number (counts, salary statistics, employer and skill frequencies, confidence, outlook). The LLM only judges and words things: is the request ambiguous, which titles to search, which skills a batch mentions, and the narrative. Each insight lists the postings behind it, so every figure traces back to real postings. The brief is validated with Pydantic and written as JSON and Markdown.

**Long-term memory (bonus):** a LangGraph `Store` remembers the currency, work mode and experience level the user types and reuses them on later requests. The run notes always say when a saved value was used.

## 2. Human-in-the-loop

Two pauses, both with `interrupt()` and resumed by `Command(resume=...)` on the same `thread_id`:
- **Clarification:** for an ambiguous request ("Engineer", "Texas") it asks 1-3 questions, merges the answers and continues. A clear request skips the pause.
- **Plan approval:** the user approves, edits or rejects the search plan before anything is fetched.

A SQLite checkpointer stores the paused state, so runs resume even after a restart. On resume LangGraph re-runs the paused node from its top, so nothing before `interrupt()` has side effects. Loops are bounded: 2 clarification rounds, 3 plan attempts, 2 search retries. A blank answer is not asked again; the agent proceeds with the request as submitted and records that assumption.

## 3. Failure modes (what it gets wrong, and why)

- **Skills are understated:** Adzuna returns short description excerpts, not full postings.
- **Pay rests on few postings:** few adverts disclose salary. Confidence drops for small samples, but a median from a handful is still weak.
- **The outlook measures demand only:** adverts say nothing about candidate supply or time-to-hire. The label is a heuristic I chose, not a measured outcome.
- **Relevance is keyword-based:** borderline titles can be wrongly kept or dropped; seniority and work mode are read from keywords too.
- **No currency conversion:** if the requested currency differs from the market's, the brief reports the market's and says so.
- **Run-to-run variation:** skill extraction depends on which model answered (Gemini, Ollama or the curated list).
- **Mostly tested with fakes:** a scripted LLM and a fake jobs API; real-model behaviour is checked only by the sample runs.
- **Small deployment:** one process and one shared token; on a free host, saved runs vanish on restart.

Handled edge cases: more than 200 postings (parallel batches), very few postings (broaden twice, then say so), missing or mixed salary data (disclosed and predicted pay kept apart, missing stays `None`), API rate limits and errors (retries with backoff, reported in run notes), malformed LLM output (Pydantic validation, repair prompts, fallback model).

## 4. What I would build next

1. A Postgres checkpointer and store, so a deployed instance keeps runs and preferences.
2. A hand-labelled set of postings to measure skill-extraction accuracy and tune prompts.
3. More data sources to approximate candidate supply, plus dated exchange rates for conversion.
4. Outlook thresholds calibrated against real recruitment outcomes.
5. Per-user login instead of a shared token, and streaming progress in the interface.
