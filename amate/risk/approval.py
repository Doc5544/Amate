"""Signed, expiring risk approvals. Only the Risk module holds the signing key;
Execution refuses any order without a valid approval. Every failure path returns (False, reason)."""
from __future__ import annotations
import hashlib, hmac, json
from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation

MIN_KEY_LEN = 16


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
    if not isinstance(key, str) or len(key) < MIN_KEY_LEN:
        raise ValueError(f"signing key must be at least {MIN_KEY_LEN} characters")
    sig = hmac.new(key.encode(), _canonical(a), hashlib.sha256).hexdigest()
    return RiskApproval(**{**asdict(a), "signature": sig})


def verify_for_order(a: RiskApproval, key: str, *, now: float, proposal_id: str,
                     symbol: str, side: str, size: Decimal, stop: Decimal,
                     fill_price: Decimal | None = None, max_slippage: Decimal | None = None) -> tuple[bool, str]:
    try:
        return _verify(a, key, now, proposal_id, symbol, side, size, stop, fill_price, max_slippage)
    except (ArithmeticError, TypeError, ValueError, AttributeError):
        return False, "malformed approval or order"


def _verify(a, key, now, proposal_id, symbol, side, size, stop, fill_price, max_slippage):
    if not isinstance(key, str) or len(key) < MIN_KEY_LEN:
        return False, "signing key not configured"
    if not isinstance(a.signature, str) or not a.signature:
        return False, "invalid signature"
    expected = hmac.new(key.encode(), _canonical(a), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), a.signature.encode()):
        return False, "invalid signature"
    if not (now < a.expires_at):                      # also rejects NaN expiry
        return False, "approval expired"
    if (a.proposal_id, a.symbol, a.side) != (proposal_id, symbol, side):
        return False, "approval does not match order"
    approved_size, approved_stop, approved_entry = Decimal(a.size), Decimal(a.stop), Decimal(a.entry)
    for v in (size, stop, approved_size, approved_stop, approved_entry):
        if not (isinstance(v, Decimal) and v.is_finite()):
            return False, "non-finite value"
    if size <= 0 or approved_size <= 0:
        return False, "order size must be positive"
    if size > approved_size:
        return False, "order size exceeds approved size"
    if side == "long" and stop < approved_stop:
        return False, "stop widened beyond approval"
    if side == "short" and stop > approved_stop:
        return False, "stop widened beyond approval"
    if (fill_price is None) != (max_slippage is None):
        return False, "slippage check needs both fill_price and max_slippage"
    if fill_price is not None:
        if not (fill_price.is_finite() and max_slippage.is_finite() and max_slippage >= 0):
            return False, "non-finite value"
        if abs(fill_price - approved_entry) > max_slippage:
            return False, "fill price too far from approved entry"
    return True, "ok"
