"""Binance public data (data.binance.vision) spot 1-minute klines -> bars (trade prices, no bid/ask).
Note: spot timestamps are milliseconds in older files and microseconds in newer ones; both are handled."""
from __future__ import annotations
import csv, io, zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from . import http
from .bars import Bar, DataError, day_bounds
from .instruments import Instrument

BASE = "https://data.binance.vision/data/spot/daily/klines"
MAX_UNZIPPED_BYTES = 50_000_000


def daily_url(symbol: str, day: date) -> str:
    return f"{BASE}/{symbol}/1m/{symbol}-1m-{day.isoformat()}.zip"


def _to_epoch_seconds(t: int) -> int:
    return t // 1_000_000 if t >= 10**14 else t // 1000


def parse_zip(blob: bytes) -> list[Bar]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
        bad = zf.testzip()
        if bad:
            raise DataError(f"corrupt member in zip: {bad}")
        infos = zf.infolist()
        if len(infos) != 1:
            raise DataError(f"expected exactly one file in zip, found {len(infos)}")
        if infos[0].file_size > MAX_UNZIPPED_BYTES:
            raise DataError("zip member too large")
        text = zf.read(infos[0]).decode()
    except (zipfile.BadZipFile, UnicodeDecodeError, OSError, RuntimeError) as e:
        raise DataError(f"bad zip: {type(e).__name__}: {e}") from e
    bars = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not row[0].strip().isdigit():
            continue                                   # header or blank line
        try:
            ts = _to_epoch_seconds(int(row[0]))
            o, h, l, c, vol = (Decimal(x) for x in row[1:6])
            trades = int(row[8])
        except (InvalidOperation, ValueError, IndexError) as e:
            raise DataError(f"malformed kline row: {row[:3]}") from e
        if ts % 60:
            raise DataError("kline timestamp not on a minute boundary")
        bars.append(Bar(ts=ts, o=o, h=h, l=l, c=c, ticks=trades, kind="trade", volume=vol))
    return bars


def fetch_day(inst: Instrument, day: date, getter=http.get) -> list[Bar]:
    blob = getter(daily_url(inst.symbol, day))
    if blob is None:
        return []                                      # not published (yet) or no data
    bars = parse_zip(blob)
    start, end = day_bounds(day)
    for b in bars:
        if not (start <= b.ts < end):
            raise DataError("kline outside requested day")
        for p in (b.o, b.h, b.l, b.c):
            if not (inst.sane_min <= p <= inst.sane_max):
                raise DataError(f"{inst.symbol}: price {p} outside sane range")
    return bars
