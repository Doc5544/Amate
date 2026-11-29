"""Data quality checks. ERROR = do not trade/backtest on this data until resolved."""
from __future__ import annotations
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from .bars import Bar
from .instruments import Instrument


@dataclass
class Issue:
    severity: str   # ERROR | WARN | INFO
    code: str
    ts: int
    detail: str


@dataclass
class Report:
    symbol: str
    bars: int = 0
    coverage: float = 1.0
    issues: list[Issue] = field(default_factory=list)

    def count(self, sev: str) -> int:
        return sum(1 for i in self.issues if i.severity == sev)

    def summary(self) -> str:
        return (f"{self.symbol}: {self.bars} bars, coverage {self.coverage:.4%}, "
                f"{self.count('ERROR')} errors, {self.count('WARN')} warnings, {self.count('INFO')} info")


def _fx_weekend_gap(prev_ts: int, cur_ts: int) -> bool:
    p = datetime.fromtimestamp(prev_ts, timezone.utc)
    c = datetime.fromtimestamp(cur_ts, timezone.utc)
    hours = (cur_ts - prev_ts) / 3600
    return p.weekday() == 4 and p.hour >= 19 and c.weekday() in (6, 0) and 30 <= hours <= 60


def check_bars(bars: list[Bar], inst: Instrument) -> Report:
    rep = Report(inst.symbol, bars=len(bars))
    if not bars:
        return rep
    info_max, warn_max = (5, 60) if inst.calendar == "fx" else (2, 30)   # minutes
    unexpected_missing = 0
    spreads = []
    for i, b in enumerate(bars):
        if i and b.ts <= bars[i - 1].ts:
            rep.issues.append(Issue("ERROR", "order_or_duplicate", b.ts, "timestamps not strictly increasing"))
            continue
        for name, o, h, l, c in (("bid/trade", b.o, b.h, b.l, b.c), ("ask", b.ao, b.ah, b.al, b.ac)):
            if o is None:
                continue
            if min(o, h, l, c) <= 0:
                rep.issues.append(Issue("ERROR", "non_positive_price", b.ts, name))
            if h < l or not (l <= o <= h) or not (l <= c <= h):
                rep.issues.append(Issue("ERROR", "ohlc_inconsistent", b.ts, name))
        if b.kind == "quote":
            if b.ac is not None and any(a < q for a, q in ((b.ao, b.o), (b.ah, b.h), (b.al, b.l), (b.ac, b.c))):
                rep.issues.append(Issue("ERROR", "crossed_quote", b.ts, "ask below bid (open/high/low/close)"))
            elif b.ac is not None:
                spreads.append(b.ac - b.c)
        if i:
            prev = bars[i - 1]
            gap = (b.ts - prev.ts) // 60 - 1
            if gap > 0:
                if inst.calendar == "fx" and _fx_weekend_gap(prev.ts, b.ts):
                    pass
                elif gap <= info_max:
                    rep.issues.append(Issue("INFO", "short_gap", prev.ts, f"{gap} missing minute(s)"))
                    unexpected_missing += gap
                elif gap <= warn_max:
                    rep.issues.append(Issue("WARN", "gap", prev.ts, f"{gap} missing minutes"))
                    unexpected_missing += gap
                else:
                    rep.issues.append(Issue("ERROR", "long_gap", prev.ts, f"{gap} missing minutes"))
                    unexpected_missing += gap
            if prev.c > 0 and abs(b.c / prev.c - 1) > inst.max_move:
                rep.issues.append(Issue("WARN", "large_move", b.ts, "1-minute move exceeds threshold (may be real)"))
    if len(spreads) > 20:
        med = statistics.median(spreads)
        if med > 0:
            for b in bars:
                if b.ac is not None and b.ac - b.c > 20 * med:
                    rep.issues.append(Issue("WARN", "wide_spread", b.ts, "spread over 20x median"))
    total = len(bars) + unexpected_missing
    rep.coverage = len(bars) / total if total else 1.0
    return rep
