"""Usage:
  python -m amate.data.cli backfill --days 60            # fetch the last 60 complete UTC days (newest first)
  python -m amate.data.cli backfill --days 60 --budget-minutes 0   # on your own computer: no time limit
  python -m amate.data.cli backfill --start 2025-01-01 --end 2025-03-31
  python -m amate.data.cli update                         # re-check the last 14 days and fill anything missing
  python -m amate.data.cli check --days 30                # quality report; exit code 1 if any ERROR
Options: --symbols EURUSD XAUUSD BTCUSDT   --root data
Only complete UTC days are fetched (never today). Re-running is safe (idempotent).

Partial days: if the source fails for some hours, the day is saved with the hours it has and a small
'<day>.missing' file lists the rest. Later runs fetch only those hours. Exit code 1 only when problems
older than 3 days remain, so a flaky source does not turn every run red."""
from __future__ import annotations
import argparse, sys, time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from . import binance, dukascopy
from .instruments import INSTRUMENTS
from .quality import check_bars
from .store import day_path, read_day, read_missing, stored_days, write_day

MAX_CONSECUTIVE_BAD_DAYS = 3
LOOKBACK_DAYS = 14
STALE_PROBLEM_DAYS = 3
COOLDOWN_SECONDS = 60.0
DEFAULT_BUDGET_MINUTES = 30.0


@dataclass
class RangeResult:
    ok: int = 0                       # days now complete
    incomplete: int = 0               # days saved with some hours still missing
    failed: int = 0                   # days where nothing could be saved
    problem_days: list = field(default_factory=list)


def _yesterday() -> date:
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def _days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def _needs_work(root, symbol, inst, day, force=False) -> bool:
    if inst.calendar == "fx" and day.weekday() == 5:
        return False                                         # Saturday: forex market closed
    if force or not day_path(root, symbol, day).exists():
        return True
    if inst.source == "dukascopy":
        expected = dukascopy.expected_hours(day, inst.calendar)
        return any(h in expected for h in read_missing(root, symbol, day))
    return False


def fetch_range(root: str, symbol: str, start: date, end: date, force: bool = False,
                sleep=time.sleep, cooldown: float = COOLDOWN_SECONDS, delay: float | None = None,
                budget_seconds: float | None = None, clock=time.monotonic) -> RangeResult:
    """Newest day first. Stops early if the source keeps failing (probably throttling) or the time budget is used up."""
    inst = INSTRUMENTS[symbol]
    res = RangeResult()
    days = [d for d in reversed(list(_days(start, end)))]
    bad_streak = 0
    t0 = clock()
    for idx, day in enumerate(days):
        if inst.calendar == "fx" and day.weekday() == 5:
            continue
        exists = day_path(root, symbol, day).exists()
        raw_missing = read_missing(root, symbol, day) if exists else []
        if inst.source == "dukascopy":
            expected = dukascopy.expected_hours(day, inst.calendar)
            pending = [h for h in raw_missing if h in expected]
            if exists and raw_missing and not pending and not force:
                write_day(root, symbol, day, read_day(root, symbol, day), missing_hours=[])   # only closed-market hours were listed
                res.ok += 1
                continue
        else:
            pending = []
        if exists and not pending and not force:
            continue
        if budget_seconds is not None and clock() - t0 > budget_seconds:
            print(f"TIME BUDGET reached for {symbol} ({budget_seconds / 60:.0f} min). Remaining days are left for the next run.",
                  file=sys.stderr)
            for d in days[idx:]:
                if _needs_work(root, symbol, inst, d, force):
                    res.problem_days.append(d)
            break
        try:
            if inst.source == "dukascopy":
                hours = pending if (exists and pending and not force) else expected
                kw = {} if delay is None else {"delay": delay}
                got = dukascopy.fetch_hours(inst, day, hours, **kw)
                existing = read_day(root, symbol, day) if (exists and pending and not force) else []
                bars, missing, stopped = existing + got.bars, got.missing, got.stopped
                err = got.error
            else:
                bars, missing, stopped, err = binance.fetch_day(inst, day), [], False, ""
        except Exception as e:                               # one bad day must never kill the whole run
            print(f"FAIL {symbol} {day}: {type(e).__name__}: {e}", file=sys.stderr)
            res.failed += 1
            res.problem_days.append(day)
            bad_streak += 1
            stopped = True
            bars = missing = None
        else:
            if not bars and not missing:
                print(f"none {symbol} {day} (no data published; normal for weekends/holidays/today)")
                continue
            write_day(root, symbol, day, bars, missing_hours=missing)
            if missing:
                res.incomplete += 1
                res.problem_days.append(day)
                print(f"part {symbol} {day} {len(bars)} bars, hours still missing: {missing} ({err})", file=sys.stderr)
            else:
                res.ok += 1
                print(f"ok   {symbol} {day} {len(bars)} bars")
            bad_streak = bad_streak + 1 if stopped else 0
        if bad_streak >= MAX_CONSECUTIVE_BAD_DAYS:
            print(f"ABORT {symbol}: {bad_streak} days in a row failed or were cut short; the source is probably "
                  f"throttling. Stopping this instrument. Re-run later; saved data is kept.", file=sys.stderr)
            for d in days[idx + 1:]:
                if _needs_work(root, symbol, inst, d, force):
                    res.problem_days.append(d)
            break
        if stopped and cooldown:
            sleep(cooldown)                                  # give a throttling server time to recover
    return res


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="amate.data.cli")
    p.add_argument("command", choices=["backfill", "update", "check"])
    p.add_argument("--symbols", nargs="+", default=list(INSTRUMENTS))
    p.add_argument("--root", default="data")
    p.add_argument("--days", type=int)
    p.add_argument("--start", type=date.fromisoformat)
    p.add_argument("--end", type=date.fromisoformat)
    p.add_argument("--budget-minutes", type=float, default=DEFAULT_BUDGET_MINUTES,
                   help="time limit per instrument (0 = unlimited, e.g. when running on your own computer)")
    a = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)          # show progress live; survive a cancelled run
    for s in a.symbols:
        if s not in INSTRUMENTS:
            p.error(f"unknown symbol {s}")
    end = min(a.end or _yesterday(), _yesterday())
    stale_problems = 0
    a.symbols = sorted(a.symbols, key=lambda x: INSTRUMENTS[x].source != "binance")    # fast, reliable source first
    budget = a.budget_minutes * 60 if a.budget_minutes and a.budget_minutes > 0 else None

    if a.command in ("backfill", "update"):
        for s in a.symbols:
            if a.command == "update":
                # Look back 14 days every time: complete days are skipped, days that failed or are partial
                # are retried, so temporary source errors (e.g. HTTP 503) heal on a later run.
                start = end - timedelta(days=LOOKBACK_DAYS - 1)
            else:
                start = a.start or (end - timedelta(days=(a.days or 30) - 1))
            r = fetch_range(a.root, s, start, end, budget_seconds=budget)
            cutoff = _yesterday() - timedelta(days=STALE_PROBLEM_DAYS)      # measured from today, not from --end
            old = sorted(d for d in set(r.problem_days) if d <= cutoff)
            stale_problems += len(old)
            print(f"{s}: {r.ok} day(s) complete, {r.incomplete} incomplete, {r.failed} failed; "
                  f"{len(set(r.problem_days))} day(s) still need work"
                  + (f" (older than {STALE_PROBLEM_DAYS} days: {[str(d) for d in old][:8]})" if old else ""))
        return 1 if stale_problems else 0

    errors = 0                                               # check
    for s in a.symbols:
        days = stored_days(a.root, s)
        if a.days:
            days = [d for d in days if d >= end - timedelta(days=a.days - 1)]
        bars = [b for d in days for b in read_day(a.root, s, d)]
        rep = check_bars(bars, INSTRUMENTS[s])
        partial = [str(d) for d in days if read_missing(a.root, s, d)]
        print(rep.summary() + (f"; {len(partial)} partial day(s): {partial[:6]}" if partial else ""))
        for i in [x for x in rep.issues if x.severity in ("ERROR", "WARN")][:25]:
            when = datetime.fromtimestamp(i.ts, timezone.utc).strftime("%Y-%m-%d %H:%M")
            print(f"  {i.severity} {i.code} {when}Z {i.detail}")
        errors += rep.count("ERROR")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
