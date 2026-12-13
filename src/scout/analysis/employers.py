"""Employer aggregation with conservative name normalisation (pure Python).

Only variations that are reliably the same company are merged: case, punctuation
and legal suffixes ("Acme Pvt. Ltd." == "ACME Private Limited" == "Acme"). Words
such as "India" or "Technologies" are NOT stripped, because "Acme India" and
"Acme" may be different hiring entities. Merging too eagerly would be worse than
leaving a few variants apart.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, Optional, Sequence

from scout.analysis.dedupe import normalise_text
from scout.analysis.schemas import CountItem, EmployerAnalysis
from scout.models import JobPosting

_LEGAL_SUFFIXES = {
    "pvt", "private", "ltd", "limited", "inc", "incorporated", "llc", "llp", "lp",
    "corp", "corporation", "co", "company", "plc", "gmbh", "ag", "sa", "pty", "bv", "nv",
}
_UNKNOWN = {"", "confidential", "undisclosed", "unknown", "anonymous", "na", "n a",
            "not disclosed", "company confidential", "confidential company"}


def normalise_employer(name: Optional[str]) -> str:
    """Canonical key for an employer name; '' means unknown/unnamed."""
    tokens = normalise_text(name).split()
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    if len(tokens) > 1 and tokens[0] == "the":
        tokens.pop(0)
    key = " ".join(tokens)
    return "" if key in _UNKNOWN else key


def analyze_employers(postings: Sequence[JobPosting], top_n: int = 10) -> EmployerAnalysis:
    total = len(postings)
    counts: Counter = Counter()
    spellings: Dict[str, Counter] = defaultdict(Counter)
    unnamed = 0
    for p in postings:
        key = normalise_employer(p.company)
        if not key:
            unnamed += 1
            continue
        counts[key] += 1
        spellings[key][(p.company or "").strip()] += 1

    def display(key: str) -> str:  # most common original spelling; ties -> shortest, then alphabetical
        return sorted(spellings[key].items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))[0][0]

    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], display(kv[0]).lower()))
    top = [CountItem(name=display(k), count=c, pct=round(c / total * 100, 1)) for k, c in ranked[:top_n]]
    top5 = sum(c for _, c in ranked[:5])
    return EmployerAnalysis(
        total_postings=total, named_postings=total - unnamed, unnamed_postings=unnamed,
        unique_employers=len(counts), top=top,
        top5_share_pct=round(top5 / total * 100, 1) if total else None,
    )
