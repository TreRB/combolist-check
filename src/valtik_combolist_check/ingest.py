"""Streaming combolist ingester.

Walks a directory, picks up `.txt`, `.csv`, `.tsv`, `.log`, optionally `.gz` /
`.zip` files, autodetects the delimiter from the first ~200 non-empty lines,
then streams the rest of the file into SQLite + the Bloom filter in batches.

Memory footprint is O(batch_size) per file, NOT O(file_size) — handles 50GB+
dumps without swapping.
"""

from __future__ import annotations

import gzip
import io
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from .formats import ParsedPair, detect_delimiter, parse_line
from .storage import (
    FileRecord,
    HitRow,
    Storage,
    compute_file_id,
    password_hash,
)

SUPPORTED_EXTS: tuple[str, ...] = (".txt", ".csv", ".tsv", ".log", ".gz", ".zip")
SAMPLE_LINES = 200
BATCH_SIZE = 5000


@dataclass
class IngestReport:
    files_seen: int = 0
    files_ingested: int = 0
    files_skipped_already: int = 0
    files_skipped_unparsable: int = 0
    total_pairs: int = 0


def _walk_files(root: Path) -> Iterator[Path]:
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            yield p


def _open_text(path: Path) -> Iterator[str]:
    """Yield decoded text lines from a file, transparently handling .gz and .zip."""
    suffix = path.suffix.lower()
    if suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line
    elif suffix == ".zip":
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                with zf.open(info, "r") as raw:
                    wrapper = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
                    for line in wrapper:
                        yield line
    else:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                yield line


def _sample_and_delimiter(path: Path) -> Optional[str]:
    sample: list[str] = []
    for line in _open_text(path):
        line = line.strip()
        if line:
            sample.append(line)
        if len(sample) >= SAMPLE_LINES:
            break
    return detect_delimiter(sample)


def _parsed_pairs(path: Path, delimiter: str) -> Iterator[ParsedPair]:
    for raw in _open_text(path):
        pair = parse_line(raw, delimiter)
        if pair is not None:
            yield pair


def ingest_file(path: Path, storage: Storage, report: IngestReport) -> None:
    report.files_seen += 1

    try:
        file_id = compute_file_id(path)
    except OSError:
        report.files_skipped_unparsable += 1
        return

    if storage.is_file_ingested(file_id):
        report.files_skipped_already += 1
        return

    delim = _sample_and_delimiter(path)
    if delim is None:
        report.files_skipped_unparsable += 1
        return

    # Stream + batch insert
    buffer: list[HitRow] = []
    line_count = 0
    for pair in _parsed_pairs(path, delim):
        domain = pair.email.rsplit("@", 1)[-1]
        storage.bloom_add(pair.email)
        buffer.append(
            HitRow(
                email=pair.email,
                domain=domain,
                password_hash=password_hash(pair.password),
                source_file_id=file_id,
                source_url=pair.source_url,
            )
        )
        line_count += 1
        if len(buffer) >= BATCH_SIZE:
            storage.insert_hits(buffer)
            buffer = []
    if buffer:
        storage.insert_hits(buffer)

    st = path.stat()
    storage.record_file(
        FileRecord(
            file_id=file_id,
            path=str(path.resolve()),
            size=st.st_size,
            mtime=st.st_mtime,
            line_count=line_count,
            ingested_at=datetime.now(tz=timezone.utc).isoformat(),
        )
    )
    report.files_ingested += 1
    report.total_pairs += line_count


def ingest_directory(root: Path, storage: Storage) -> IngestReport:
    report = IngestReport()
    for path in _walk_files(root):
        ingest_file(path, storage, report)
    return report
