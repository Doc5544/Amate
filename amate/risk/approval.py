"""Signed, expiring risk approvals. Only the Risk module holds the signing key;
Execution refuses any order without a valid approval."""
from __future__ import annotations
import hashlib, hmac, json
from dataclasses import dataclass, asdict
from decimal import Decimal


@dataclass(frozen=True)
class RiskApproval:
    proposal_id: str
    symbol: str
    side: str
    size: str          # Decimal as string for canonical encoding
    entry: str
    stop: str
    expires_at: float  # unix seconds UTC
    signature: str = ""


def _canonical(a: RiskApproval) -> bytes:
    d = asdict(a)
    d.pop("signature")
    return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()


def sign(a: RiskApproval, key: str) -> RiskApproval:
    sig = hmac.new(key.encode(), _canonical(a), hashlib.sha256).hexdigest()
    return RiskApproval(**{**asdict(a), "signature": sig})


def verify_for_order(a: RiskApproval, key: str, *, now: float, proposal_id: str,
                     symbol: str, side: str, size: Decimal, stop: Decimal) -> tuple[bool, str]:
    expected = hmac.new(key.encode(), _canonical(a), hashlib.sha256).hexdigest()
    if not a.signature or not hmac.compare_digest(expected, a.signature):
        return False, "invalid signature"
    if now >= a.expires_at:
        return False, "approval expired"
    if (a.proposal_id, a.symbol, a.side) != (proposal_id, symbol, side):
        return False, "approval does not match order"
    if size > Decimal(a.size):
        return False, "order size exceeds approved size"
    if side == "long" and stop < Decimal(a.stop):
        return False, "stop widened beyond approval"
    if side == "short" and stop > Decimal(a.stop):
        return False, "stop widened beyond approval"
    return True, "ok"
