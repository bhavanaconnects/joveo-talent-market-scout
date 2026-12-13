"""Duplicate-posting detection (pure Python, deterministic).

Two passes:
  1. same API id            -> exact duplicate
  2. same normalised (title, company, location) -> the same job listed twice
     (when the company is unknown, a description prefix is added to the key so
     unrelated jobs are not merged by accident)

When two copies exist, the one with a real (non-predicted) salary is kept.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Tuple

from pydantic import BaseModel, Field

from scout.models import JobPosting

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalise_text(text: str | None) -> str:
    """Lowercase, drop punctuation, collapse whitespace."""
    return _NON_ALNUM.sub(" ", (text or "").lower()).strip()


class DedupeResult(BaseModel):
    unique: List[JobPosting] = Field(default_factory=list)
    removed_same_id: int = 0
    removed_same_content: int = 0

    @property
    def total_removed(self) -> int:
        return self.removed_same_id + self.removed_same_content


def _content_key(p: JobPosting) -> Tuple[str, ...]:
    key = (normalise_text(p.title), normalise_text(p.company), normalise_text(p.location))
    if not key[1]:  # unknown employer: be conservative
        return key + (normalise_text(p.description)[:200],)
    return key


def dedupe_postings(postings: Iterable[JobPosting]) -> DedupeResult:
    result = DedupeResult()
    by_id: Dict[str, int] = {}
    by_key: Dict[Tuple[str, ...], int] = {}

    for posting in postings:
        if posting.id in by_id:
            result.removed_same_id += 1
            _maybe_replace(result.unique, by_id[posting.id], posting)
            continue
        key = _content_key(posting)
        if key in by_key:
            result.removed_same_content += 1
            _maybe_replace(result.unique, by_key[key], posting)
            by_id[posting.id] = by_key[key]
            continue
        idx = len(result.unique)
        result.unique.append(posting)
        by_id[posting.id] = idx
        by_key[key] = idx
    return result


def _maybe_replace(unique: List[JobPosting], idx: int, candidate: JobPosting) -> None:
    kept = unique[idx]
    if candidate.has_disclosed_salary and not kept.has_disclosed_salary:
        unique[idx] = candidate
