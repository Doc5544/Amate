"""PostgreSQL job queue (FOR UPDATE SKIP LOCKED) with retries, backoff, dead-letter."""
from __future__ import annotations
import json
from .messages import Message

MAX_ATTEMPTS = 5


def enqueue(conn, msg: Message) -> None:
    msg.validate()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO messages(message_id,source_agent,destination_agent,task_id,strategy_id,"
            "strategy_version,proposal_id,payload,status,expires_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'pending',%s)",
            (msg.message_id, msg.source_agent, msg.destination_agent, msg.task_id, msg.strategy_id,
             msg.strategy_version, msg.proposal_id, json.dumps(msg.payload), msg.expires_at_utc),
        )
    conn.commit()


def claim(conn, agent: str, worker: str):
    """Atomically claim one runnable, unexpired message for `agent`. Returns row or None."""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE messages SET status='claimed', locked_by=%s, attempts=attempts+1, updated_at=now() "
            "WHERE message_id = (SELECT message_id FROM messages WHERE destination_agent=%s "
            "AND status='pending' AND run_after<=now() AND (expires_at IS NULL OR expires_at>now()) "
            "ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING message_id, payload, attempts",
            (worker, agent),
        )
        row = cur.fetchone()
    conn.commit()
    return row


def complete(conn, message_id: str) -> None:
    with conn.cursor() as cur:
        cur.execute("UPDATE messages SET status='completed', updated_at=now() WHERE message_id=%s", (message_id,))
    conn.commit()


def fail(conn, message_id: str, attempts: int, error: str) -> None:
    """Retry with exponential backoff; dead-letter after MAX_ATTEMPTS."""
    status = "dead_letter" if attempts >= MAX_ATTEMPTS else "pending"
    delay = min(300, 2 ** attempts)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE messages SET status=%s, last_error=%s, locked_by=NULL, "
            "run_after=now()+make_interval(secs=>%s), updated_at=now() WHERE message_id=%s",
            (status, error[:500], delay, message_id),
        )
    conn.commit()


def recover_stuck(conn, older_than_seconds: int = 120) -> int:
    """Re-queue messages claimed by workers that died."""
    with conn.cursor() as cur:
        cur.execute("UPDATE messages SET status='pending', locked_by=NULL WHERE status='claimed' "
                    "AND updated_at < now()-make_interval(secs=>%s)", (older_than_seconds,))
        n = cur.rowcount
    conn.commit()
    return n
