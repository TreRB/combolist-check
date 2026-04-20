"""click-based CLI for valtik-combolist-check."""

from __future__ import annotations

import csv
import io
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from . import __version__
from .ingest import ingest_directory
from .query import DomainResult, EmailResult, check_domain, check_email
from .storage import DEFAULT_BLOOM, DEFAULT_DB, open_storage

console = Console()

# Shared flags ------------------------------------------------------------

_DB_OPT = click.option(
    "--db",
    "db_path",
    default=DEFAULT_DB,
    show_default=True,
    help="SQLite DB path.",
)
_BLOOM_OPT = click.option(
    "--bloom",
    "bloom_path",
    default=DEFAULT_BLOOM,
    show_default=True,
    help="Bloom filter path.",
)
_FORMAT_OPT = click.option(
    "--format",
    "out_format",
    type=click.Choice(["text", "json", "csv"]),
    default="text",
    show_default=True,
    help="Output format.",
)
_MAX_RESULTS_OPT = click.option(
    "--max-results",
    type=int,
    default=None,
    help="Cap number of results returned.",
)
_FRESHNESS_OPT = click.option(
    "--freshness-days",
    type=int,
    default=None,
    help="Only consider hits from lists ingested in the last N days.",
)


# -------------------------------------------------------------------------
@click.group(
    context_settings={"help_option_names": ["-h", "--help"]},
    invoke_without_command=True,
)
@click.version_option(__version__, prog_name="combolist-check")
@click.pass_context
def main(ctx: click.Context) -> None:
    """Check emails / domains against LOCAL combolist credential dumps.

    This tool does not ship combolist data. Users must supply their own and
    are responsible for legal compliance with possession of credential dumps.
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


# ---------------------------------------------------------------- ingest --
@main.command()
@click.argument("directory", type=click.Path(exists=True, path_type=Path))
@_DB_OPT
@_BLOOM_OPT
def ingest(directory: Path, db_path: str, bloom_path: str) -> None:
    """Ingest combolist files from DIRECTORY (recursively)."""
    with open_storage(db_path=db_path, bloom_path=bloom_path) as s:
        report = ingest_directory(directory, s)

    table = Table(title="Ingest complete", show_header=False)
    table.add_row("Files seen", str(report.files_seen))
    table.add_row("Files ingested", str(report.files_ingested))
    table.add_row("Files already ingested", str(report.files_skipped_already))
    table.add_row("Files unparsable", str(report.files_skipped_unparsable))
    table.add_row("Total email:password pairs", str(report.total_pairs))
    console.print(table)


# ------------------------------------------------------------------ check --
@main.command()
@click.option("--email", "email_arg", type=str, help="Check a single email.")
@click.option("--domain", "domain_arg", type=str, help="Check all @domain emails.")
@_DB_OPT
@_BLOOM_OPT
@_FORMAT_OPT
@_MAX_RESULTS_OPT
@_FRESHNESS_OPT
def check(
    email_arg: Optional[str],
    domain_arg: Optional[str],
    db_path: str,
    bloom_path: str,
    out_format: str,
    max_results: Optional[int],
    freshness_days: Optional[int],
) -> None:
    """Check an email or a domain against the corpus."""
    if not email_arg and not domain_arg:
        raise click.UsageError("Provide either --email or --domain.")
    if email_arg and domain_arg:
        raise click.UsageError("Provide only one of --email or --domain.")

    with open_storage(db_path=db_path, bloom_path=bloom_path) as s:
        if email_arg:
            result = check_email(s, email_arg, freshness_days=freshness_days)
            _render_email(result, out_format)
        else:
            assert domain_arg is not None
            result = check_domain(
                s,
                domain_arg,
                freshness_days=freshness_days,
                max_results=max_results,
            )
            _render_domain(result, out_format, max_results=max_results)


# ------------------------------------------------------------------ stats --
@main.command()
@_DB_OPT
@_BLOOM_OPT
@_FORMAT_OPT
def stats(db_path: str, bloom_path: str, out_format: str) -> None:
    """Show corpus stats (file count, hit count, unique emails)."""
    with open_storage(db_path=db_path, bloom_path=bloom_path) as s:
        info = s.stats()

    if out_format == "json":
        click.echo(json.dumps(info, indent=2))
        return
    if out_format == "csv":
        writer = csv.writer(sys.stdout)
        writer.writerow(info.keys())
        writer.writerow(info.values())
        return

    table = Table(title="Combolist corpus stats", show_header=False)
    for k, v in info.items():
        table.add_row(k.replace("_", " ").title(), str(v))
    console.print(table)


# ----------------------------------------------------------------- search --
@main.command()
@click.option("--regex", "pattern", required=True, help="Regex over email field.")
@click.option("--limit", type=int, default=100, show_default=True)
@_DB_OPT
@_BLOOM_OPT
@_FORMAT_OPT
def search(
    pattern: str,
    limit: int,
    db_path: str,
    bloom_path: str,
    out_format: str,
) -> None:
    """Search combolist contents by regex over the email field."""
    with open_storage(db_path=db_path, bloom_path=bloom_path) as s:
        raw = s.search_regex(pattern, limit=limit)
    rows = [{k: r[k] for k in r.keys()} for r in raw]

    if out_format == "json":
        click.echo(json.dumps(rows, indent=2, default=str))
        return
    if out_format == "csv":
        _csv_out(rows)
        return

    table = Table(title=f"Regex search: {pattern}")
    table.add_column("email")
    table.add_column("domain")
    table.add_column("source")
    table.add_column("ingested")
    for r in rows:
        table.add_row(r["email"], r["domain"], r["file_path"], r["ingested_at"])
    console.print(table)


# ------------------------------------------------------------------ export --
@main.command()
@click.option("--domain", "domain_arg", required=True, type=str)
@_DB_OPT
@_BLOOM_OPT
@click.option(
    "--format",
    "out_format",
    type=click.Choice(["json", "csv"]),
    default="csv",
    show_default=True,
)
@_MAX_RESULTS_OPT
@_FRESHNESS_OPT
def export(
    domain_arg: str,
    db_path: str,
    bloom_path: str,
    out_format: str,
    max_results: Optional[int],
    freshness_days: Optional[int],
) -> None:
    """Export all hits for a domain to stdout as CSV or JSON."""
    with open_storage(db_path=db_path, bloom_path=bloom_path) as s:
        result = check_domain(
            s,
            domain_arg,
            freshness_days=freshness_days,
            max_results=max_results,
        )

    # Flatten for export
    flat: list[dict] = []
    for em in result.results:
        for r in em.rows:
            flat.append(
                {
                    "email": r["email"],
                    "domain": r["domain"],
                    "password_sha256": r["password_hash"],
                    "source_file": r["file_path"],
                    "source_url": r.get("source_url"),
                    "ingested_at": r["ingested_at"],
                    "severity": em.score.severity,
                }
            )

    if out_format == "json":
        click.echo(json.dumps(flat, indent=2, default=str))
    else:
        _csv_out(flat)


# ---------------------------------------------------------------- helpers --
def _csv_out(rows: list[dict]) -> None:
    if not rows:
        return
    # Keep key order stable across rows
    fieldnames = list(rows[0].keys())
    writer = csv.DictWriter(sys.stdout, fieldnames=fieldnames)
    writer.writeheader()
    for r in rows:
        writer.writerow(r)


def _render_email(result: EmailResult, out_format: str) -> None:
    if out_format == "json":
        click.echo(
            json.dumps(
                {
                    "email": result.email,
                    "bloom_hit": result.bloom_hit,
                    "score": asdict(result.score),
                    "rows": result.rows,
                },
                indent=2,
                default=str,
            )
        )
        return
    if out_format == "csv":
        rows = [
            {
                "email": result.email,
                "severity": result.score.severity,
                "hit_count": result.score.hit_count,
                "distinct_sources": result.score.distinct_sources,
                "first_seen": result.score.first_seen,
                "last_seen": result.score.last_seen,
            }
        ]
        _csv_out(rows)
        return

    s = result.score
    sev_color = {
        "CRITICAL": "bold red",
        "HIGH": "bold magenta",
        "MEDIUM": "bold yellow",
        "NONE": "green",
    }.get(s.severity, "white")
    table = Table(title=f"Exposure for {result.email}", show_header=False)
    table.add_row("Severity", f"[{sev_color}]{s.severity}[/{sev_color}]")
    table.add_row("Bloom hit", str(result.bloom_hit))
    table.add_row("Hit count", str(s.hit_count))
    table.add_row("Distinct combolists", str(s.distinct_sources))
    table.add_row("Unique password hashes", str(s.unique_password_hashes))
    table.add_row("First seen", str(s.first_seen or "-"))
    table.add_row("Last seen", str(s.last_seen or "-"))
    table.add_row("Recent hit", str(s.recent_hit))
    table.add_row("Remediation", s.remediation)
    console.print(table)


def _render_domain(
    result: DomainResult,
    out_format: str,
    max_results: Optional[int],
) -> None:
    if out_format == "json":
        payload = {
            "domain": result.domain,
            "email_count": result.email_count,
            "results": [
                {
                    "email": r.email,
                    "score": asdict(r.score),
                    "rows": r.rows,
                }
                for r in result.results
            ],
        }
        click.echo(json.dumps(payload, indent=2, default=str))
        return
    if out_format == "csv":
        flat = [
            {
                "email": r.email,
                "severity": r.score.severity,
                "hit_count": r.score.hit_count,
                "distinct_sources": r.score.distinct_sources,
                "first_seen": r.score.first_seen,
                "last_seen": r.score.last_seen,
            }
            for r in result.results
        ]
        _csv_out(flat)
        return

    table = Table(title=f"Domain exposure: {result.domain} ({result.email_count} emails)")
    table.add_column("email")
    table.add_column("severity")
    table.add_column("hits")
    table.add_column("sources")
    table.add_column("last_seen")
    shown = result.results if max_results is None else result.results[:max_results]
    for r in shown:
        sev = r.score.severity
        sev_style = {
            "CRITICAL": "bold red",
            "HIGH": "bold magenta",
            "MEDIUM": "yellow",
            "NONE": "green",
        }.get(sev, "white")
        table.add_row(
            r.email,
            f"[{sev_style}]{sev}[/{sev_style}]",
            str(r.score.hit_count),
            str(r.score.distinct_sources),
            str(r.score.last_seen or "-"),
        )
    console.print(table)


if __name__ == "__main__":
    main()
