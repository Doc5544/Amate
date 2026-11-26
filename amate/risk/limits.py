"""Account-level limits. Pure function: returns breach reasons; empty list means allowed."""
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


def _loss_pct(start: Decimal, now: Decimal) -> Decimal:
    return Decimal(0) if start <= 0 else (start - now) / start * Decimal(100)


def check_new_entry(state: AccountState, new_risk: Decimal, lim: RiskLimits) -> list[str]:
    """Fail closed: any breach or unreliable input blocks new entries."""
    r: list[str] = []
    if state.kill_switch:
        r.append("kill switch active")
    if not state.broker_ok:
        r.append("broker connectivity unreliable")
    if state.data_age_seconds < 0 or state.data_age_seconds > lim.max_data_age_seconds:
        r.append("market data stale")
    if _loss_pct(state.day_start_equity, state.equity) >= lim.daily_loss_pct:
        r.append("daily loss limit reached")
    if _loss_pct(state.week_start_equity, state.equity) >= lim.weekly_loss_pct:
        r.append("weekly loss limit reached")
    if _loss_pct(state.peak_equity, state.equity) >= lim.max_drawdown_pct:
        r.append("max drawdown limit reached")
    if state.open_positions >= lim.max_open_positions:
        r.append("max open positions reached")
    if state.consecutive_losses >= lim.max_consecutive_losses:
        r.append("consecutive loss limit reached")
    total = (state.open_risk + new_risk) / state.equity * Decimal(100) if state.equity > 0 else Decimal(999)
    if total > lim.max_total_open_risk_pct:
        r.append("total open risk limit exceeded")
    return r
