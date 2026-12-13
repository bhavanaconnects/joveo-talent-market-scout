"""Skill extraction and ranking (pure Python, deterministic).

Each skill is counted AT MOST ONCE per posting (a set of names per posting), then
frequency and percentage are computed. The percentage denominator is the number of
postings that actually have a description to read, so postings with no text do not
silently drag every skill's percentage down.
"""
from __future__ import annotations

import re
import statistics
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Set, Tuple

from scout.analysis.schemas import SkillsAnalysis, SkillStat
from scout.analysis.skills_taxonomy import TAXONOMY, Skill
from scout.models import JobPosting

_TAGS = re.compile(r"<[^>]+>")
# An alias must not touch another letter/digit/+/# on either side: "sql" must not match
# inside "mysql" or "nosql", and "java" must not match inside "javascript".
_LEFT, _RIGHT = r"(?<![a-z0-9+#])", r"(?![a-z0-9+#])"


@lru_cache(maxsize=1)
def _compiled() -> Tuple[Tuple[Skill, "re.Pattern[str]"], ...]:
    out = []
    for skill in TAXONOMY:
        # longest alias first so "microsoft excel" wins over "excel"
        alts = "|".join(re.escape(a) for a in sorted(skill.aliases, key=len, reverse=True))
        tail = ""
        if skill.not_followed_by:
            tail = r"(?!\s+(?:" + "|".join(skill.not_followed_by) + r")\b)"
        out.append((skill, re.compile(f"{_LEFT}(?:{alts}){_RIGHT}{tail}")))
    return tuple(out)


def posting_text(p: JobPosting) -> str:
    return _TAGS.sub(" ", f"{p.title} {p.description}").lower()


def extract_skills(text: str) -> Set[str]:
    """Canonical names of all taxonomy skills found in ``text`` (each at most once)."""
    text = text.lower()
    return {skill.name for skill, pattern in _compiled() if pattern.search(text)}


def posting_skills(p: JobPosting, extra: Optional[Dict[str, Dict[str, str]]] = None) -> Set[str]:
    """Taxonomy matches plus any verified LLM skills for this posting."""
    return extract_skills(posting_text(p)) | set((extra or {}).get(p.id, {}))


def _rank(categories: dict, counts: dict, category: str, denom: int, top_n: int) -> List[SkillStat]:
    rows = [(name, c) for name, c in counts.items() if categories[name] == category]
    rows.sort(key=lambda r: (-r[1], r[0]))  # count desc, then name: fully deterministic
    return [SkillStat(name=n, category=category, count=c, pct=round(c / denom * 100, 1))  # type: ignore[arg-type]
            for n, c in rows[:top_n]]


_CATEGORY = {s.name: s.category for s in TAXONOMY}


def analyze_skills(postings: Sequence[JobPosting], top_technical: int = 15,
                   top_professional: int = 10,
                   extra: Optional[Dict[str, Dict[str, str]]] = None) -> SkillsAnalysis:
    categories = {n: c for skills in (extra or {}).values() for n, c in skills.items()}
    categories.update(_CATEGORY)
    readable = [p for p in postings if p.description and p.description.strip()]
    result = SkillsAnalysis(postings_analyzed=len(readable),
                            postings_without_description=len(postings) - len(readable))
    if not readable:
        return result

    counts: dict = {}
    per_posting: List[int] = []
    for p in readable:
        found = posting_skills(p, extra)
        per_posting.append(len(found))
        for name in found:
            counts[name] = counts.get(name, 0) + 1

    result.postings_with_any_skill = sum(1 for n in per_posting if n)
    result.median_skills_per_posting = float(statistics.median(per_posting))
    result.median_description_chars = int(statistics.median(len(p.description) for p in readable))
    result.technical = _rank(categories, counts, "technical", len(readable), top_technical)
    result.professional = _rank(categories, counts, "professional", len(readable), top_professional)
    return result
