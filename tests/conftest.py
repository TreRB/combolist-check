"""Shared pytest fixtures.

All combolist fixture files are made of SYNTHETIC emails (user-000@example.com,
etc.) paired with random hex strings for "passwords". Nothing is real.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Iterable

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "synthetic"


def _synth_email(i: int, domain: str = "example.com") -> str:
    return f"user-{i:03d}@{domain}"


def _synth_password() -> str:
    return secrets.token_hex(8)


def _write_combolist(
    path: Path, delimiter: str, count: int, domain: str = "example.com"
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for i in range(count):
            f.write(f"{_synth_email(i, domain)}{delimiter}{_synth_password()}\n")


@pytest.fixture
def synth_dir(tmp_path: Path) -> Path:
    """Produce a directory of three synthetic combolist files with different delimiters.

    We reuse email identity across files so we can test multi-source scoring —
    user-000@example.com appears in all three files.
    """
    root = tmp_path / "combos"
    _write_combolist(root / "list_colon.txt", ":", 100)
    _write_combolist(root / "list_semicolon.txt", ";", 100)
    _write_combolist(root / "list_pipe.txt", "|", 50)
    return root


@pytest.fixture
def storage_paths(tmp_path: Path) -> tuple[str, str]:
    return (
        str(tmp_path / "combolist.db"),
        str(tmp_path / "combolist.bloom"),
    )
