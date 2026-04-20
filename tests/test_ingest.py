"""Ingest + storage integration tests against synthetic fixtures."""

from __future__ import annotations

from pathlib import Path

from valtik_combolist_check.ingest import ingest_directory
from valtik_combolist_check.storage import open_storage


def test_ingest_all_three_fixtures(synth_dir: Path, storage_paths: tuple[str, str]) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        report = ingest_directory(synth_dir, s)

    assert report.files_seen == 3
    assert report.files_ingested == 3
    assert report.files_skipped_already == 0
    assert report.files_skipped_unparsable == 0
    assert report.total_pairs == 250  # 100 + 100 + 50


def test_ingest_is_idempotent(synth_dir: Path, storage_paths: tuple[str, str]) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        r1 = ingest_directory(synth_dir, s)
    with open_storage(db_path=db, bloom_path=bloom) as s:
        r2 = ingest_directory(synth_dir, s)

    assert r1.files_ingested == 3
    assert r2.files_ingested == 0
    assert r2.files_skipped_already == 3


def test_stats_reflects_ingest(synth_dir: Path, storage_paths: tuple[str, str]) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)
        info = s.stats()

    assert info["files_ingested"] == 3
    assert info["total_hits"] == 250
    # user-000..user-099 share across files; unique emails across all 3 files
    # = 100 (colon 0..99) ∪ 100 (semi 0..99) ∪ 50 (pipe 0..49) = 100
    assert info["unique_emails"] == 100
    assert info["unique_domains"] == 1


def test_bloom_false_positive_rate_is_bounded(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)

        # Probe 1000 emails that were NEVER inserted
        false_positives = 0
        trials = 1000
        for i in range(trials):
            probe = f"absent-{i:05d}@nowhere.test"
            if s.bloom_contains(probe):
                false_positives += 1

    # Our configured error rate is 0.01, so on 1000 probes we expect < ~30 FPs
    # (well within the bound for a ScalableBloomFilter).
    assert false_positives < 30, f"too many false positives: {false_positives}"


def test_persistence_across_sessions(
    synth_dir: Path, storage_paths: tuple[str, str]
) -> None:
    db, bloom = storage_paths
    with open_storage(db_path=db, bloom_path=bloom) as s:
        ingest_directory(synth_dir, s)

    # Reopen and confirm bloom + DB survived the round-trip.
    with open_storage(db_path=db, bloom_path=bloom) as s:
        info = s.stats()
        assert info["total_hits"] == 250
        assert s.bloom_contains("user-000@example.com") is True


def test_skips_file_with_no_valid_lines(tmp_path: Path, storage_paths: tuple[str, str]) -> None:
    db, bloom = storage_paths
    garbage = tmp_path / "garbage.txt"
    garbage.write_text("this is not a combolist\njust prose\nmore prose\n")

    with open_storage(db_path=db, bloom_path=bloom) as s:
        report = ingest_directory(garbage.parent, s)

    assert report.files_seen == 1
    assert report.files_ingested == 0
    assert report.files_skipped_unparsable == 1
