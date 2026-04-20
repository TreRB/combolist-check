"""Query-layer tests (check_email / check_domain)."""

from __future__ import annotations

from pathlib import Path

from valtik_combolist_check.ingest import ingest_directory
from valtik_combolist_check.query import check_domain, check_email
from valtik_combolist_check.storage import open_storage


def test_email_in_all_three_lists_is_high(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        # user-000 exists in all 3 fixture files (different delimiters)
        result = check_email(s, "user-000@example.com")

    assert result.bloom_hit is True
    assert result.score.hit_count == 3
    assert result.score.distinct_sources == 3
    # 3 distinct sources → HIGH per canonical spec
    assert result.score.severity == "HIGH"


def test_email_in_two_lists_is_high(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        # Fixture layout: colon=0..99, semi=0..99, pipe=0..49.
        # user-075 is in colon + semi only → 2 distinct sources.
        result = check_email(s, "user-075@example.com")

    assert result.score.distinct_sources == 2
    assert result.score.severity == "HIGH"


def test_email_not_in_corpus(synth_dir: Path, storage_paths: tuple[str, str]) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        result = check_email(s, "definitely-not-there@nowhere.test")

    assert result.score.severity == "NONE"
    assert result.score.hit_count == 0


def test_email_check_is_case_insensitive(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        lower = check_email(s, "user-000@example.com")
        upper = check_email(s, "USER-000@EXAMPLE.COM")

    assert lower.score.hit_count == upper.score.hit_count > 0


def test_domain_check_aggregates_all_emails(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        result = check_domain(s, "example.com")

    assert result.email_count == 100  # 100 distinct emails across the corpus
    # Every email should have at least one hit
    for r in result.results:
        assert r.score.hit_count >= 1
        assert r.score.severity in {"MEDIUM", "HIGH", "CRITICAL"}


def test_domain_check_max_results(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        result = check_domain(s, "example.com", max_results=50)

    # max_results is applied at SQL level BEFORE grouping, so email_count <= 50
    assert result.email_count <= 50


def test_domain_check_unknown_domain(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        result = check_domain(s, "nothing-here.test")

    assert result.email_count == 0
    assert result.results == []
