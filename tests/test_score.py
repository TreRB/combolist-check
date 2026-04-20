"""Tests for severity classification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from valtik_combolist_check.score import score_from_rows


def _row(source_id: str, password_hash: str = "h", ingested_at: str | None = None) -> dict:
    if ingested_at is None:
        ingested_at = datetime.now(tz=timezone.utc).isoformat()
    return {
        "email": "test@example.com",
        "source_file_id": source_id,
        "password_hash": password_hash,
        "ingested_at": ingested_at,
    }


def test_none_on_empty() -> None:
    score = score_from_rows([])
    assert score.severity == "NONE"
    assert score.hit_count == 0
    assert score.distinct_sources == 0


def test_medium_on_single_source() -> None:
    score = score_from_rows([_row("f1"), _row("f1", "h2")])
    assert score.severity == "MEDIUM"
    assert score.distinct_sources == 1
    assert score.hit_count == 2
    assert score.unique_password_hashes == 2


def test_high_on_two_sources() -> None:
    score = score_from_rows([_row("f1"), _row("f2")])
    assert score.severity == "HIGH"
    assert score.distinct_sources == 2


def test_high_on_four_sources() -> None:
    rows = [_row(f"f{i}") for i in range(4)]
    score = score_from_rows(rows)
    assert score.severity == "HIGH"


def test_critical_on_five_sources_recent() -> None:
    rows = [_row(f"f{i}") for i in range(5)]  # default ingested_at = now
    score = score_from_rows(rows, freshness_days=90)
    assert score.severity == "CRITICAL"
    assert score.recent_hit is True


def test_high_on_five_sources_stale() -> None:
    old = (datetime.now(tz=timezone.utc) - timedelta(days=365)).isoformat()
    rows = [_row(f"f{i}", ingested_at=old) for i in range(5)]
    score = score_from_rows(rows, freshness_days=90)
    # >=5 sources but none recent → HIGH, not CRITICAL
    assert score.severity == "HIGH"
    assert score.recent_hit is False


def test_high_on_three_sources_even_when_fresh() -> None:
    rows = [_row(f"f{i}") for i in range(3)]
    score = score_from_rows(rows, freshness_days=90)
    # 2-4 sources is always HIGH under the canonical spec
    assert score.severity == "HIGH"


def test_remediation_string_differs_by_tier() -> None:
    s_crit = score_from_rows([_row(f"f{i}") for i in range(5)])
    s_high = score_from_rows([_row("f1"), _row("f2")])
    s_med = score_from_rows([_row("f1")])
    s_none = score_from_rows([])

    texts = {s_crit.remediation, s_high.remediation, s_med.remediation, s_none.remediation}
    assert len(texts) == 4  # all four are distinct
