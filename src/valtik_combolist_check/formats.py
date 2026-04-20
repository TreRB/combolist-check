"""Delimiter detection + per-line combolist parsing.

Real combolist dumps come in many shapes. This module autodetects the delimiter
for a file by sampling the first N lines and picking the one that produces the
highest ratio of valid email:password pairs.

Supported line shapes (after auto-detect):
    1. email:password           (most common)
    2. email;password           (semicolon)
    3. email|password           (pipe)
    4. email,password           (CSV-ish, rare but exists)
    5. URL:email:password       (stealer-ish dumps with source URL)
    6. email password           (whitespace; rare, but seen)

Lines that don't parse into a syntactically valid email + non-empty password
are skipped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

# Intentionally permissive but anchored — combolists are messy.
# We require: local@domain.tld, at least one dot in domain, TLD >= 2 chars.
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$"
)

DELIMITERS: tuple[str, ...] = (":", ";", "|", ",", "\t", " ")


@dataclass(frozen=True)
class ParsedPair:
    email: str      # lowercased
    password: str   # raw (caller is responsible for hashing before persistence)
    source_url: Optional[str] = None


def is_email(token: str) -> bool:
    if not token or len(token) > 320:  # RFC 5321 practical max
        return False
    return bool(EMAIL_RE.match(token))


def _try_parse_line(line: str, delimiter: str) -> Optional[ParsedPair]:
    """Try to parse a single line using the given delimiter. None on failure."""
    if not line:
        return None

    # Whitespace delimiter: split once on any run of whitespace
    if delimiter == " ":
        parts = line.split(None, 1)
    else:
        parts = line.split(delimiter)

    if len(parts) < 2:
        return None

    # Form 1: email <delim> password — first token is an email
    if is_email(parts[0]):
        password = delimiter.join(parts[1:]) if delimiter != " " else parts[1]
        password = password.strip()
        if not password:
            return None
        return ParsedPair(email=parts[0].strip().lower(), password=password)

    # Form 5: URL <delim> ... <delim> email <delim> password
    # URLs may themselves contain the delimiter (e.g. "https://foo.com" when
    # delimiter is ":"), so scan parts for the first email-shaped token and
    # treat everything before it as the URL, everything after as the password.
    for idx in range(1, len(parts)):
        if is_email(parts[idx]):
            if idx >= len(parts) - 1:
                return None  # email is the last token, no password
            url = delimiter.join(parts[:idx]).strip()
            password = delimiter.join(parts[idx + 1:]).strip()
            if not password:
                return None
            return ParsedPair(
                email=parts[idx].strip().lower(),
                password=password,
                source_url=url or None,
            )

    return None


def detect_delimiter(sample_lines: Iterable[str]) -> Optional[str]:
    """Pick the delimiter that parses the most lines successfully.

    Returns None if no delimiter gets >= 20% hit rate on the sample.
    """
    lines = [ln.rstrip("\r\n") for ln in sample_lines if ln.strip()]
    if not lines:
        return None

    best_delim: Optional[str] = None
    best_hits = 0
    for delim in DELIMITERS:
        hits = sum(1 for ln in lines if _try_parse_line(ln, delim) is not None)
        if hits > best_hits:
            best_hits = hits
            best_delim = delim

    if best_hits == 0:
        return None
    # Require the winner to parse at least 20% of the sample to avoid
    # accidentally picking e.g. "," because of commas in passwords.
    if best_hits / max(len(lines), 1) < 0.2:
        return None
    return best_delim


def parse_line(line: str, delimiter: str) -> Optional[ParsedPair]:
    """Public wrapper around _try_parse_line with line cleanup."""
    line = line.rstrip("\r\n").strip("\ufeff")  # also strip BOM if present
    if not line:
        return None
    return _try_parse_line(line, delimiter)
