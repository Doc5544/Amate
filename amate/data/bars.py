"""Common 1-minute bar type. All timestamps are UTC epoch seconds at the start of the minute.

kind="quote": o/h/l/c are BID prices, ao/ah/al/ac are ASK prices (forex, gold).
kind="trade": o/h/l/c are traded prices, ask fields are None (crypto klines carry no bid/ask;
              the backtester must model the spread explicitly)."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal


class DataError(Exception):
    """Data is malformed or implausible. Never write or use it."""


@dataclass(frozen=True)
class Bar:
    ts: int
    o: Decimal
    h: Decimal
    l: Decimal
    c: Decimal
    ticks: int
    kind: str
    ao: Decimal | None = None
    ah: Decimal | None = None
    al: Decimal | None = None
    ac: Decimal | None = None
    volume: Decimal | None = None


def day_bounds(day: date) -> tuple[int, int]:
    start = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
    return start, start + 86400
