# valtik-combolist-check

Check whether an email or a domain appears in locally-held combolist credential-stuffing dumps.

Combolists are pre-curated `email:password` pairs that attackers use for credential-stuffing
attacks. They differ from raw breach dumps because they have been normalised, deduped, and
combined from multiple sources. HIBP offers k-anonymity for password checks, but does not
expose combolist-specific detection. Flare and BreachSense publish research on combolists,
but no open-source tooling. This fills that gap for pentesters and blue teams who already
have legally-obtained combolist data (paid subscriptions, incident-response work, etc.) and
need to triage exposure fast.

## IMPORTANT DISCLAIMER

This tool does **NOT** ship with combolist data. It never will. You must supply your own
files, and **you are solely responsible for legal compliance** with the possession and use
of credential-dump material in your jurisdiction. Passwords are stored only as SHA-256
digests. Plaintext passwords are never persisted.

## Install

```bash
pip install valtik-combolist-check
```

Or from source:

```bash
git clone https://github.com/TreRB/combolist-check
cd combolist-check
pip install -e ".[dev]"
```

Python 3.10+ is required.

## Usage

```text
combolist-check ingest <dir>           Ingest combolist files (recursive)
combolist-check check --email <e>      Check a single email
combolist-check check --domain <d>     Check every @domain email
combolist-check stats                  Corpus stats
combolist-check search --regex <p>     Regex over email field
combolist-check export --domain <d>    Export hits as CSV or JSON
```

Flags:

| Flag                | Default            | Description                                       |
| ------------------- | ------------------ | ------------------------------------------------- |
| `--db`              | `./combolist.db`   | SQLite database path                              |
| `--bloom`           | `./combolist.bloom`| Persistent Bloom filter path                      |
| `--format`          | `text`             | Output format: `text`, `json`, `csv`              |
| `--max-results`     | (none)             | Cap result rows                                   |
| `--freshness-days`  | (none)             | Only count hits ingested in the last N days       |

### Typical flow

```bash
# Ingest every .txt / .csv / .tsv / .gz / .zip under the directory
combolist-check ingest /data/combolists/

# Quick check for a single address
combolist-check check --email ops@targetcorp.com

# Check an entire domain
combolist-check check --domain targetcorp.com --format json

# Export hits to feed into a report
combolist-check export --domain targetcorp.com --format csv > hits.csv
```

## Supported combolist line formats

Delimiter is auto-detected per file (200-line sample). Supported shapes:

1. `email:password`
2. `email;password`
3. `email|password`
4. `email,password`
5. `URL:email:password` (stealer-log style with a source URL prefix)
6. `email password` (whitespace)

Lines that do not match `local@domain.tld` are silently skipped. Files inside `.zip` or
`.gz` archives are streamed transparently.

## Architecture

- **Bloom filter** (`pybloom-live` ScalableBloomFilter, 1% false-positive rate) for O(1)
  "have we ever seen this email?" lookups. Persisted to disk as `*.bloom`.
- **SQLite** index with `email`, `domain`, `password_hash`, `source_file_id`,
  `source_url`, `ingested_at`. WAL-mode, batched inserts of 5 000 rows.
- **Streaming parser**: never loads full files into memory. Handles 50 GB+ dumps.
- **SHA-256 only** for passwords. Plaintext is read from disk, hashed, and immediately
  discarded.

## Severity scoring

| Severity | Condition                                                          |
| -------- | ------------------------------------------------------------------ |
| CRITICAL | Email appears in >= 5 distinct combolists, or >= 3 and fresh (<=90d) |
| HIGH     | Email appears in 2-4 distinct combolists                           |
| MEDIUM   | Email appears in exactly 1 combolist                               |
| NONE     | No hit, or Bloom false positive with no SQL match                  |

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
```

All tests use synthetic fixture data (made-up emails, random hex "passwords"). No real
credentials are ever touched.

## License

MIT (C) 2026 Valtik Studios LLC. See `LICENSE`.
