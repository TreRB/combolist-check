"""Severity scoring for a given email/domain exposure.

Severity tiers (per the Valtik combolist spec):
    CRITICAL — in >= 5 distinct source files AND at least one hit is fresh
    HIGH     — in 2-4 distinct source files, OR >=5 sources but none are fresh
    MEDIUM   — in exactly 1 source file
    NONE     — bloom positive but SQL miss (false positive), or no hit at all

"Fresh" is configurable per call (default: within last 90 days).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional


@dataclass(frozen=True)
class ExposureScore:
    severity: str       # CRITICAL / HIGH / MEDIUM / NONE
    hit_count: int
    distinct_sources: int
    unique_password_hashes: int
    first_seen: Optional[str]
    last_seen: Optional[str]
    recent_hit: bool
    remediation: str


def _severity(
    distinct_sources: int,
    recent_hit: bool,
) -> str:
    if distinct_sources >= 5 and recent_hit:
        return "CRITICAL"
    if distinct_sources >= 5:
        return "HIGH"
    if 2 <= distinct_sources <= 4:
        return "HIGH"
    if distinct_sources == 1:
        return "MEDIUM"
    return "NONE"


def _remediation(severity: str) -> str:
    mapping = {
        "CRITICAL": (
            "Force password rotation across all services, enable phishing-resistant MFA "
            "(FIDO2/Passkey) immediately, review account for unauthorized access in the "
            "past 90 days, and add this email to stricter auth monitoring."
        ),
        "HIGH": (
            "Rotate the password for this email everywhere it is reused, enable MFA, and "
            "audit recent logins for anomalies."
        ),
        "MEDIUM": (
            "Rotate the affected password and enable MFA. Assume at least one credential "
            "pair for this email is public."
        ),
        "NONE": "No action required based on local combolist corpus.",
    }
    return mapping[severity]


def score_from_rows(
    rows: Iterable[dict],
    freshness_days: int = 90,
) -> ExposureScore:
    """Build an ExposureScore from a list of dict-like row objects.

    Each row is expected to have:
        email, password_hash, source_file_id, ingested_at (ISO-8601 UTC)
    """
    rows_list = list(rows)
    hit_count = len(rows_list)
    distinct_sources = len({r["source_file_id"] for r in rows_list})
    unique_password_hashes = len({r["password_hash"] for r in rows_list})

    ingested_times: list[datetime] = []
    for r in rows_list:
        try:
            ingested_times.append(datetime.fromisoformat(r["ingested_at"]))
        except (ValueError, TypeError, KeyError):
            pass

    first_seen = min(ingested_times).isoformat() if ingested_times else None
    last_seen = max(ingested_times).isoformat() if ingested_times else None

    recent_hit = False
    if ingested_times:
        cutoff = datetime.now(tz=timezone.utc) - timedelta(days=freshness_days)
        recent_hit = any(t >= cutoff for t in ingested_times)

    severity = _severity(distinct_sources, recent_hit) if hit_count > 0 else "NONE"
    return ExposureScore(
        severity=severity,
        hit_count=hit_count,
        distinct_sources=distinct_sources,
        unique_password_hashes=unique_password_hashes,
        first_seen=first_seen,
        last_seen=last_seen,
        recent_hit=recent_hit,
        remediation=_remediation(severity),
    )
