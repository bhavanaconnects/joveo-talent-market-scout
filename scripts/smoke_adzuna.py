"""Manual check against the REAL Adzuna API.  Run: python scripts/smoke_adzuna.py"""
from scout.analysis.dedupe import dedupe_postings
from scout.config import get_settings
from scout.tools.adzuna import build_client

WHAT, WHERE, COUNTRY = "data analyst", "Bangalore", "in"

client = build_client()

print("== Raw field check (page 1, first 3 jobs) ==")
raw = client.get_page_raw(COUNTRY, 1, {"what": WHAT, "where": WHERE, "max_days_old": 30})
print("top-level keys:", sorted(raw.keys()), "| count:", raw.get("count"))
for item in raw.get("results", [])[:3]:
    print(" -", item.get("title"), "|",
          {k: item.get(k) for k in ("salary_min", "salary_max", "salary_is_predicted", "created")})

print("\n== Multi-page search (2 pages) ==")
res = client.search(what=WHAT, where=WHERE, country=COUNTRY, max_days_old=30, max_pages=2)
dd = dedupe_postings(res.postings)
disclosed = [p for p in dd.unique if p.has_disclosed_salary]
predicted = [p for p in dd.unique if p.salary_is_predicted]
print(f"fetched={len(res.postings)} unique={len(dd.unique)} duplicates_removed={dd.total_removed}")
print(f"total_available={res.total_available} pages={res.pages_fetched} invalid_skipped={res.invalid_skipped}")
print(f"real salary: {len(disclosed)} | predicted salary (ignored): {len(predicted)}")
print("warnings:", res.warnings or "none")
for p in dd.unique[:5]:
    print(" *", p.title, "|", p.company, "|", p.location)
print("\nSettings (secrets hidden):", get_settings())
