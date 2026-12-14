# Joveo Talent Market Scout

A LangGraph agent that takes a hiring request (role + location) and produces a short talent market brief
from real job postings. It asks you questions when the request is unclear, shows its search plan before it
fetches anything, and writes the brief as JSON and Markdown.

It was built for the Joveo AI Enablement Engineer assessment. The write-up is in [docs/WRITEUP.md](docs/WRITEUP.md)
and the deployment steps are in [docs/DEPLOY.md](docs/DEPLOY.md).

## How it works

1. Intake the request (role, location, optional seniority, work mode and currency).
2. If the request is ambiguous ("Engineer", "Texas"), pause and ask 1-3 questions, then continue with the answers.
3. Plan the search (title variants, location, dates) and let the user approve, edit or reject it.
4. The model calls the Adzuna search tool, and the postings are de-duplicated and filtered for relevance.
5. If there are too few relevant postings, broaden the search and try again, at most twice.
6. Analyse the postings in parallel batches (demand, pay, skills), then write the brief.

Python computes every number (counts, medians, percentiles, skill counts). The LLM only decides what is
ambiguous, proposes search titles and skills, and writes the wording. Missing data stays `None`, never `0`,
and salaries predicted by Adzuna are not counted as disclosed pay.

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
copy .env.example .env
pytest -q
```

Put your own keys in `.env` (Adzuna app id and key, Google API key for Gemini). The file is git-ignored.
Ollama is used as a fallback model if you have it running locally; set `LLM_FALLBACK_PROVIDER=none` to turn that off.
Python 3.10 or newer is needed.

## Run it

In the terminal:

```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore"
python scripts/run_cli.py --role "Engineer" --location "Texas"
```

Or in the browser:

```powershell
python -m scout.web
```

Then open http://127.0.0.1:8000. Runs started from the terminal show up in the browser too, because both read the
same SQLite checkpoint file. Run one server process only.

## Sample runs

`samples/` has one clear request and one ambiguous request. Each folder has `brief.json`, `brief.md` and
`questions.md`. To regenerate them (the second command pauses and asks two questions):

```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore" --brief-only --save-dir samples/clear-data-analyst-bangalore
python scripts/run_cli.py --role "Engineer" --location "Texas" --brief-only --save-dir samples/ambiguous-engineer-texas
```

When it asks, answer for example `Software engineering` and `Austin`, then press Enter to approve the plan.

## Blank or vague answers

- A completely blank answer can't be interpreted, so the agent does not ask the same questions again. It carries on
  with the request as submitted and writes that assumption in the run notes.
- Answers like "any" or "whatever" are judged by the LLM. Clarification stops after 2 rounds.
- If the role or location is still missing after that, the run stops without searching.

## Batch analysis

Relevant postings are split into batches of `LLM_BATCH_SIZE` (30 by default). Each batch runs as its own branch
using LangGraph `Send`. The LLM suggests skills, and Python keeps only the ones the posting text supports, merges
spelling variants such as Postgres and PostgreSQL, and counts each skill once per posting. Set
`LLM_BATCH_ANALYSIS=false` to use only the built-in skill list.

## Long-term memory

A LangGraph `Store` (SQLite, `data/memory.sqlite`) remembers the currency, work mode and experience level you type.
On a later request that leaves them empty they are filled in, and the run notes say so. Anything you type wins
and replaces the saved value. Nothing else is stored.

```powershell
python scripts/run_cli.py --role "Data Analyst" --location "Bangalore" --currency INR
python scripts/run_cli.py --role "Data Analyst" --location "Hyderabad"
python scripts/run_cli.py --forget-preferences
```

In the web app, `GET /api/preferences` shows what is saved and `DELETE /api/preferences` clears it.
Set `LONG_TERM_MEMORY=false` to switch the feature off.

## Web app notes

The interface is plain JavaScript modules in `src/scout/web/static/` with no build step. New files go directly
in that folder so they are included when the package is installed. The Joveo logo is `joveo-logo.png` in the same
folder; without it the app shows a text mark.

Failed, errored and interrupted runs can be removed with the "Clear failed runs" button on the dashboard, or with
`POST /api/runs/clear-failed`. A single run is removed with `DELETE /api/runs/{id}`. Finished reports, runs that are
waiting for an answer and rejected plans are kept.

Locally the server only listens on 127.0.0.1 and needs no password. To put it on a network, set `ACCESS_TOKEN`.
The server will not start on a public address without one.

## Deployment

There is a `Dockerfile` and a Render blueprint (`render.yaml`). See [docs/DEPLOY.md](docs/DEPLOY.md) for the steps,
the free-plan limits and a checklist to go through before pushing.

## Known limitations

- Adzuna only returns short description excerpts, so skill counts are probably too low.
- Few postings disclose pay, so salary figures can rest on very little data.
- Every batch is an LLM call. If a free quota runs out, the built-in skill list is used instead.
- Seniority and work mode are read from keywords, so they are approximate.
- The hiring outlook only reflects demand. Candidate supply can't be seen from job adverts.
- One server process and one shared access token, no per-user logins.
- On a free cloud host the filesystem is wiped on restart, so saved runs and preferences are lost.
