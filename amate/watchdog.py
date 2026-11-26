"""Independent watchdog. evaluate_heartbeats is pure/testable; run() is the DB loop."""
from __future__ import annotations
import time
from dataclasses import dataclass

CRITICAL = {"market_intel", "risk", "execution"}


@dataclass(frozen=True)
class Verdict:
    stale: list[str]
    halt_entries: bool


def evaluate_heartbeats(now: float, last_seen: dict[str, float], max_age: float = 30.0,
                        required: set[str] = CRITICAL) -> Verdict:
    stale = sorted(a for a in required if now - last_seen.get(a, 0.0) > max_age)
    return Verdict(stale=stale, halt_entries=bool(stale))


def run(conn_factory, interval: float = 5.0) -> None:  # pragma: no cover (needs Postgres)
    """On a stale critical agent: halt new entries and log. Existing positions keep their
    venue-side stops; resuming requires a manual action."""
    while True:
        with conn_factory() as conn, conn.cursor() as cur:
            cur.execute("SELECT agent, extract(epoch from last_seen) FROM agent_heartbeats")
            seen = {a: float(t) for a, t in cur.fetchall()}
            v = evaluate_heartbeats(time.time(), seen)
            if v.halt_entries:
                cur.execute("INSERT INTO control_state(key,value) VALUES('entries_halted','true') "
                            "ON CONFLICT(key) DO UPDATE SET value='true', updated_at=now()")
                cur.execute("INSERT INTO system_events(level,source,message) VALUES('CRITICAL','watchdog',%s)",
                            (f"stale agents: {','.join(v.stale)}",))
            conn.commit()
        time.sleep(interval)
