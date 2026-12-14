"""While a run is working the page must update in place: no flicker, no lost state, no needless requests."""
import json
import pathlib

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
root = pathlib.Path(__file__).parents[1] / "src/scout/web/static"
REQ = {"role": "electrical engineer", "location": "Bangalore"}


def run_body(step, notes):
    return {"id": "x", "status": "running", "step": step, "request": REQ, "notes": notes, "pause": None,
            "plan": None, "stats": None, "brief": None, "clarifications": []}


def test_progress_updates_in_place_and_list_is_not_refetched():
    calls = {"list": 0, "run": 0}

    def handle(route):
        url = route.request.url
        if not url.startswith("http://x.test"):
            return route.abort()
        path = url.split("//x.test")[-1].split("?")[0]
        if path == "/api/runs":
            calls["list"] += 1
            return route.fulfill(body=json.dumps([]), content_type="application/json")
        if path == "/api/runs/x":
            calls["run"] += 1
            body = {1: run_body("plan_search", ["first note"]),
                    2: run_body("fetch_postings", ["first note", "second note"])}.get(
                calls["run"], run_body("analyze_market", ["first note", "second note", "third note"]))
            return route.fulfill(body=json.dumps(body), content_type="application/json")
        file = root / (path.strip("/") or "index.html")
        return route.fulfill(path=str(file)) if file.is_file() else route.fulfill(status=404)

    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page, errors = browser.new_page(), []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("**/*", handle)
        page.goto("http://x.test/#/run/x")
        page.wait_for_selector(".spinner")
        assert "Drafting the search plan" in page.inner_text("main")

        # Mark the live elements and close the activity log, as a person reading it might.
        page.evaluate("document.querySelector('.spinner').__mark = 'same-node'; document.querySelector('.log').open = false")

        # The next poll reports a later stage; wait for it to show up.
        page.wait_for_function("document.querySelector('main').innerText.includes('Fetching job postings')", timeout=8000)
        assert page.evaluate("document.querySelector('.spinner').__mark") == "same-node"  # spinner was not rebuilt
        assert page.evaluate("document.querySelector('.log').open") is False  # their choice survived
        assert "Activity log (2)" in page.inner_text(".log summary")
        assert page.inner_text(".stepper li.now") .strip().endswith("Collect")

        # Keep watching past the page's own 2.5 s list cache, so a badge that re-fetched on every poll would show up.
        page.wait_for_function("document.querySelector('main').innerText.includes('Analyzing the market')", timeout=10000)
        assert calls["run"] >= 3
        assert calls["list"] == 1, "the sidebar badge must not re-request the run list on every poll tick"
        assert errors == []
        browser.close()
