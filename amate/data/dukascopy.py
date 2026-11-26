"""Dukascopy historical ticks (forex, gold) -> 1-minute bid/ask bars.

UNOFFICIAL endpoint, widely used by researchers; format below is community-documented, not a
guaranteed API. Verify the terms of use for your case; keep downloaded data private.
File per hour: <BASE>/<SYMBOL>/<YYYY>/<MM 0-based>/<DD>/<HH>h_ticks.bi5
Content: LZMA-compressed records of 20 bytes, big-endian: ms-offset u32, ask u32, bid u32, askvol f32, bidvol f32."""
from __future__ import annotations
import lzma, struct, threading, time
from concurrent.futures import ThreadPoolExecutor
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


def fetch_day(inst: Instrument, day: date, getter=http.get, workers: int = 2, delay: float = 0.3) -> list[Bar]:
    """All 24 hours of one UTC day. Missing hours (404) are normal on weekends/holidays.
    Any download failure raises FetchError so a partial day is never stored as complete.
    Once one hour fails for good, the remaining hours are skipped instead of retried for minutes."""
    start, _ = day_bounds(day)
    failed = threading.Event()

    def one(h: int):
        if failed.is_set():
            return []
        time.sleep(delay)
        try:
            raw = getter(hour_url(inst.symbol, day, h))
            return parse_bi5(raw or b"", start + h * 3600)
        except BaseException:
            failed.set()
            raise

    with ThreadPoolExecutor(max_workers=workers) as ex:
        per_hour = list(ex.map(one, range(24)))
    ticks = [t for hour in per_hour for t in hour]
    bars = aggregate(ticks, inst.divisor)
    for b in bars:
        for p in (b.o, b.h, b.l, b.c, b.ao, b.ah, b.al, b.ac):
            if not (inst.sane_min <= p <= inst.sane_max):
                raise DataError(f"{inst.symbol}: price {p} outside sane range; wrong divisor or bad data")
    return bars
