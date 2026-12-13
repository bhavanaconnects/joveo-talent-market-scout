"""Adzuna jobs API: HTTP client plus the LangChain ``@tool`` the model calls.

Responsibilities handled here (assessment edge cases):
  * pagination across several pages
  * rate limits (HTTP 429, honouring Retry-After) and 5xx / timeouts with backoff
  * validation of every external record (bad records are skipped and counted)
  * graceful partial results if a later page fails
  * never leaking the API key into error messages or logs
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import httpx
from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, ValidationError

from scout.config import ConfigError, get_settings
from scout.models import FetchResult, JobPosting

BASE_URL = "https://api.adzuna.com/v1/api/jobs"

SUPPORTED_COUNTRIES = {
    "at", "au", "be", "br", "ca", "ch", "de", "es", "fr", "gb",
    "in", "it", "mx", "nl", "nz", "pl", "sg", "us", "za",
}
MAX_RETRY_AFTER_SECONDS = 30.0


class AdzunaError(Exception):
    """Base class for jobs-API failures."""


class AdzunaAuthError(AdzunaError):
    """Credentials rejected (HTTP 401/403). Retrying will not help."""


class AdzunaRateLimitError(AdzunaError):
    """Still rate-limited after all retries."""


class AdzunaAPIError(AdzunaError):
    """Any other API/transport failure, or a malformed response."""


# ---------------------------------------------------------------- validation
class _RawCompany(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_name: Optional[str] = None


class _RawLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    display_name: Optional[str] = None


class _RawJob(BaseModel):
    """Loose schema for one Adzuna result. Extra fields are ignored."""

    model_config = ConfigDict(extra="ignore")

    id: Union[str, int]
    title: str
    description: str = ""
    created: Optional[str] = None
    redirect_url: Optional[str] = None
    contract_type: Optional[str] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_is_predicted: Optional[Union[str, int, bool]] = None
    company: Optional[_RawCompany] = None
    location: Optional[_RawLocation] = None

    def to_posting(self) -> JobPosting:
        def positive(v: Optional[float]) -> Optional[float]:
            # 0 or negative means "no salary", never a real zero salary.
            return v if v is not None and v > 0 else None

        predicted = str(self.salary_is_predicted).strip().lower() in {"1", "true"}
        return JobPosting(
            id=str(self.id),
            title=self.title.strip(),
            company=(self.company.display_name.strip() if self.company and self.company.display_name else None),
            location=(self.location.display_name.strip() if self.location and self.location.display_name else None),
            description=self.description or "",
            created=_parse_datetime(self.created),
            url=self.redirect_url,
            contract_type=self.contract_type,
            salary_min=positive(self.salary_min),
            salary_max=positive(self.salary_max),
            salary_is_predicted=predicted,
        )


def _parse_datetime(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# -------------------------------------------------------------------- client
class AdzunaClient:
    """Thin, testable wrapper around the Adzuna search endpoint."""

    def __init__(
        self,
        app_id: str,
        app_key: str,
        *,
        http_client: Optional[httpx.Client] = None,
        timeout: float = 20.0,
        results_per_page: int = 50,
        request_delay: float = 0.5,
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._app_id = app_id
        self._app_key = app_key
        self._http = http_client or httpx.Client(timeout=timeout)
        self._per_page = results_per_page
        self._delay = request_delay
        self._max_retries = max_retries
        self._sleep = sleep

    # -- one HTTP page, with retries -------------------------------------
    def get_page_raw(
        self, country: str, page: int, params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Fetch one page and return the decoded JSON body."""
        url = f"{BASE_URL}/{country}/search/{page}"
        query = {
            "app_id": self._app_id,
            "app_key": self._app_key,
            "results_per_page": self._per_page,
            "content-type": "application/json",
            **{k: v for k, v in params.items() if v not in (None, "")},
        }
        last_problem = "unknown error"
        for attempt in range(self._max_retries + 1):
            try:
                resp = self._http.get(url, params=query)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                # Only the exception *type* is reported: messages can contain the URL (and key).
                last_problem = f"network error ({type(exc).__name__})"
                self._backoff(attempt)
                continue

            if resp.status_code == 200:
                try:
                    body = resp.json()
                except ValueError as exc:
                    raise AdzunaAPIError("API returned non-JSON content") from exc
                if not isinstance(body, dict):
                    raise AdzunaAPIError("API returned an unexpected JSON shape")
                return body
            if resp.status_code in (401, 403):
                raise AdzunaAuthError(
                    f"Adzuna rejected the credentials (HTTP {resp.status_code}). Check ADZUNA_APP_ID / ADZUNA_APP_KEY."
                )
            if resp.status_code == 429:
                last_problem = "rate limited (HTTP 429)"
                self._backoff(attempt, resp.headers.get("Retry-After"))
                continue
            if resp.status_code >= 500:
                last_problem = f"server error (HTTP {resp.status_code})"
                self._backoff(attempt)
                continue
            raise AdzunaAPIError(f"Adzuna request failed (HTTP {resp.status_code})")

        if "429" in last_problem:
            raise AdzunaRateLimitError(f"Gave up after retries: {last_problem}")
        raise AdzunaAPIError(f"Gave up after retries: {last_problem}")

    def _backoff(self, attempt: int, retry_after: Optional[str] = None) -> None:
        if attempt >= self._max_retries:
            return  # out of retries; caller will raise
        wait = 2.0 ** attempt
        if retry_after:
            try:
                wait = max(wait, float(retry_after))
            except ValueError:
                pass
        self._sleep(min(wait, MAX_RETRY_AFTER_SECONDS))

    # -- multi-page search ------------------------------------------------
    def search(
        self,
        *,
        what: str,
        where: str,
        country: str,
        max_days_old: Optional[int] = 30,
        max_pages: int = 4,
    ) -> FetchResult:
        """Fetch up to ``max_pages`` pages. Returns partial results on late failures."""
        result = FetchResult()
        params = {"what": what, "where": where, "max_days_old": max_days_old}

        for page in range(1, max_pages + 1):
            try:
                body = self.get_page_raw(country, page, params)
            except AdzunaAuthError:
                raise  # fatal: never hide bad credentials behind a partial result
            except AdzunaError as exc:
                if result.pages_fetched == 0:
                    raise
                result.warnings.append(
                    f"Stopped at page {page}: {exc}. Continuing with {len(result.postings)} postings already fetched."
                )
                break

            result.pages_fetched += 1
            if result.total_available is None and isinstance(body.get("count"), int):
                result.total_available = body["count"]

            items = body.get("results")
            if not isinstance(items, list):
                result.warnings.append(f"Page {page} had no 'results' list; stopping.")
                break
            if not items:
                break  # empty page: end of results (or an empty market)

            for item in items:
                try:
                    result.postings.append(_RawJob.model_validate(item).to_posting())
                except ValidationError:
                    result.invalid_skipped += 1

            if len(items) < self._per_page:
                break  # short page means we reached the end
            if result.total_available is not None and page * self._per_page >= result.total_available:
                break
            if page < max_pages:
                self._sleep(self._delay)

        if result.invalid_skipped:
            result.warnings.append(
                f"Skipped {result.invalid_skipped} malformed posting(s) from the API."
            )
        return result


def build_client() -> AdzunaClient:
    """Create a client from settings (separate function so tests can replace it)."""
    s = get_settings()
    s.require_adzuna()
    return AdzunaClient(
        s.adzuna_app_id,
        s.adzuna_app_key.get_secret_value(),
        timeout=s.http_timeout_seconds,
        results_per_page=s.adzuna_results_per_page,
        request_delay=s.adzuna_request_delay_seconds,
        max_retries=s.adzuna_max_retries,
    )


# ---------------------------------------------------------------------- tool
@tool(response_format="content_and_artifact")
def search_jobs(
    what: str,
    where: str,
    country: str,
    max_days_old: int = 30,
    max_pages: int = 4,
) -> Tuple[str, Dict[str, Any]]:
    """Search real job postings on Adzuna.

    Args:
        what: Job title or keywords, e.g. "data analyst".
        where: City, region or state, e.g. "Bangalore" or "Texas".
        country: Two-letter Adzuna country code, e.g. "in", "us", "gb".
        max_days_old: Only return postings newer than this many days.
        max_pages: Number of result pages to fetch (about 50 postings each).

    Returns a short summary for the model. The full postings travel separately
    as the tool artifact, so the model's context is not flooded.
    """
    country = (country or "").strip().lower()
    artifact: Dict[str, Any] = {"postings": [], "warnings": [], "error": None}

    if country not in SUPPORTED_COUNTRIES:
        msg = f"Unsupported country code {country!r}."
        artifact["error"] = msg
        return json.dumps({"ok": False, "error": msg}), artifact
    if not what.strip() or not where.strip():
        msg = "Both 'what' and 'where' are required."
        artifact["error"] = msg
        return json.dumps({"ok": False, "error": msg}), artifact

    try:
        result = build_client().search(
            what=what.strip(),
            where=where.strip(),
            country=country,
            max_days_old=max_days_old,
            max_pages=max(1, min(int(max_pages), 20)),
        )
    except (AdzunaError, ConfigError) as exc:
        artifact["error"] = str(exc)
        return json.dumps({"ok": False, "error": str(exc)}), artifact

    artifact["postings"] = [p.model_dump(mode="json") for p in result.postings]
    artifact["warnings"] = result.warnings
    artifact["total_available"] = result.total_available
    summary = {
        "ok": True,
        "postings_returned": len(result.postings),
        "total_available": result.total_available,
        "pages_fetched": result.pages_fetched,
        "warnings": result.warnings,
        "sample_titles": [p.title for p in result.postings[:5]],
    }
    return json.dumps(summary), artifact
