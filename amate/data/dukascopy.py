"""Dukascopy historical ticks (forex, gold) -> 1-minute bid/ask bars.

UNOFFICIAL endpoint, widely used by researchers; format below is community-documented, not a
guaranteed API. Verify the terms of use for your case; keep downloaded data private.
File per hour: <BASE>/<SYMBOL>/<YYYY>/<MM 0-based>/<DD>/<HH>h_ticks.bi5
Content: LZMA-compressed records of 20 bytes, big-endian: ms-offset u32, ask u32, bid u32, askvol f32, bidvol f32."""
from __future__ import annotations
import lzma, struct, time
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from . import http
from .bars import Bar, DataError, day_bounds
from .instruments import Instrument

BASE = "https://datafeed.dukascopy.com/datafeed"
_REC = struct.Struct(">IIIff")


def hour_url(symbol: str, day: date, hour: int) -> str:
    return f"{BASE}/{symbol}/{day.year:04d}/{day.month - 1:02d}/{day.day:02d}/{hour:02d}h_ticks.bi5"


def parse_bi5(raw: bytes, hour_start_epoch: int) -> list[tuple[int, int, int]]:
    """Returns [(epoch_ms, ask_int, bid_int)]. Empty input (market closed) -> []."""
    if not raw:
        return []
    try:
        data = lzma.decompress(raw)
    except lzma.LZMAError as e:
        raise DataError(f"corrupt bi5 file: {e}") from e
    if len(data) % _REC.size:
        raise DataError("bi5 length is not a multiple of 20 bytes")
    out = []
    for off in range(0, len(data), _REC.size):
        ms, ask, bid, _av, _bv = _REC.unpack_from(data, off)
        if ms >= 3_600_000:
            raise DataError("tick offset outside its hour")
        if ask <= 0 or bid <= 0:
            continue                      # ignore non-positive quotes
        out.append((hour_start_epoch * 1000 + ms, ask, bid))
    return out


def aggregate(ticks: list[tuple[int, int, int]], divisor: int) -> list[Bar]:
    div = Decimal(divisor)
    acc: dict[int, list[int]] = {}
    for ms, ask, bid in sorted(ticks, key=lambda t: t[0]):   # stable: keeps source order within a ms
        m = ms // 60000 * 60
        a = acc.get(m)
        if a is None:
            acc[m] = [bid, bid, bid, bid, ask, ask, ask, ask, 1]
        else:
            a[1] = max(a[1], bid); a[2] = min(a[2], bid); a[3] = bid
            a[5] = max(a[5], ask); a[6] = min(a[6], ask); a[7] = ask; a[8] += 1
    q = lambda v: Decimal(v) / div
    return [Bar(ts=m, o=q(a[0]), h=q(a[1]), l=q(a[2]), c=q(a[3]), ao=q(a[4]), ah=q(a[5]),
                al=q(a[6]), ac=q(a[7]), ticks=a[8], kind="quote") for m, a in sorted(acc.items())]


def _default_get(url: str):
    """Fail fast: a throttled source answers slowly, so long retry chains only waste time. Failed hours are
    retried by later runs anyway."""
    return http.get(url, retries=1, timeout=15)


def expected_hours(day: date, calendar: str = "fx") -> list[int]:
    """Hours that can contain data. Forex is closed all Saturday and on Sunday until the evening open
    (about 21:00-22:00 UTC); Dukascopy sometimes answers 503 (not 404) for those empty hours, so we never ask."""
    if calendar != "fx":
        return list(range(24))
    wd = day.weekday()
    if wd == 5:
        return []
    if wd == 6:
        return list(range(20, 24))
    return list(range(24))


@dataclass
class HourFetch:
    bars: list
    missing: list          # hours that failed or were not attempted; to be retried later
    stopped: bool          # True if the source looked throttled and we gave up on the rest of the day
    error: str = ""


def fetch_hours(inst: Instrument, day: date, hours=None, getter=None, delay: float = 0.7,
                max_consecutive_failures: int = 4, sleep=time.sleep) -> HourFetch:
    """Fetch the given hours of one UTC day, one request at a time. A failed hour is recorded as missing
    (it is NOT fatal); a 404 means no data for that hour (normal on weekends/holidays) and is not missing.
    After `max_consecutive_failures` failures in a row the rest of the day is left for a later run.
    Systematic problems (implausible prices => wrong divisor) still raise DataError."""
    getter = getter or _default_get
    hours = expected_hours(day, inst.calendar) if hours is None else hours
    start, _ = day_bounds(day)
    ticks: list = []
    missing: list = []
    streak = 0
    stopped = False
    last = ""
    for h in hours:
        if stopped:
            missing.append(h)
            continue
        if delay:
            sleep(delay)
        try:
            raw = getter(hour_url(inst.symbol, day, h))
            ticks.extend(parse_bi5(raw or b"", start + h * 3600))
            streak = 0
        except (http.FetchError, DataError) as e:
            missing.append(h)
            last = f"{type(e).__name__}: {e}"
            streak += 1
            if streak >= max_consecutive_failures:
                stopped = True
    bars = aggregate(ticks, inst.divisor)
    for b in bars:
        for p in (b.o, b.h, b.l, b.c, b.ao, b.ah, b.al, b.ac):
            if not (inst.sane_min <= p <= inst.sane_max):
                raise DataError(f"{inst.symbol}: price {p} outside sane range; wrong divisor or bad data")
    return HourFetch(bars, missing, stopped, last)


def fetch_day(inst: Instrument, day: date, getter=None, delay: float = 0.7) -> list[Bar]:
    """Whole day or nothing: raises FetchError if any hour is missing. (The CLI uses fetch_hours instead.)"""
    r = fetch_hours(inst, day, getter=getter, delay=delay, max_consecutive_failures=1)
    if r.missing:
        raise http.FetchError(f"{inst.symbol} {day}: hours {r.missing} unavailable ({r.error})")
    return r.bars
