"""Configuration. Secrets come from environment only; nothing is hardcoded. Bad config fails loudly at startup."""
from __future__ import annotations
import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

LIVE_CONFIRM_PHRASE = "I-ACCEPT-REAL-MONEY-RISK"
MIN_SECRET_LEN = 16


@dataclass(frozen=True)
class RiskLimits:
    # Conservative scalping defaults. All overridable; none editable by the learning agent.
    max_risk_per_trade_pct: Decimal = Decimal("0.5")
    daily_loss_pct: Decimal = Decimal("2.0")
    weekly_loss_pct: Decimal = Decimal("4.0")
    max_drawdown_pct: Decimal = Decimal("8.0")
    max_open_positions: int = 3
    max_total_open_risk_pct: Decimal = Decimal("1.5")
    max_consecutive_losses: int = 4
    max_data_age_seconds: int = 5
    approval_ttl_seconds: int = 10

    def __post_init__(self):
        for name in ("max_risk_per_trade_pct", "daily_loss_pct", "weekly_loss_pct",
                     "max_drawdown_pct", "max_total_open_risk_pct"):
            v = getattr(self, name)
            if not (isinstance(v, Decimal) and v.is_finite() and 0 < v <= 100):
                raise ValueError(f"{name} must be a Decimal in (0, 100]")
        for name in ("max_open_positions", "max_consecutive_losses", "max_data_age_seconds", "approval_ttl_seconds"):
            v = getattr(self, name)
            if not (isinstance(v, int) and not isinstance(v, bool) and v >= 1):
                raise ValueError(f"{name} must be an integer >= 1")


@dataclass(frozen=True)
class Settings:
    database_url: str
    risk_signing_key: str
    api_token: str
    account_currency: str = "USD"
    starting_equity: Decimal = Decimal("10000")
    mode: str = "paper"  # "paper" or "live"; live needs an explicit confirmation phrase


def load_settings() -> Settings:
    def need(name: str, min_len: int = 1) -> str:
        v = os.environ.get(name, "")
        if len(v) < min_len or v.upper().startswith("CHANGE_ME"):
            raise RuntimeError(f"{name} is missing, a placeholder, or shorter than {min_len} characters")
        return v

    mode = os.environ.get("AMATE_MODE", "paper")
    if mode not in ("paper", "live"):
        raise RuntimeError("AMATE_MODE must be 'paper' or 'live'")
    if mode == "live" and os.environ.get("AMATE_LIVE_CONFIRM") != LIVE_CONFIRM_PHRASE:
        raise RuntimeError("live mode refused: set AMATE_LIVE_CONFIRM to the exact confirmation phrase")
    try:
        equity = Decimal(os.environ.get("AMATE_STARTING_EQUITY", "10000"))
    except InvalidOperation as e:
        raise RuntimeError("AMATE_STARTING_EQUITY is not a number") from e
    if not (equity.is_finite() and equity > 0):
        raise RuntimeError("AMATE_STARTING_EQUITY must be positive")
    return Settings(
        database_url=need("AMATE_DATABASE_URL"),
        risk_signing_key=need("AMATE_RISK_SIGNING_KEY", MIN_SECRET_LEN),
        api_token=need("AMATE_API_TOKEN", MIN_SECRET_LEN),
        account_currency=os.environ.get("AMATE_ACCOUNT_CCY", "USD"),
        starting_equity=equity,
        mode=mode,
    )
