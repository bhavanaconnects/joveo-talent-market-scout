"""Browser check of the dashboard with a mocked API. Skipped without Playwright."""
import json
import pathlib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
root = pathlib.Path(__file__).parents[1] / "src/scout/web/static"
mix = [{"name":"A","count":30,"pct":58},{"name":"B","count":22,"pct":42}]
req = {"role":"data analyst","location":"Chennai"}
run = {"id":"x","status":"completed","request":req,"notes":[],"stats":{"salary":{"currency":"INR","median":1050000,"p25":None,"p75":None,"disclosed_count":1,"total_postings":52,"disclosure_pct":1.9},
 "overview":{"total_relevant":52,"work_mode_mix":mix,"seniority_mix":mix,"recent":{"last_7_days":9}},"skills":{"technical":mix,"professional":mix},"employers":{"top":mix},
 "outlook":{"label":"Hard to fill","rationale":["r"]},"confidence":{"overall":{"level":"Medium"}},"limitations":["l"]},
 "brief":{"sources":[{"id":"1","title":"t","posted":"2026-12-01T00:00:00Z","url":None}],"run_notes":{"postings_fetched":80,"duplicates_removed":10,"postings_analysed":52},
 "summary":"s","insights":[],"recommendations":{"suggested_title":"a","rationale":"b"}}}


def test_pages_render_and_thin_salary_is_withheld():
    def handle(route):
        url = route.request.url
        if not url.startswith("http://x.test"):
            return route.abort()
        path = url.split("//x.test")[-1]
        if path.startswith("/api/runs"):
            body = run if path.endswith("/x") else [{**run, "postings": 52, "outlook": "Hard to fill", "updated_at": "2026"}]
            return route.fulfill(body=json.dumps(body), content_type="application/json")
        file = root / (path.strip("/") or "index.html")
        return route.fulfill(path=str(file)) if file.is_file() else route.fulfill(status=404)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page, errors = browser.new_page(), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", handle)
        for width in (1280, 390):
            page.set_viewport_size({"width": width, "height": 900})
            for name in ("", "run/x", "report/x", "new", "reports", "intelligence"):
                page.goto("http://x.test/#/" + name)
                page.wait_for_timeout(300)
                text = page.inner_text("main")
                assert "[object" not in text and "undefined" not in text, name
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (name, width)
                if name in ("", "run/x"):
                    assert "Insufficient data" in text and "10,50,000" not in text
        run["stats"]["salary"].update(disclosed_count=6, p25=800000, p75=1200000)
        page.goto("http://x.test/#/run/x")
        page.reload()
        page.wait_for_timeout(300)
        assert "10,50,000" in page.inner_text("main")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.screenshot(path="/tmp/shot.png")
        assert not errors, errors
        browser.close()


def _serve(page, runs_body, run_body=None, status=200):
    """Route the page to the static files and a mocked API."""
    def handle(route):
        url = route.request.url
        if not url.startswith("http://x.test"):
            return route.abort()
        path = url.split("//x.test")[-1]
        if path.startswith("/api/runs"):
            body = run_body if (run_body is not None and path.endswith("/x")) else runs_body
            return route.fulfill(status=status, body=json.dumps(body), content_type="application/json")
        file = root / (path.strip("/") or "index.html")
        return route.fulfill(path=str(file)) if file.is_file() else route.fulfill(status=404)
    page.route("**/*", handle)


def _waiting(status, pause, **extra):
    return {**run, "status": status, "pause": pause, "clarifications": [], "postings": None, "outlook": None, "updated_at": "2026", **extra}


def test_paused_runs_ask_for_input_on_the_run_page_and_there_is_no_assistant_page():
    questions = _waiting("clarification", {"type": "clarification", "round": 1, "questions": ["Which discipline?"]})
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page, errors = browser.new_page(viewport={"width": 1280, "height": 900}), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        _serve(page, [questions], questions)
        page.goto("http://x.test/#/run/x")
        page.wait_for_selector(".composer")
        text = page.inner_text("main")
        assert "Which discipline?" in text and page.get_by_text("Send answers").count() == 1
        nav = page.inner_text("#nav")
        assert "AI Assistant" not in nav and page.inner_text("#nav-badge") == "1"  # the badge sits on Dashboard now
        assert not errors
        browser.close()

        browser = p.chromium.launch()
        page = browser.new_page()
        plan = _waiting("plan_approval", {"type": "plan_approval", "attempt": 1, "plan": {"title_variants": ["data analyst"], "location": "Chennai", "country": "in"}})
        _serve(page, [plan], plan)
        page.goto("http://x.test/#/run/x")
        page.wait_for_selector(".composer")
        assert page.get_by_text("Approve and search").count() == 1 and page.get_by_text("Reject plan").count() == 1
        assert page.input_value("#plan-location") == "Chennai"
        browser.close()

        browser = p.chromium.launch()
        page = browser.new_page()
        stopped = _waiting("interrupted", None, error="server restarted")
        _serve(page, [stopped], stopped)
        page.goto("http://x.test/#/run/x")
        page.wait_for_selector(".panel")
        assert page.get_by_text("Resume run").count() == 1
        browser.close()

        browser = p.chromium.launch()
        page = browser.new_page()
        _serve(page, [])
        for name, expected in (("", "No searches yet"), ("reports", "No reports yet")):
            page.goto("http://x.test/#/" + name)
            page.wait_for_selector(".empty")
            assert expected in page.inner_text("main"), name
        browser.close()

        browser = p.chromium.launch()
        page = browser.new_page()
        _serve(page, {"detail": "boom"}, status=500)
        page.goto("http://x.test/#/")
        page.wait_for_selector(".error-panel")
        assert "boom" in page.inner_text("main") and page.get_by_text("Try again").count() == 1
        browser.close()


def test_a_working_run_does_not_redraw_when_nothing_changed():
    """The run page polls while a run is working; it must not rebuild (blink) unless the data changed."""
    working = _waiting("running", None, step="fetch_postings", notes=["Planner ready."])
    calls = []
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        _serve(page, [working], working)
        page.on("request", lambda r: calls.append(r.url) if r.url.endswith("/api/runs/x") else None)
        page.goto("http://x.test/#/run/x")
        page.wait_for_selector(".spinner")
        page.evaluate("document.querySelector('.spinner').__kept = true")  # a property, so the page's HTML is unchanged
        page.wait_for_timeout(6500)  # more than two poll cycles
        assert len(calls) >= 3, calls  # it really did poll
        assert page.evaluate("document.querySelector('.spinner').__kept === true")  # and did not rebuild
        assert page.locator(".pulse-dot, .spinner").count() >= 1
        browser.close()
