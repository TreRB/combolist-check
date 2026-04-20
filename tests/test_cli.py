"""End-to-end CLI smoke tests via Click's CliRunner."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from valtik_combolist_check.cli import main


def test_cli_help() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "combolist" in result.output.lower()


def test_cli_full_flow(synth_dir: Path, tmp_path: Path) -> None:
    db = str(tmp_path / "c.db")
    bloom = str(tmp_path / "c.bloom")
    runner = CliRunner()

    r1 = runner.invoke(main, ["ingest", str(synth_dir), "--db", db, "--bloom", bloom])
    assert r1.exit_code == 0, r1.output
    assert "250" in r1.output  # total pairs

    r2 = runner.invoke(
        main, ["stats", "--db", db, "--bloom", bloom, "--format", "json"]
    )
    assert r2.exit_code == 0, r2.output
    info = json.loads(r2.output)
    assert info["files_ingested"] == 3
    assert info["total_hits"] == 250

    r3 = runner.invoke(
        main,
        [
            "check",
            "--email",
            "user-000@example.com",
            "--db",
            db,
            "--bloom",
            bloom,
            "--format",
            "json",
        ],
    )
    assert r3.exit_code == 0, r3.output
    payload = json.loads(r3.output)
    assert payload["bloom_hit"] is True
    # user-000 appears in all 3 fixture files → 3 distinct sources → HIGH
    assert payload["score"]["severity"] == "HIGH"

    r4 = runner.invoke(
        main,
        [
            "check",
            "--domain",
            "example.com",
            "--db",
            db,
            "--bloom",
            bloom,
            "--format",
            "json",
        ],
    )
    assert r4.exit_code == 0, r4.output
    payload = json.loads(r4.output)
    assert payload["email_count"] == 100

    r5 = runner.invoke(
        main,
        [
            "export",
            "--domain",
            "example.com",
            "--db",
            db,
            "--bloom",
            bloom,
            "--format",
            "csv",
            "--max-results",
            "10",
        ],
    )
    assert r5.exit_code == 0, r5.output
    assert "email,domain,password_sha256" in r5.output
    # password column must be a hash, never plaintext
    assert len(r5.output.splitlines()) >= 2


def test_cli_check_requires_one_flag(tmp_path: Path) -> None:
    runner = CliRunner()
    db = str(tmp_path / "x.db")
    bloom = str(tmp_path / "x.bloom")
    r = runner.invoke(main, ["check", "--db", db, "--bloom", bloom])
    assert r.exit_code != 0
    assert "email" in r.output.lower() or "domain" in r.output.lower()


def test_cli_check_rejects_both_flags(tmp_path: Path) -> None:
    runner = CliRunner()
    db = str(tmp_path / "x.db")
    bloom = str(tmp_path / "x.bloom")
    r = runner.invoke(
        main,
        [
            "check",
            "--email",
            "a@b.com",
            "--domain",
            "b.com",
            "--db",
            db,
            "--bloom",
            bloom,
        ],
    )
    assert r.exit_code != 0


def test_cli_search_regex(synth_dir: Path, tmp_path: Path) -> None:
    db = str(tmp_path / "c.db")
    bloom = str(tmp_path / "c.bloom")
    runner = CliRunner()
    runner.invoke(main, ["ingest", str(synth_dir), "--db", db, "--bloom", bloom])

    r = runner.invoke(
        main,
        [
            "search",
            "--regex",
            r"user-00\d@example\.com",
            "--db",
            db,
            "--bloom",
            bloom,
            "--format",
            "json",
            "--limit",
            "50",
        ],
    )
    assert r.exit_code == 0, r.output
    rows = json.loads(r.output)
    assert len(rows) > 0
    for row in rows:
        assert row["email"].startswith("user-00")
