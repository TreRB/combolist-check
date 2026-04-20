"""Unit tests for delimiter detection + per-line parsing."""

from __future__ import annotations

import pytest

from valtik_combolist_check.formats import (
    detect_delimiter,
    is_email,
    parse_line,
)


@pytest.mark.parametrize(
    "addr,expected",
    [
        ("user@example.com", True),
        ("user.name+tag@example.co.uk", True),
        ("USER@EXAMPLE.COM", True),
        ("no-at-sign", False),
        ("user@", False),
        ("@example.com", False),
        ("user@example", False),  # no TLD
        ("", False),
        ("a" * 400 + "@example.com", False),  # too long
    ],
)
def test_is_email(addr: str, expected: bool) -> None:
    assert is_email(addr) is expected


def test_detect_colon() -> None:
    lines = [f"user{i}@example.com:pw{i}" for i in range(20)]
    assert detect_delimiter(lines) == ":"


def test_detect_semicolon() -> None:
    lines = [f"user{i}@example.com;pw{i}" for i in range(20)]
    assert detect_delimiter(lines) == ";"


def test_detect_pipe() -> None:
    lines = [f"user{i}@example.com|pw{i}" for i in range(20)]
    assert detect_delimiter(lines) == "|"


def test_detect_comma() -> None:
    lines = [f"user{i}@example.com,pw{i}" for i in range(20)]
    assert detect_delimiter(lines) == ","


def test_detect_whitespace() -> None:
    lines = [f"user{i}@example.com pw{i}" for i in range(20)]
    assert detect_delimiter(lines) == " "


def test_detect_returns_none_on_garbage() -> None:
    lines = ["not an email, not a pair", "just words here", "???"]
    assert detect_delimiter(lines) is None


def test_parse_email_colon_password() -> None:
    pair = parse_line("alice@example.com:hunter2", ":")
    assert pair is not None
    assert pair.email == "alice@example.com"
    assert pair.password == "hunter2"
    assert pair.source_url is None


def test_parse_url_email_password() -> None:
    pair = parse_line("https://target.example.com:bob@example.com:s3cret", ":")
    assert pair is not None
    assert pair.email == "bob@example.com"
    assert pair.password == "s3cret"
    assert pair.source_url == "https://target.example.com"


def test_parse_password_with_delimiter() -> None:
    # password contains colons — must still recover correctly
    pair = parse_line("alice@example.com:p:a:s:s", ":")
    assert pair is not None
    assert pair.email == "alice@example.com"
    assert pair.password == "p:a:s:s"


def test_parse_skips_malformed_line() -> None:
    assert parse_line("", ":") is None
    assert parse_line("   ", ":") is None
    assert parse_line("garbage", ":") is None
    assert parse_line("no_at_sign:whatever", ":") is None


def test_parse_lowercases_email() -> None:
    pair = parse_line("Alice@Example.COM:pw", ":")
    assert pair is not None
    assert pair.email == "alice@example.com"


def test_parse_strips_bom_and_crlf() -> None:
    pair = parse_line("\ufeffalice@example.com:pw\r\n", ":")
    assert pair is not None
    assert pair.email == "alice@example.com"
    assert pair.password == "pw"
