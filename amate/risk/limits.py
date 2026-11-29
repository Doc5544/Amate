"""Account-level limits. Pure function: returns breach reasons; an empty list means allowed.
Fail closed: bad, missing, non-finite or zero reference data blocks entries; any unexpected error blocks entries."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from ..config import RiskLimits


@dataclass(frozen=True)
class AccountState:
    equity: Decimal
    day_start_equity: Decimal
    week_start_equity: Decimal
    peak_equity: Decimal
    open_positions: int
    open_risk: Decimal            # sum of loss-at-stop of open positions, account ccy
    consecutive_losses: int
    data_age_seconds: float
    broker_ok: bool
    kill_switch: bool


def _ok_positive(v) -> bool:
    return isinstance(v, Decimal) and v.is_finite() and v > 0


def _loss_pct(start: Decimal, now: Decimal) -> Decimal:
    return (start - now) / start * Decimal(100)


def check_new_entry(state: AccountState, new_risk: Decimal, lim: RiskLimits) -> list[str]:
    try:
        return _check(state, new_risk, lim)
    except (ArithmeticError, TypeError, ValueError):
        return ["internal error in risk limits check (fail closed)"]


def _check(state: AccountState, new_risk: Decimal, lim: RiskLimits) -> list[str]:
    r: list[str] = []
    if state.kill_switch:
        r.append("kill switch active")
    if not state.broker_ok:
        r.append("broker connectivity unreliable")
    age = state.data_age_seconds
    if not (0 <= age <= lim.max_data_age_seconds):          # False for NaN, negative and too old
        r.append("market data stale")
    if not _ok_positive(new_risk):
        r.append("invalid new trade risk")
    if not _ok_positive(state.equity):
        r.append("non-positive or invalid equity")
        return r                                             # nothing below is meaningful
    for label, ref, limit in (("daily", state.day_start_equity, lim.daily_loss_pct),
                              ("weekly", state.week_start_equity, lim.weekly_loss_pct),
                              ("drawdown", state.peak_equity, lim.max_drawdown_pct)):
        if not _ok_positive(ref):
            r.append(f"invalid {label} reference equity")
        elif _loss_pct(ref, state.equity) >= limit:
            r.append({"daily": "daily loss limit reached", "weekly": "weekly loss limit reached",
                      "drawdown": "max drawdown limit reached"}[label])
    if state.open_positions >= lim.max_open_positions:
        r.append("max open positions reached")
    if state.consecutive_losses >= lim.max_consecutive_losses:
        r.append("consecutive loss limit reached")
    if not (isinstance(state.open_risk, Decimal) and state.open_risk.is_finite() and state.open_risk >= 0):
        r.append("invalid open risk")
    elif _ok_positive(new_risk) and (state.open_risk + new_risk) / state.equity * Decimal(100) > lim.max_total_open_risk_pct:
        r.append("total open risk limit exceeded")
    return r
