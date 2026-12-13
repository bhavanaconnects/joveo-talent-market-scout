# Joveo Talent Market Scout

A human-in-the-loop LangGraph agent that turns a hiring request into an
evidence-backed talent market brief using real job postings (Adzuna).

> Status: **submission build** - LangGraph agent, market analysis, structured report, web dashboard, long-term memory and a deployable image.
> Write-up: [docs/WRITEUP.md](docs/WRITEUP.md) | Deployment guide: [docs/DEPLOY.md](docs/DEPLOY.md)

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
copy .env.example .env   # then fill in your keys
pytest -q
```

## Design rules
- Python computes every number (counts, medians, percentiles); the LLM only interprets.
- Missing data is `None`, never `0`. API-predicted salaries are not counted as disclosed.
- Secrets live only in `.env` (git-ignored). The assessment PDF is git-ignored too.

## Try the agent in the terminal
```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore"
python scripts/run_cli.py --role "Engineer" --location "Texas"
```

## Sample runs
`samples/` holds one clear request and one ambiguous request, each with `brief.json`, `brief.md` and `questions.md`.
Regenerate them with real answers (the second command pauses and asks you two questions):
```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore" --brief-only --save-dir samples/clear-data-analyst-bangalore
python scripts/run_cli.py --role "Engineer" --location "Texas" --brief-only --save-dir samples/ambiguous-engineer-texas
```
When asked, answer for example `Software engineering` and `Austin`; press Enter to approve the search plan.

## Vague or blank answers
- A reply that is blank (or only punctuation) cannot be interpreted, so the agent does not repeat the same questions.
  It continues with the request as submitted, records that assumption in the brief's run notes and still shows the search plan for approval.
- Words such as "any" or "whatever" are judged by the LLM; the number of clarification rounds is capped at `max_clarification_rounds` (2).
- If the role or the location is still missing, the agent asks again until the cap is reached and then stops without searching.

## Web dashboard (Phase 6)
No Node or build step. From the project root, with `.env` filled in:
```powershell
pip install -e ".[dev]"
python -m scout.web
```
Open http://127.0.0.1:8000.

The UI is plain ES modules (no build) in `src/scout/web/static/`: `app.js` (router/shell), `lib.js` (helpers, states),
`charts.js`, `dashboard.js`, `search.js`, `agent.js` (progress, clarification, plan approval, conversation),
`run.js` (market intelligence and report), `pages.js` (AI Assistant, indexes) and `app.css` (design tokens first).
Every figure shown comes from the API; nothing is placeholder data. Keep new files flat in `static/` so the package-data glob still ships them. Run one server process only. Locally it listens on 127.0.0.1 without a password. To put it on a network set `ACCESS_TOKEN` (the server refuses to listen publicly without one); see [docs/DEPLOY.md](docs/DEPLOY.md).
Runs, including CLI runs, are read from the same SQLite checkpoint file.

### Clearing failed runs
Runs that failed, errored or were interrupted (for example by closing the server mid-run) pile up on the dashboard.
Use **Clear N failed runs** on the dashboard, or call `POST /api/runs/clear-failed`. One run can be removed with
`DELETE /api/runs/{id}`. Completed reports, runs waiting for your answer and rejected plans are kept.

### Official logo
Save the official Joveo logo as `src/scout/web/static/joveo-logo.svg` (or `joveo-logo.png`). The interface shows it
automatically; without the file it falls back to a plain text mark. Use only a logo file you are allowed to use.

## Long-term memory (stretch goal)
A LangGraph `Store` (SQLite, `data/memory.sqlite`) remembers the optional **currency**, **work mode** and **experience level**
you type. A later request that leaves them empty gets them filled in, and the run notes say so. Values you type always win and
replace the saved ones. Nothing else is stored.
```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore" --currency INR   # remembered
python scripts/run_cli.py --role "Data Analyst" --location "Hyderabad"                    # currency INR applied
python scripts/run_cli.py --forget-preferences                                            # delete them
```
In the web app, `GET /api/preferences` shows what is saved and `DELETE /api/preferences` forgets it. Set `LONG_TERM_MEMORY=false` to turn it off.

## Deployment
A `Dockerfile` and a Render Blueprint (`render.yaml`) are included. Step-by-step instructions, the free-plan caveats and the
pre-push checklist are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Batch analysis (Step 4)
Relevant postings are split into batches of `LLM_BATCH_SIZE` (default 30) and sent to parallel
`analyze_batch` branches with LangGraph `Send`. The LLM proposes skills; Python keeps only those
the posting text supports, merges spellings, and computes every count. Set
`LLM_BATCH_ANALYSIS=false` to use the curated skill list alone.

## Known limitations
- Adzuna returns short description excerpts, so skill frequencies are likely understated.
- Few postings disclose pay, so salary figures can rest on very little data.
- Each batch is an LLM call; a free-tier quota can run out, in which case the curated list is used.
- Seniority and work mode are read from keywords and are approximate.
- The outlook measures demand only; candidate supply is not observable from job adverts.
- The web app is meant for one server process. Public access is protected by one shared `ACCESS_TOKEN`, not per-user logins.
- On a free cloud host the filesystem is ephemeral, so saved runs and preferences are lost when the service restarts.
