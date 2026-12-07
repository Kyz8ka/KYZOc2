from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .config import DATA_LOCK, ensure_data, save_data
from .db import connect

if TYPE_CHECKING:
    from fastapi import Request

MAX_AUDIT_EVENTS = 50_000
RETENTION_SECONDS = 90 * 24 * 60 * 60
MAX_USER_AGENT_LENGTH = 300


def ensure() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                username TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                remote_address TEXT NOT NULL DEFAULT '',
                user_agent TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS audit_events_ts_idx ON audit_events (ts DESC);
            CREATE INDEX IF NOT EXISTS audit_events_user_idx ON audit_events (username, id DESC);
            """
        )

    with DATA_LOCK:
        data = ensure_data()
        legacy_events = data.get("audit_log", [])
        if not isinstance(legacy_events, list) or not legacy_events:
            if "audit_log" in data:
                data.pop("audit_log", None)
                save_data(data)
            return
        migrated = []
        for event in legacy_events[-MAX_AUDIT_EVENTS:]:
            if not isinstance(event, dict):
                continue
            timestamp = event.get("time")
            try:
                ts = datetime.fromisoformat(str(timestamp)).timestamp()
            except (TypeError, ValueError, OverflowError):
                ts = time.time()
            migrated.append((
                ts,
                str(event.get("username", "system"))[:32],
                str(event.get("action", "legacy"))[:64],
                str(event.get("details", ""))[:500],
                "",
                "",
            ))
        with connect() as connection:
            connection.executemany(
                """
                INSERT INTO audit_events (ts, username, action, details, remote_address, user_agent)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                migrated,
            )
        data.pop("audit_log", None)
        save_data(data)


def record(
    username: str,
    action: str,
    details: str = "",
    request: Request | None = None,
) -> None:
    remote_address = request.client.host if request and request.client else ""
    user_agent = request.headers.get("user-agent", "")[:MAX_USER_AGENT_LENGTH] if request else ""
    now = time.time()
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO audit_events (ts, username, action, details, remote_address, user_agent)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                now,
                username[:32],
                action[:64],
                details[:500],
                remote_address[:64],
                user_agent,
            ),
        )
        if cursor.lastrowid % 128 == 0:
            _prune(connection, now)


def record_request(
    request: Request,
    username: str,
    action: str,
    details: str = "",
) -> None:
    record(username, action, details, request=request)


def recent(limit: int = 100, before_id: int | None = None) -> list[dict]:
    page_size = max(1, min(int(limit), 500))
    with connect() as connection:
        if before_id is None:
            rows = connection.execute(
                """
                SELECT id, ts, username, action, details, remote_address, user_agent
                FROM audit_events ORDER BY id DESC LIMIT ?
                """,
                (page_size,),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT id, ts, username, action, details, remote_address, user_agent
                FROM audit_events WHERE id < ? ORDER BY id DESC LIMIT ?
                """,
                (before_id, page_size),
            ).fetchall()
    return [
        {
            "id": row["id"],
            "time": datetime.fromtimestamp(row["ts"], timezone.utc).isoformat(),
            "username": row["username"],
            "action": row["action"],
            "details": row["details"],
            "remote_address": row["remote_address"],
            "user_agent": row["user_agent"],
        }
        for row in reversed(rows)
    ]


def cleanup(now: float | None = None) -> int:
    current_time = now if now is not None else time.time()
    with connect() as connection:
        return _prune(connection, current_time)


def _prune(connection, now: float) -> int:
    cursor = connection.execute(
        """
        DELETE FROM audit_events
        WHERE ts < ? OR id NOT IN (
            SELECT id FROM audit_events ORDER BY id DESC LIMIT ?
        )
        """,
        (now - RETENTION_SECONDS, MAX_AUDIT_EVENTS),
    )
    return cursor.rowcount
