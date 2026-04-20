"""Persistent storage: SQLite for hits + ScalableBloomFilter for fast existence checks.

The bloom filter answers "have we ever seen this email?" in O(1), false-positive
rate <= 1%. On a bloom hit we go to SQLite for the actual per-email row(s).

SQLite schema:
    files(file_id TEXT PRIMARY KEY, path TEXT, size INT, mtime REAL,
          line_count INT, ingested_at TEXT)
    hits (id INTEGER PRIMARY KEY, email TEXT, domain TEXT,
          password_hash TEXT, source_file_id TEXT, source_url TEXT,
          FOREIGN KEY(source_file_id) REFERENCES files(file_id))
    INDEX hits_email_idx on hits(email)
    INDEX hits_domain_idx on hits(domain)

Passwords are stored as sha256 hex digests only — never plaintext. This tool
is not, and must not become, a mechanism for redistributing credential dumps.
"""

from __future__ import annotations

import hashlib
import os
import pickle
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

from pybloom_live import ScalableBloomFilter

DEFAULT_DB = "combolist.db"
DEFAULT_BLOOM = "combolist.bloom"
BLOOM_INITIAL_CAPACITY = 100_000
BLOOM_ERROR_RATE = 0.01  # <= 1% false-positive rate (scales as more items added)


@dataclass(frozen=True)
class FileRecord:
    file_id: str
    path: str
    size: int
    mtime: float
    line_count: int
    ingested_at: str


@dataclass(frozen=True)
class HitRow:
    email: str
    domain: str
    password_hash: str
    source_file_id: str
    source_url: Optional[str]


def password_hash(password: str) -> str:
    """SHA-256 of the UTF-8 encoded password. We never persist plaintext."""
    return hashlib.sha256(password.encode("utf-8", errors="replace")).hexdigest()


def compute_file_id(path: Path) -> str:
    """Stable identifier for an ingested file: sha256(abspath | size | mtime)."""
    st = path.stat()
    key = f"{path.resolve()}|{st.st_size}|{st.st_mtime}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Storage:
    """Bundle of SQLite connection + persistent bloom filter.

    Use as a context manager to guarantee commit + bloom flush on exit.
    """

    def __init__(self, db_path: str = DEFAULT_DB, bloom_path: str = DEFAULT_BLOOM) -> None:
        self.db_path = db_path
        self.bloom_path = bloom_path
        self._conn: Optional[sqlite3.Connection] = None
        self._bloom: Optional[ScalableBloomFilter] = None

    # ------------------------------------------------------------------ setup
    def open(self) -> None:
        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()
        self._bloom = self._load_bloom()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.commit()
            self._conn.close()
            self._conn = None
        if self._bloom is not None:
            self._save_bloom()

    def __enter__(self) -> "Storage":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------ bloom
    def _load_bloom(self) -> ScalableBloomFilter:
        if os.path.exists(self.bloom_path) and os.path.getsize(self.bloom_path) > 0:
            with open(self.bloom_path, "rb") as f:
                return pickle.load(f)
        return ScalableBloomFilter(
            initial_capacity=BLOOM_INITIAL_CAPACITY,
            error_rate=BLOOM_ERROR_RATE,
            mode=ScalableBloomFilter.LARGE_SET_GROWTH,
        )

    def _save_bloom(self) -> None:
        assert self._bloom is not None
        tmp = f"{self.bloom_path}.tmp"
        with open(tmp, "wb") as f:
            pickle.dump(self._bloom, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, self.bloom_path)

    def bloom_contains(self, email: str) -> bool:
        assert self._bloom is not None
        return email.lower() in self._bloom

    def bloom_add(self, email: str) -> None:
        assert self._bloom is not None
        self._bloom.add(email.lower())

    # ---------------------------------------------------------------- schema
    def _init_schema(self) -> None:
        assert self._conn is not None
        c = self._conn.cursor()
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                file_id TEXT PRIMARY KEY,
                path TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime REAL NOT NULL,
                line_count INTEGER NOT NULL DEFAULT 0,
                ingested_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS hits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                domain TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                source_file_id TEXT NOT NULL,
                source_url TEXT,
                FOREIGN KEY (source_file_id) REFERENCES files(file_id)
            );
            CREATE INDEX IF NOT EXISTS hits_email_idx ON hits(email);
            CREATE INDEX IF NOT EXISTS hits_domain_idx ON hits(domain);
            """
        )
        self._conn.commit()

    # --------------------------------------------------------------- files
    def is_file_ingested(self, file_id: str) -> bool:
        assert self._conn is not None
        row = self._conn.execute(
            "SELECT 1 FROM files WHERE file_id = ?", (file_id,)
        ).fetchone()
        return row is not None

    def record_file(self, rec: FileRecord) -> None:
        assert self._conn is not None
        self._conn.execute(
            "INSERT OR REPLACE INTO files "
            "(file_id, path, size, mtime, line_count, ingested_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (rec.file_id, rec.path, rec.size, rec.mtime, rec.line_count, rec.ingested_at),
        )
        self._conn.commit()

    # ---------------------------------------------------------------- hits
    def insert_hits(self, rows: Iterable[HitRow], batch: int = 5000) -> int:
        """Bulk insert hit rows. Returns number inserted."""
        assert self._conn is not None
        buf: list[tuple] = []
        total = 0
        for r in rows:
            buf.append(
                (r.email, r.domain, r.password_hash, r.source_file_id, r.source_url)
            )
            if len(buf) >= batch:
                total += self._flush_hits(buf)
                buf = []
        if buf:
            total += self._flush_hits(buf)
        return total

    def _flush_hits(self, rows: list[tuple]) -> int:
        assert self._conn is not None
        self._conn.executemany(
            "INSERT INTO hits (email, domain, password_hash, source_file_id, source_url) "
            "VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        self._conn.commit()
        return len(rows)

    # --------------------------------------------------------------- queries
    def hits_for_email(self, email: str) -> list[sqlite3.Row]:
        assert self._conn is not None
        self._conn.row_factory = sqlite3.Row
        cur = self._conn.execute(
            "SELECT h.*, f.path AS file_path, f.ingested_at "
            "FROM hits h JOIN files f ON h.source_file_id = f.file_id "
            "WHERE h.email = ?",
            (email.lower(),),
        )
        return cur.fetchall()

    def hits_for_domain(
        self, domain: str, limit: Optional[int] = None
    ) -> list[sqlite3.Row]:
        assert self._conn is not None
        self._conn.row_factory = sqlite3.Row
        sql = (
            "SELECT h.*, f.path AS file_path, f.ingested_at "
            "FROM hits h JOIN files f ON h.source_file_id = f.file_id "
            "WHERE h.domain = ?"
        )
        args: tuple = (domain.lower(),)
        if limit is not None:
            sql += " LIMIT ?"
            args = (*args, limit)
        cur = self._conn.execute(sql, args)
        return cur.fetchall()

    def search_regex(self, pattern: str, limit: int = 100) -> list[sqlite3.Row]:
        """Regex over the email column. SQLite REGEXP needs a UDF, so we do it in Python."""
        import re as _re
        assert self._conn is not None
        self._conn.row_factory = sqlite3.Row
        rx = _re.compile(pattern)
        out: list[sqlite3.Row] = []
        cur = self._conn.execute(
            "SELECT h.*, f.path AS file_path, f.ingested_at "
            "FROM hits h JOIN files f ON h.source_file_id = f.file_id"
        )
        for row in cur:
            if rx.search(row["email"]):
                out.append(row)
                if len(out) >= limit:
                    break
        return out

    def stats(self) -> dict:
        assert self._conn is not None
        c = self._conn.cursor()
        file_count = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        hit_count = c.execute("SELECT COUNT(*) FROM hits").fetchone()[0]
        unique_emails = c.execute(
            "SELECT COUNT(DISTINCT email) FROM hits"
        ).fetchone()[0]
        unique_domains = c.execute(
            "SELECT COUNT(DISTINCT domain) FROM hits"
        ).fetchone()[0]
        return {
            "files_ingested": file_count,
            "total_hits": hit_count,
            "unique_emails": unique_emails,
            "unique_domains": unique_domains,
        }


@contextmanager
def open_storage(
    db_path: str = DEFAULT_DB, bloom_path: str = DEFAULT_BLOOM
) -> Iterator[Storage]:
    s = Storage(db_path=db_path, bloom_path=bloom_path)
    try:
        s.open()
        yield s
    finally:
        s.close()
