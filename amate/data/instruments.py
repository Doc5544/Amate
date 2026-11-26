"""Instrument -> data source mapping. price divisors and sanity ranges guard against silent mis-scaling."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal as D


@dataclass(frozen=True)
class Instrument:
    symbol: str
    source: str                 # "dukascopy" | "binance"
    calendar: str               # "fx" (closed weekends) | "crypto" (24/7)
    divisor: int | None         # Dukascopy integer price scale
    sane_min: D                 # reject data outside [sane_min, sane_max]: catches wrong divisors
    sane_max: D
    max_move: D                 # 1-minute close-to-close move above this is flagged (may be real)


INSTRUMENTS = {
    "EURUSD": Instrument("EURUSD", "dukascopy", "fx", 100000, D("0.5"), D("2.5"), D("0.01")),
    "XAUUSD": Instrument("XAUUSD", "dukascopy", "fx", 1000, D("100"), D("20000"), D("0.03")),
    "BTCUSDT": Instrument("BTCUSDT", "binance", "crypto", None, D("100"), D("1000000"), D("0.08")),
}
