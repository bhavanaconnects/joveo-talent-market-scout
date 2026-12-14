# Deploying Talent Market Scout

The app is one Python process: a FastAPI server that also serves the web interface. It needs three secrets
(`ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GOOGLE_API_KEY`) and a password for the site (`ACCESS_TOKEN`).

**Why the password matters.** Every visitor who can start a search spends *your* Gemini and Adzuna quota. The server
therefore refuses to listen on a public address without `ACCESS_TOKEN`. Share the token only with the people who should
use the demo (for example, in your submission email).

## Option A: Render (free, about 10 minutes)

1. Push the project to a **public GitHub repository** (see "Before you push" below).
2. Create an account at <https://render.com> and choose **New > Blueprint**. Connect the repository.
   Render reads `render.yaml` and proposes one web service, `joveo-talent-market-scout`.
3. When asked, enter `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` and `GOOGLE_API_KEY`. Leave `ACCESS_TOKEN` alone: Render generates one.
4. Click **Apply**. The first build takes a few minutes. The service is live when the log shows
   `Uvicorn running` and the health check (`/healthz`) turns green.
5. Open the service's **Environment** tab and copy the generated `ACCESS_TOKEN`.
6. Open your `https://<name>.onrender.com` address. The browser asks for a user name and password:
   type anything as the user name and the token as the password.

Prefer the manual route? **New > Web Service**, pick the repository, runtime **Docker**, instance type **Free**,
health check path `/healthz`, and add the same environment variables as in `render.yaml`.

### What to expect on the free plan
- The service **sleeps after 15 minutes without traffic** and takes about a minute to wake up. Open it a few minutes before a demo or interview.
- Its **filesystem is ephemeral**: saved runs, checkpoints and remembered preferences disappear on every restart or redeploy. Download the reports you want to keep (Reports page).
- Free instance hours are limited per month. Check Render's current free-plan page before relying on it.
- Ollama cannot run there, so `LLM_FALLBACK_PROVIDER=none`. If Gemini's free quota runs out, the agent falls back to its curated skill list and template text and says so in the run notes.

## Option B: any Docker host
```powershell
docker build -t joveo-scout .
docker run --rm -p 8000:8000 `
  -e ADZUNA_APP_ID=... -e ADZUNA_APP_KEY=... -e GOOGLE_API_KEY=... `
  -e ACCESS_TOKEN=choose-a-long-random-password -e ALLOWED_HOSTS=localhost `
  joveo-scout
```
Then open <http://localhost:8000>. On a real host set `ALLOWED_HOSTS` to your domain (comma separated, `*.example.com` works) and
put the container behind HTTPS (most platforms do this for you): the password travels in an HTTP Basic header.
Mount a volume at `/app/data` if the platform offers one and you want runs to survive restarts.

## Settings reference
| Variable | Default | Purpose |
|---|---|---|
| `WEB_HOST` | `127.0.0.1` | Interface to listen on. The image sets `0.0.0.0`. |
| `PORT` | `8000` | Port. Most platforms set this for you. |
| `ACCESS_TOKEN` | empty | Password for every page and API call. **Required** when `WEB_HOST` is not local. |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the server answers to (wrong host gives a 400). |
| `LLM_FALLBACK_PROVIDER` | `ollama` | Use `none` on a cloud host. |
| `LONG_TERM_MEMORY` | `true` | Remember currency / work mode / experience level between runs. |

## Before you push (checklist)
- [ ] `.env` is **not** in the repository (`git status` must not list it) and no key appears in any file.
- [ ] The assessment PDF is not in the repository.
- [ ] `data/` is not committed (the `.gitignore` already covers the SQLite files and their `-wal` / `-shm` companions).
- [ ] `pytest -q` passes.
- [ ] The samples were regenerated with real answers (see README).
- [ ] `src/scout/web/static/joveo-logo.png` is present (the interface falls back to a text mark without it).

## Troubleshooting
- **400 "Invalid host header"**: add the address you typed to `ALLOWED_HOSTS`.
- **401 on every page**: use the `ACCESS_TOKEN` value as the password (the user name can be anything).
- **Server exits immediately with "Refusing to listen"**: set `ACCESS_TOKEN`.
- **"Configuration problem(s)"**: one of the three API keys is missing.
- **Rotating the password**: change `ACCESS_TOKEN` in the Render dashboard; the service restarts.
