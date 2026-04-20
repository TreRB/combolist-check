"""Query the ingested corpus for a single email or all emails at a domain."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from .score import ExposureScore, score_from_rows
from .storage import Storage


@dataclass
class EmailResult:
    email: str
    bloom_hit: bool
    score: ExposureScore
    rows: list[dict]


@dataclass
class DomainResult:
    domain: str
    email_count: int
    results: list[EmailResult]


def _filter_by_freshness(rows: list, freshness_days: Optional[int]) -> list:
    if freshness_days is None:
        return list(rows)
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=freshness_days)
    out = []
    for r in rows:
        try:
            t = datetime.fromisoformat(r["ingested_at"])
            if t >= cutoff:
                out.append(r)
        except (ValueError, TypeError, KeyError):
            continue
    return out


def _row_to_dict(r) -> dict:
    # sqlite3.Row -> plain dict so we don't keep the cursor alive
    return {k: r[k] for k in r.keys()}


def check_email(
    storage: Storage,
    email: str,
    freshness_days: Optional[int] = None,
) -> EmailResult:
    email_lower = email.strip().lower()
    bloom_hit = storage.bloom_contains(email_lower)

    if not bloom_hit:
        empty = score_from_rows([])
        return EmailResult(email=email_lower, bloom_hit=False, score=empty, rows=[])

    raw_rows = storage.hits_for_email(email_lower)
    dict_rows = [_row_to_dict(r) for r in raw_rows]
    dict_rows = _filter_by_freshness(dict_rows, freshness_days)
    score = score_from_rows(dict_rows, freshness_days=freshness_days or 90)
    return EmailResult(email=email_lower, bloom_hit=True, score=score, rows=dict_rows)


def check_domain(
    storage: Storage,
    domain: str,
    freshness_days: Optional[int] = None,
    max_results: Optional[int] = None,
) -> DomainResult:
    domain_lower = domain.strip().lower().lstrip("@")
    raw_rows = storage.hits_for_domain(domain_lower, limit=max_results)
    dict_rows = [_row_to_dict(r) for r in raw_rows]
    dict_rows = _filter_by_freshness(dict_rows, freshness_days)

    # Group by email
    by_email: dict[str, list[dict]] = {}
    for r in dict_rows:
        by_email.setdefault(r["email"], []).append(r)

    results: list[EmailResult] = []
    for em, rs in sorted(by_email.items()):
        results.append(
            EmailResult(
                email=em,
                bloom_hit=True,
                score=score_from_rows(rs, freshness_days=freshness_days or 90),
                rows=rs,
            )
        )

    return DomainResult(
        domain=domain_lower,
        email_count=len(results),
        results=results,
    )
