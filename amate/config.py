"""Configuration. Secrets come from environment only; nothing is hardcoded."""
from __future__ import annotations
import os
from dataclasses import dataclass
from decimal import Decimal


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


@dataclass(frozen=True)
class Settings:
    database_url: str
    risk_signing_key: str
    api_token: str
    account_currency: str = "USD"
    starting_equity: Decimal = Decimal("10000")
    mode: str = "paper"  # "paper" or "live"; live stays disabled until explicitly enabled


def load_settings() -> Settings:
    def need(name: str) -> str:
        v = os.environ.get(name)
        if not v:
            raise RuntimeError(f"Missing required environment variable: {name}")
        return v

    mode = os.environ.get("AMATE_MODE", "paper")
    if mode not in ("paper", "live"):
        raise RuntimeError("AMATE_MODE must be 'paper' or 'live'")
    return Settings(
        database_url=need("AMATE_DATABASE_URL"),
        risk_signing_key=need("AMATE_RISK_SIGNING_KEY"),
        api_token=need("AMATE_API_TOKEN"),
        account_currency=os.environ.get("AMATE_ACCOUNT_CCY", "USD"),
        starting_equity=Decimal(os.environ.get("AMATE_STARTING_EQUITY", "10000")),
        mode=mode,
    )
