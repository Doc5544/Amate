"""Independent watchdog. evaluate_heartbeats is pure/testable; run() is the DB loop (needs PostgreSQL, untested here)."""
from __future__ import annotations
import time
from dataclasses import dataclass

CRITICAL = {"market_intel", "risk", "execution"}


@dataclass(frozen=True)
class Verdict:
    stale: list[str]
    halt_entries: bool


def evaluate_heartbeats(now: float, last_seen: dict[str, float], max_age: float = 30.0,
                        required: set[str] = CRITICAL, clock_tolerance: float = 5.0) -> Verdict:
    """An agent is stale if it never reported, reported too long ago, or reported from the future
    (a timestamp ahead of our clock by more than the tolerance means clock skew or a bad writer)."""
    def healthy(agent: str) -> bool:
        seen = last_seen.get(agent)
        if seen is None or seen != seen:                       # missing or NaN
            return False
        age = now - seen
        return -clock_tolerance <= age <= max_age
    stale = sorted(a for a in required if not healthy(a))
    return Verdict(stale=stale, halt_entries=bool(stale))


def run(conn_factory, interval: float = 5.0) -> None:  # pragma: no cover (needs Postgres)
    """On a stale critical agent: halt new entries and log ONCE per halt (not every cycle).
    Existing positions keep their venue-side stops. Resuming is a manual admin action:
    UPDATE control_state SET value='false' WHERE key='entries_halted';"""
    while True:
        with conn_factory() as conn, conn.cursor() as cur:
            cur.execute("SELECT agent, extract(epoch from last_seen)::float8 FROM agent_heartbeats")
            seen = {a: float(t) for a, t in cur.fetchall()}
            v = evaluate_heartbeats(time.time(), seen)
            if v.halt_entries:
                cur.execute("SELECT value FROM control_state WHERE key='entries_halted'")
                row = cur.fetchone()
                if not row or row[0] != "true":
                    cur.execute("INSERT INTO control_state(key,value) VALUES('entries_halted','true') "
                                "ON CONFLICT(key) DO UPDATE SET value='true', updated_at=now()")
                    cur.execute("INSERT INTO system_events(level,source,message) VALUES('CRITICAL','watchdog',%s)",
                                (f"entries halted; stale agents: {','.join(v.stale)}",))
            conn.commit()
        time.sleep(interval)
