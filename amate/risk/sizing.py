"""Deterministic position sizing from real instrument specs. Decimal only, no floats.
compute_position_size never raises on bad numbers: it returns a rejection with a reason."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN


@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    tick_size: Decimal      # smallest price increment
    tick_value: Decimal     # P&L in ACCOUNT currency per tick per 1 size unit (lot or coin); caller converts currency
    min_size: Decimal
    size_step: Decimal
    max_size: Decimal


@dataclass(frozen=True)
class SizingResult:
    ok: bool
    size: Decimal
    risk_budget: Decimal
    loss_at_stop: Decimal     # includes costs
    reason: str = ""


def _reject(reason: str, budget: Decimal = Decimal("0")) -> SizingResult:
    return SizingResult(False, Decimal("0"), budget, Decimal("0"), reason)


def floor_to_step(value: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        raise ValueError("size_step must be positive")
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


def _finite(*vals) -> bool:
    return all(isinstance(v, Decimal) and v.is_finite() for v in vals)


def compute_position_size(
    *,
    equity: Decimal,
    risk_pct: Decimal,
    side: str,
    entry: Decimal,
    stop: Decimal,
    spec: InstrumentSpec,
    cost_per_unit: Decimal,       # est. round-trip spread+fees+slippage, account ccy per size unit
    max_risk_pct: Decimal,
) -> SizingResult:
    if side not in ("long", "short"):
        return _reject("invalid side")
    if not _finite(equity, risk_pct, entry, stop, cost_per_unit, max_risk_pct):
        return _reject("inputs must be finite Decimal values")
    if not _finite(spec.tick_size, spec.tick_value, spec.min_size, spec.size_step, spec.max_size):
        return _reject("invalid instrument spec: values must be finite Decimals")
    if min(spec.tick_size, spec.tick_value, spec.min_size, spec.size_step) <= 0 or spec.max_size < spec.min_size:
        return _reject("invalid instrument spec: non-positive tick/step/min or max below min")
    if equity <= 0 or risk_pct <= 0:
        return _reject("non-positive equity or risk")
    if risk_pct > max_risk_pct:
        return _reject("risk_pct exceeds configured maximum")
    if entry <= 0 or stop <= 0:
        return _reject("non-positive price")
    if side == "long" and not stop < entry:
        return _reject("stop must be below entry for long")
    if side == "short" and not stop > entry:
        return _reject("stop must be above entry for short")
    distance = abs(entry - stop)
    if distance < spec.tick_size:
        return _reject("stop distance below one tick")
    if cost_per_unit < 0:
        return _reject("negative cost estimate")
    try:
        budget = equity * risk_pct / Decimal(100)
        loss_per_unit = (distance / spec.tick_size) * spec.tick_value + cost_per_unit
        size = floor_to_step(min(budget / loss_per_unit, spec.max_size), spec.size_step)
        if size < spec.min_size:
            return _reject("risk budget too small for minimum size", budget)
        loss = size * loss_per_unit
    except ArithmeticError:
        return _reject("arithmetic error")
    if loss > budget:  # defensive: rounding must never exceed budget
        return _reject("internal: loss exceeds budget", budget)
    return SizingResult(True, size, budget, loss)
