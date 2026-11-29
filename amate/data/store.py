"""Per-day CSV.gz storage. Deterministic bytes (fixed gzip mtime) so re-running never creates false diffs.
Layout: <root>/bars/<SYMBOL>/<YYYY>/<YYYY-MM-DD>.csv.gz"""
from __future__ import annotations
import csv, gzip, io, os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from .bars import Bar, DataError, day_bounds

HEADER = ["ts", "o", "h", "l", "c", "ao", "ah", "al", "ac", "ticks", "volume", "kind"]


def day_path(root: str | Path, symbol: str, day: date) -> Path:
    return Path(root) / "bars" / symbol / f"{day.year:04d}" / f"{day.isoformat()}.csv.gz"


def write_day(root, symbol: str, day: date, bars: list[Bar]) -> Path:
    start, end = day_bounds(day)
    seen: dict[int, Bar] = {}
    for b in bars:
        if not (start <= b.ts < end):
            raise DataError("bar outside the day being written")
        seen[b.ts] = b                                   # de-duplicate by minute, last wins
    ordered = [seen[k] for k in sorted(seen)]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    s = lambda v: "" if v is None else str(v)
    for b in ordered:
        w.writerow([b.ts, b.o, b.h, b.l, b.c, s(b.ao), s(b.ah), s(b.al), s(b.ac), b.ticks, s(b.volume), b.kind])
    path = day_path(root, symbol, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            gz.write(buf.getvalue().encode())
        os.replace(tmp, path)                            # atomic: no half-written files
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def read_day(root, symbol: str, day: date) -> list[Bar]:
    path = day_path(root, symbol, day)
    if not path.exists():
        return []
    d = lambda v: Decimal(v) if v != "" else None
    out = []
    with gzip.open(path, "rt") as f:
        for r in csv.DictReader(f):
            out.append(Bar(ts=int(r["ts"]), o=Decimal(r["o"]), h=Decimal(r["h"]), l=Decimal(r["l"]),
                           c=Decimal(r["c"]), ao=d(r["ao"]), ah=d(r["ah"]), al=d(r["al"]), ac=d(r["ac"]),
                           ticks=int(r["ticks"]), volume=d(r["volume"]), kind=r["kind"]))
    return out


def stored_days(root, symbol: str) -> list[date]:
    base = Path(root) / "bars" / symbol
    if not base.exists():
        return []
    return sorted(datetime.strptime(p.name[:10], "%Y-%m-%d").date() for p in base.rglob("*.csv.gz"))
