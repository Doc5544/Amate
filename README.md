# AMATE: Phase 0/1 foundation

Paper-mode foundation for the forex, gold and crypto scalping ecosystem (EURUSD, XAUUSD, BTCUSDT). No broker connectivity, no strategies yet.

## What exists
- `amate/risk/sizing.py` - Decimal position sizing from real instrument specs, costs included
- `amate/risk/limits.py` - fail-closed account limits (daily/weekly/drawdown/exposure/streak/stale data)
- `amate/risk/approval.py` - HMAC-signed, expiring approvals; execution must verify before any order
- `amate/messages.py` - validated agent message contract
- `amate/queue.py` - Postgres job queue (SKIP LOCKED, backoff, dead-letter, stuck recovery)
- `amate/audit.py` - hash-chained audit log
- `amate/watchdog.py` - independent heartbeat watchdog; halts new entries
- `amate/api.py` - health/status/kill switch (bearer token)
- `sql/001_foundation.sql`, `deploy/` - schema, systemd units, backup

## Tested vs untested
- **Tested (107 unit/property/fuzz tests, stdlib only):** sizing, limits, approvals, messages, audit chain, watchdog logic, config, data parsing, storage, quality checks, CLI.
- **Not yet run:** `queue.py`, `api.py`, `watchdog.run`, SQL. They need PostgreSQL, psycopg and FastAPI,
  which were unavailable where this was written. First task on the server: apply the SQL and add integration tests.

## Run tests
    python3 -m unittest discover -s tests

## Deploy (Ubuntu VM)
    sudo apt install postgresql python3-venv
    sudo useradd -r -m amate; sudo mkdir /opt/amate   # copy repo here
    python3 -m venv /opt/amate/venv && /opt/amate/venv/bin/pip install -r requirements.txt
    cp .env.example .env && chmod 600 .env            # fill in secrets
    psql "$AMATE_DATABASE_URL" -f sql/001_foundation.sql -f sql/002_seed_instruments.sql
    sudo cp deploy/systemd/*.service /etc/systemd/system/
    sudo systemctl enable --now amate-api amate-watchdog

Keep the API on 127.0.0.1 and put a TLS reverse proxy in front of it.

## Phase 1 exit criteria (not yet met)
1. Services survive reboot and `kill -9` with state intact.
2. Queue integration tests pass on real PostgreSQL.
3. Backup restore tested.
4. Resource benchmark recorded on the target VM.

## Phase 2 additions
- `amate/data/` - Dukascopy (EURUSD, XAUUSD) and Binance (BTCUSDT) loaders, 1-minute bar storage, quality checks, CLI
- `.github/workflows/` - automation (daily data update, automatic tests)
- Tests: 55 unit tests, all offline. Real downloads are untested until the first run on your side.

## Status and honesty notes
- See `docs/AUDIT.md` for the code audit: what was found, fixed, and what is still unverified.
- `deploy/` (systemd units, backup script) is not used while running on GitHub only; it is for a future server.
- The kill switch currently only sets a flag in the database. Nothing enforces it yet, because the execution
  agent does not exist. Do not rely on it for protection until Phase 6.
- Nothing here trades. There is no broker connection.
