# Talent Market Scout Agent

A human-in-the-loop agent, built with Python, LangGraph and LangChain, that turns a hiring request into an evidence-backed talent market brief from real Adzuna job postings.

## Architecture

A single `StateGraph` over a typed, JSON-serialisable state:

`intake → assess request ⇄ clarify → plan search → approve plan → fetch → filter (broaden if too few) → analyse batches in parallel → analyse market → write brief`

- **Tool use:** the model calls an Adzuna `@tool` to choose queries and title variants. Code enforces the approved location and caps the calls.
- **Scale:** postings are split into batches and analysed in parallel with `Send`.
- **Key decision:** Python calculates every number; the LLM only interprets and words them. Each insight lists its source postings, and the brief is validated with Pydantic and exported as JSON and Markdown.
- **Memory:** a LangGraph `Store` reuses saved currency, work mode and experience level, and says when it has.

## Human-in-the-loop

The graph pauses with `interrupt()` at two points and resumes on the same thread:

1. **Clarification:** an ambiguous request gets 1–3 questions; a clear one skips this step.
2. **Plan approval:** the user approves, edits or rejects the search plan before any postings are fetched.

A SQLite checkpointer lets paused runs survive restarts. All loops are bounded.

## Reliability

Rate limits and API errors are retried with backoff. Malformed model output is repaired or passed to a fallback model. Sparse results broaden the search up to twice, and missing salaries are never invented.

## Failure modes

- Skills are understated because Adzuna returns only description excerpts.
- Few adverts disclose pay, so salary figures can rest on small samples.
- The market outlook is a demand-only heuristic; it says nothing about candidate supply.
- Keyword-based relevance filtering can misjudge borderline titles.
- Automated tests use a scripted model and a fake jobs API, so real-model quality is checked only through sample runs.
- The app runs as one process with no login, and free hosting loses saved runs on restart.

## What's next

1. Move checkpoints and memory to Postgres.
2. Measure skill-extraction accuracy on hand-labelled postings.
3. Add candidate-supply data and calibrate the outlook against hiring outcomes.
4. Add per-user login and live progress updates.
