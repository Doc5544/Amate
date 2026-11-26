"""Tamper-evident audit chain: each record's hash covers the previous hash."""
from __future__ import annotations
import hashlib, json

GENESIS = "0" * 64


def chain_hash(prev_hash: str, record: dict) -> str:
    body = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def verify_chain(records: list[tuple[dict, str]]) -> int | None:
    """records = [(record, stored_hash)] oldest first. Returns index of first bad record, else None."""
    prev = GENESIS
    for i, (rec, h) in enumerate(records):
        if chain_hash(prev, rec) != h:
            return i
        prev = h
    return None
