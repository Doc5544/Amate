"""Minimal FastAPI app: health, status, token-protected kill switch. Read-only by default."""
from __future__ import annotations
import hmac, os
import psycopg
from fastapi import FastAPI, Header, HTTPException

app = FastAPI(title="AMATE", docs_url=None, redoc_url=None)


def _conn():
    return psycopg.connect(os.environ["AMATE_DATABASE_URL"])


def _auth(authorization: str | None) -> None:
    token = os.environ.get("AMATE_API_TOKEN", "")
    given = (authorization or "").removeprefix("Bearer ")
    if not token or not hmac.compare_digest(token, given):
        raise HTTPException(401, "unauthorized")


@app.get("/health")
def health():
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/status")
def status(authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _conn() as c, c.cursor() as cur:
        cur.execute("SELECT agent, last_seen FROM agent_heartbeats ORDER BY agent")
        hb = {a: t.isoformat() for a, t in cur.fetchall()}
        cur.execute("SELECT key, value FROM control_state")
        ctl = dict(cur.fetchall())
    return {"heartbeats": hb, "control": ctl}


@app.post("/kill")
def kill(authorization: str | None = Header(default=None)):
    _auth(authorization)
    with _conn() as c, c.cursor() as cur:
        cur.execute("INSERT INTO control_state(key,value) VALUES('kill_switch','true') "
                    "ON CONFLICT(key) DO UPDATE SET value='true', updated_at=now()")
        cur.execute("INSERT INTO system_events(level,source,message) VALUES('CRITICAL','api','kill switch engaged')")
        c.commit()
    return {"kill_switch": True}
