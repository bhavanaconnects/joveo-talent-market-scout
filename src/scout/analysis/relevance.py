"""Deterministic job-title relevance filter.

A posting is relevant when ALL words of at least one title variant appear in the
posting title (order-independent, plural-insensitive). "Senior Data Analyst -
Reporting" matches "data analyst"; "Data Engineer" does not.

Known limitation (documented in the write-up): pure keyword matching misses
unusual synonyms and can accept odd titles that merely contain the words.
"""
from __future__ import annotations

from typing import Iterable, List, Sequence, Set, Tuple

from scout.analysis.dedupe import normalise_text
from scout.models import JobPosting

_STOPWORDS = {"and", "or", "of", "the", "a", "an", "for", "to", "in", "at"}


def _tokens(text: str) -> Set[str]:
    out = set()
    for tok in normalise_text(text).split():
        if tok in _STOPWORDS:
            continue
        out.add(tok[:-1] if len(tok) > 3 and tok.endswith("s") else tok)
    return out


def is_relevant(title: str, variants: Iterable[str]) -> bool:
    title_tokens = _tokens(title)
    for variant in variants:
        needed = _tokens(variant)
        if needed and needed <= title_tokens:
            return True
    return False


def filter_relevant(
    postings: Sequence[JobPosting], variants: Sequence[str]
) -> Tuple[List[JobPosting], List[JobPosting]]:
    """Split postings into (relevant, irrelevant)."""
    relevant: List[JobPosting] = []
    irrelevant: List[JobPosting] = []
    for p in postings:
        (relevant if is_relevant(p.title, variants) else irrelevant).append(p)
    return relevant, irrelevant
