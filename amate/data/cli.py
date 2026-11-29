"""Usage:
  python -m amate.data.cli backfill --days 60            # fetch last 60 complete UTC days
  python -m amate.data.cli backfill --start 2025-01-01 --end 2025-03-31
  python -m amate.data.cli update                         # fill any missing day in the last 14 days
  python -m amate.data.cli check --days 30                # quality report; exit code 1 if any ERROR
Options: --symbols EURUSD XAUUSD BTCUSDT   --root data
Only complete UTC days are fetched (never today). Re-running is safe (idempotent)."""
from __future__ import annotations
import argparse, sys
from datetime import date, datetime, timedelta, timezone
from . import binance, dukascopy
from .instruments import INSTRUMENTS
from .quality import check_bars
from .store import day_path, read_day, stored_days, write_day


def _yesterday() -> date:
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


MAX_CONSECUTIVE_FAILURES = 3
LOOKBACK_DAYS = 14


def fetch_range(root: str, symbol: str, start: date, end: date, force: bool = False) -> tuple[int, int]:
    """Returns (days_written, days_failed). Stops early if the source keeps failing (likely throttling)."""
    inst = INSTRUMENTS[symbol]
    ok = failed = streak = 0
    for day in _days(start, end):
        if inst.calendar == "fx" and day.weekday() == 5:
            continue                                         # Saturday: forex market closed
        if day_path(root, symbol, day).exists() and not force:
            continue
        try:
            fetch = dukascopy.fetch_day if inst.source == "dukascopy" else binance.fetch_day
            bars = fetch(inst, day)
        except Exception as e:                               # one bad day must never kill the whole run
            print(f"FAIL {symbol} {day}: {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1
            streak += 1
            if streak >= MAX_CONSECUTIVE_FAILURES:
                print(f"ABORT {symbol}: {streak} days in a row failed; the source is probably throttling. "
                      f"Stopping this instrument. Re-run later; days already saved are kept.", file=sys.stderr)
                break
            continue
        streak = 0
        if bars:
            write_day(root, symbol, day, bars)
            ok += 1
            print(f"ok   {symbol} {day} {len(bars)} bars")
        else:
            print(f"none {symbol} {day} (no data published; normal for weekends/holidays/today)")
    return ok, failed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="amate.data.cli")
    p.add_argument("command", choices=["backfill", "update", "check"])
    p.add_argument("--symbols", nargs="+", default=list(INSTRUMENTS))
    p.add_argument("--root", default="data")
    p.add_argument("--days", type=int)
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    a = p.parse_args(argv)
    for s in a.symbols:
        if s not in INSTRUMENTS:
            p.error(f"unknown symbol {s}")
    end = min(a.end or _yesterday(), _yesterday())
    failed_total = 0

    if a.command in ("backfill", "update"):
        for s in a.symbols:
            if a.command == "update":
                # Look back 14 days every time: days already stored are skipped, days that failed
                # earlier (e.g. temporary HTTP 503 from the source) are retried and the gaps heal.
                start = end - timedelta(days=LOOKBACK_DAYS - 1)
            else:
                start = a.start or (end - timedelta(days=(a.days or 30) - 1))
            ok, failed = fetch_range(a.root, s, start, end)
            failed_total += failed
            print(f"{s}: {ok} day(s) written, {failed} failed")
        return 1 if failed_total else 0

    errors = 0                                               # check
    for s in a.symbols:
        days = stored_days(a.root, s)
        if a.days:
            days = [d for d in days if d >= end - timedelta(days=a.days - 1)]
        bars = [b for d in days for b in read_day(a.root, s, d)]
        rep = check_bars(bars, INSTRUMENTS[s])
        print(rep.summary())
        for i in [x for x in rep.issues if x.severity in ("ERROR", "WARN")][:25]:
            when = datetime.fromtimestamp(i.ts, timezone.utc).strftime("%Y-%m-%d %H:%M")
            print(f"  {i.severity} {i.code} {when}Z {i.detail}")
        errors += rep.count("ERROR")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
