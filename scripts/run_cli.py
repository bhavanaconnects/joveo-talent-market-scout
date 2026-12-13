import argparse
import json
import uuid

from langgraph.types import Command

from scout.checkpoint import make_sqlite_checkpointer
from scout.config import get_settings
from scout.graph import build_graph
from scout.llm import get_chat_model, get_fallback_model, ollama_status
from scout.logging_setup import configure_logging
from scout.memory import forget_preferences, make_sqlite_store
from scout.nodes import Deps
from scout.report.export import save_run


def pending(app, config):
    return [i.value for t in app.get_state(config).tasks for i in t.interrupts]


def ask_plan_decision(plan, error=None):
    """Show the plan; return the resume value (approve, reject, or edit with a JSON object)."""
    print("\n--- Proposed search plan ---")
    if error:
        print("! Your last reply was not accepted:", error)
    print(json.dumps(plan, indent=2))
    while True:
        raw = input("Enter = approve | 'reject' = stop | or paste JSON with the fields to change: ").strip()
        if not raw:
            return {"action": "approve"}
        if raw.lower() in ("reject", "r", "no"):
            return {"action": "reject"}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            print('That was not valid JSON. Example: {"max_days_old": 14}. Press Enter to approve.')
            continue
        if not isinstance(parsed, dict):
            print("The edit must be a JSON object like {...}. Press Enter to approve.")
            continue
        return {"action": "edit", "plan": parsed}


def print_debug(v):
    """The Phase 1-4 diagnostic printout (unchanged)."""
    print("\n=== RESULT ===")
    print("status:", v.get("status"))
    print("request:", v.get("request"))
    print("clarifications:", v.get("clarifications", []))
    print("final plan:", json.dumps(v.get("search_plan", {})))
    print("fetch info:", v.get("fetch_info"))
    for a in v.get("search_attempts", []):
        print("  attempt:", a)
    print("relevant postings:", len(v.get("postings", [])))
    for p in v.get("postings", [])[:5]:
        print("  *", p["title"], "|", p.get("company"), "|", p.get("location"))
    stats = v.get("stats")
    if stats:
        sal, ov, sk, em, ol = stats.get("salary"), stats["overview"], stats["skills"], stats["employers"], stats["outlook"]
        print("\n=== MARKET ANALYSIS (computed by Python) ===")
        print(f"relevant postings: {ov['total_relevant']} | last 7 days: {ov['recent']['last_7_days']}")
        if sal:
            print(f"salary ({sal['currency']}): disclosed {sal['disclosed_count']}/{sal['total_postings']} "
                  f"({sal['disclosure_pct']}%) | median {sal['median']} | middle 50%: {sal['p25']} - {sal['p75']}")
        print("top skills:", ", ".join(f"{x['name']} {x['pct']}%" for x in sk["technical"][:5]) or "none")
        print("top employers:", ", ".join(f"{x['name']} ({x['count']})" for x in em["top"][:5]) or "none")
        print(f"hiring outlook: {ol['label']} (confidence: {ol['confidence']['level']}) - score {ol['score']}/{ol['max_score']}")
        for line in ol["rationale"][:6]:
            print("   *", line)
        print("overall confidence:", stats["confidence"]["overall"]["level"], "-", "; ".join(stats["confidence"]["overall"]["reasons"]))
        print("limitations:")
        for line in stats["limitations"]:
            print("  -", line)
    print("run notes:")
    for n in v.get("run_notes", []):
        print("  -", n)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", default="")
    ap.add_argument("--location", default="")
    ap.add_argument("--experience", default=None)
    ap.add_argument("--work-mode", default=None, choices=["remote", "hybrid", "on-site", "any"])
    ap.add_argument("--currency", default=None)
    ap.add_argument("--thread-id", default=None)
    ap.add_argument("--user-id", default="default", help="whose saved preferences (currency, work mode) to use")
    ap.add_argument("--forget-preferences", action="store_true", help="delete saved preferences for --user-id, then exit")
    ap.add_argument("--save-dir", default=None, help="write brief.json, brief.md and questions.md here")
    ap.add_argument("--brief-only", action="store_true", help="print only the final brief")
    args = ap.parse_args()

    settings = get_settings()
    configure_logging(settings)
    problems = settings.config_problems()
    if problems:
        raise SystemExit("Configuration problem(s):\n  - " + "\n  - ".join(problems) + "\nEdit your .env file and try again.")
    if get_fallback_model(settings) is not None:
        ready, msg = ollama_status(settings)
        print(("[fallback OK] " if ready else "[fallback WARNING] ") + msg)
        if ready:
            print("If Gemini fails or runs out of quota, the agent switches to Ollama automatically.")
    store = make_sqlite_store(settings.memory_db_path) if settings.long_term_memory else None
    if args.forget_preferences:
        forget_preferences(store, args.user_id)
        print("Saved preferences deleted for user:", args.user_id)
        return
    deps = Deps(llm=get_chat_model(), settings=settings, fallback_llm=get_fallback_model())
    app = build_graph(deps, make_sqlite_checkpointer(settings.checkpoint_db_path), store=store)
    config = {"configurable": {"thread_id": args.thread_id or str(uuid.uuid4()), "user_id": args.user_id}}
    print("thread:", config["configurable"]["thread_id"])

    request = {"role": args.role, "location": args.location, "experience_level": args.experience,
               "work_mode": args.work_mode, "currency": args.currency}
    app.invoke({"request": request}, config)

    while pending(app, config):
        payload = pending(app, config)[0]
        if payload["type"] == "clarification":
            print("\n--- The agent needs clarification ---")
            answers = [input(f"{q}\n> ") for q in payload["questions"]]
            app.invoke(Command(resume=answers), config)
        elif payload["type"] == "plan_approval":
            app.invoke(Command(resume=ask_plan_decision(payload["plan"], payload.get("error"))), config)
        else:
            print("Unknown pause type:", payload.get("type"))
            break

    v = app.get_state(config).values
    if not args.brief_only:
        print_debug(v)
    if v.get("brief_markdown"):
        print("\n=== MARKET BRIEF ===\n")
        print(v["brief_markdown"])
    else:
        print("\nNo brief was produced for this run (see the run notes above).")
    if args.save_dir:
        if v.get("brief"):
            for path in save_run(v, args.save_dir):
                print("saved:", path)
        else:
            print("Nothing saved: this run produced no brief.")


if __name__ == "__main__":
    main()