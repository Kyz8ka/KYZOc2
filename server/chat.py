from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from . import audit, auth
from .config import ensure_data
from .db import connect

router = APIRouter()

STORAGE_DIR = Path(__file__).resolve().parent / "shared-files"
GROUP_ID = "__group__"
FAVORITES_ID = "__favorites__"
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MIN_FREE_BYTES = 512 * 1024 * 1024
TEXT_RETENTION_SECONDS = 30 * 24 * 60 * 60
FILE_RETENTION_SECONDS = 7 * 24 * 60 * 60
MAX_MESSAGE_LENGTH = 4000
MAX_FILENAME_LENGTH = 180
MAX_PAGE_SIZE = 100
PRESENCE_TTL_SECONDS = 45
TYPING_TTL_SECONDS = 10
REACTIONS = {"like", "heart"}
CONTENT_TOO_LARGE = getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
STORAGE_FULL = getattr(status, "HTTP_507_INSUFFICIENT_STORAGE", 507)
_upload_lock = asyncio.Lock()


def ensure_schema() -> None:
    with connect() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(chat_messages)")
        }
        if "is_announcement" not in columns:
            connection.execute(
                "ALTER TABLE chat_messages ADD COLUMN is_announcement INTEGER NOT NULL DEFAULT 0"
            )
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS chat_favorites (
                username TEXT NOT NULL,
                message_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                PRIMARY KEY (username, message_id)
            );
            CREATE INDEX IF NOT EXISTS chat_favorites_user_idx
                ON chat_favorites (username, message_id);
            CREATE INDEX IF NOT EXISTS chat_messages_recipient_idx
                ON chat_messages (recipient, id);
            CREATE TABLE IF NOT EXISTS chat_presence (
                username TEXT PRIMARY KEY,
                last_seen REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chat_typing (
                username TEXT NOT NULL,
                recipient TEXT NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (username, recipient)
            );
            CREATE INDEX IF NOT EXISTS chat_typing_updated_idx
                ON chat_typing (updated_at);
            CREATE TABLE IF NOT EXISTS chat_reads (
                message_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                read_at REAL NOT NULL,
                PRIMARY KEY (message_id, username)
            );
            CREATE INDEX IF NOT EXISTS chat_reads_message_idx
                ON chat_reads (message_id);
            CREATE TABLE IF NOT EXISTS chat_reactions (
                message_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                reaction TEXT NOT NULL CHECK (reaction IN ('like', 'heart')),
                created_at REAL NOT NULL,
                PRIMARY KEY (message_id, username, reaction)
            );
            CREATE INDEX IF NOT EXISTS chat_reactions_message_idx
                ON chat_reactions (message_id);
            """
        )


def _checked_room_participant(sender: str, recipient: str) -> None:
    if recipient == GROUP_ID:
        return
    if recipient == sender or recipient not in ensure_data()["users"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")


def _checked_recipient(sender: str, recipient: str) -> None:
    _checked_room_participant(sender, recipient)


def _message_dict(
    row: sqlite3.Row,
    *,
    read_count: int = 0,
    is_read: bool = False,
    reactions: list[dict] | None = None,
) -> dict:
    item = {
        "id": row["id"],
        "sender": row["sender"],
        "recipient": row["recipient"],
        "kind": row["kind"],
        "body": row["body"],
        "created_at": row["created_at"],
        "is_announcement": bool(row["is_announcement"]),
        "is_favorite": bool(row["is_favorite"]) if "is_favorite" in row.keys() else False,
        "read_count": read_count,
        "is_read": is_read,
        "reactions": reactions or [],
    }
    if row["kind"] == "file":
        item.update({
            "file_name": row["file_name"],
            "file_size": row["file_size"],
            "expires_at": row["expires_at"],
            "download_url": f"/api/chat/files/{row['file_key']}",
        })
    return item


def _touch_presence(connection: sqlite3.Connection, user: str, now: float) -> None:
    connection.execute(
        """
        INSERT INTO chat_presence (username, last_seen) VALUES (?, ?)
        ON CONFLICT(username) DO UPDATE SET last_seen = excluded.last_seen
        WHERE chat_presence.last_seen < ?
        """,
        (user, now, now - 10),
    )


def _message_details(
    rows: list[sqlite3.Row],
    user: str,
    connection: sqlite3.Connection,
) -> list[dict]:
    if not rows:
        return []
    message_ids = [row["id"] for row in rows]
    placeholders = ",".join("?" for _ in message_ids)
    read_counts = {
        row["message_id"]: row["count"]
        for row in connection.execute(
            f"""
            SELECT r.message_id, COUNT(*) AS count
            FROM chat_reads AS r
            JOIN chat_messages AS m ON m.id = r.message_id
            WHERE r.message_id IN ({placeholders}) AND r.username != m.sender
            GROUP BY r.message_id
            """,
            message_ids,
        )
    }
    read_ids = {
        row["message_id"]
        for row in connection.execute(
            f"SELECT message_id FROM chat_reads WHERE username = ? AND message_id IN ({placeholders})",
            [user, *message_ids],
        )
    }
    reactions: dict[int, list[dict]] = {}
    for row in connection.execute(
        f"""
        SELECT message_id, reaction, COUNT(*) AS count,
               MAX(CASE WHEN username = ? THEN 1 ELSE 0 END) AS reacted
        FROM chat_reactions
        WHERE message_id IN ({placeholders})
        GROUP BY message_id, reaction
        """,
        [user, *message_ids],
    ):
        reactions.setdefault(row["message_id"], []).append({
            "reaction": row["reaction"],
            "count": row["count"],
            "reacted": bool(row["reacted"]),
        })
    return [
        _message_dict(
            row,
            read_count=read_counts.get(row["id"], 0),
            is_read=row["id"] in read_ids,
            reactions=reactions.get(row["id"], []),
        )
        for row in rows
    ]


def _mark_conversation_read(
    connection: sqlite3.Connection,
    user: str,
    recipient: str,
    now: float,
) -> None:
    if recipient == GROUP_ID:
        connection.execute(
            """
            INSERT OR IGNORE INTO chat_reads (message_id, username, read_at)
            SELECT id, ?, ? FROM chat_messages
            WHERE recipient = ? AND sender != ? AND expires_at > ?
                AND NOT EXISTS (
                    SELECT 1 FROM chat_reads WHERE message_id = chat_messages.id AND username = ?
                )
            """,
            (user, now, GROUP_ID, user, now, user),
        )
    else:
        connection.execute(
            """
            INSERT OR IGNORE INTO chat_reads (message_id, username, read_at)
            SELECT id, ?, ? FROM chat_messages
            WHERE sender = ? AND recipient = ? AND expires_at > ?
                AND NOT EXISTS (
                    SELECT 1 FROM chat_reads WHERE message_id = chat_messages.id AND username = ?
                )
            """,
            (user, now, recipient, user, now, user),
        )


def _conversation_state(
    connection: sqlite3.Connection,
    user: str,
    recipient: str,
    now: float,
) -> dict:
    if recipient == GROUP_ID:
        typing_rows = connection.execute(
            """
            SELECT username FROM chat_typing
            WHERE recipient = ? AND username != ? AND updated_at >= ?
            ORDER BY username COLLATE NOCASE
            """,
            (GROUP_ID, user, now - TYPING_TTL_SECONDS),
        ).fetchall()
        online_rows = connection.execute(
            "SELECT username FROM chat_presence WHERE username != ? AND last_seen >= ?",
            (user, now - PRESENCE_TTL_SECONDS),
        ).fetchall()
    else:
        typing_rows = connection.execute(
            """
            SELECT username FROM chat_typing
            WHERE username = ? AND recipient = ? AND updated_at >= ?
            """,
            (recipient, user, now - TYPING_TTL_SECONDS),
        ).fetchall()
        online_rows = connection.execute(
            "SELECT username FROM chat_presence WHERE username = ? AND last_seen >= ?",
            (recipient, now - PRESENCE_TTL_SECONDS),
        ).fetchall()
    known_users = ensure_data()["users"]
    return {
        "typing_users": [row["username"] for row in typing_rows if row["username"] in known_users],
        "online_users": [row["username"] for row in online_rows if row["username"] in known_users],
    }


def _read_receipts(
    connection: sqlite3.Connection,
    user: str,
    recipient: str,
    now: float,
) -> list[dict]:
    if recipient == GROUP_ID:
        rows = connection.execute(
            """
            SELECT m.id AS message_id, COUNT(r.username) AS read_count
            FROM chat_messages AS m
            LEFT JOIN chat_reads AS r ON r.message_id = m.id AND r.username != m.sender
            WHERE m.sender = ? AND m.recipient = ? AND m.expires_at > ?
            GROUP BY m.id ORDER BY m.id DESC LIMIT ?
            """,
            (user, GROUP_ID, now, MAX_PAGE_SIZE),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT m.id AS message_id, COUNT(r.username) AS read_count
            FROM chat_messages AS m
            LEFT JOIN chat_reads AS r ON r.message_id = m.id AND r.username != m.sender
            WHERE m.sender = ? AND m.recipient = ? AND m.expires_at > ?
            GROUP BY m.id ORDER BY m.id DESC LIMIT ?
            """,
            (user, recipient, now, MAX_PAGE_SIZE),
        ).fetchall()
    return [{"message_id": row["message_id"], "read_count": row["read_count"]} for row in rows]


def _reaction_updates(
    connection: sqlite3.Connection,
    user: str,
    recipient: str,
    now: float,
) -> list[dict]:
    if recipient == GROUP_ID:
        rows = connection.execute(
            """
            SELECT m.id AS message_id, kinds.reaction, COUNT(r.username) AS count,
                   MAX(CASE WHEN r.username = ? THEN 1 ELSE 0 END) AS reacted
            FROM (
                SELECT id FROM chat_messages
                WHERE recipient = ? AND expires_at > ?
                ORDER BY id DESC LIMIT ?
            ) AS m
            CROSS JOIN (SELECT 'like' AS reaction UNION ALL SELECT 'heart') AS kinds
            LEFT JOIN chat_reactions AS r
                ON r.message_id = m.id AND r.reaction = kinds.reaction
            GROUP BY m.id, kinds.reaction
            ORDER BY m.id, kinds.reaction
            """,
            (user, GROUP_ID, now, MAX_PAGE_SIZE),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT m.id AS message_id, kinds.reaction, COUNT(r.username) AS count,
                   MAX(CASE WHEN r.username = ? THEN 1 ELSE 0 END) AS reacted
            FROM (
                SELECT id FROM chat_messages
                WHERE ((sender = ? AND recipient = ?) OR (sender = ? AND recipient = ?))
                    AND expires_at > ?
                ORDER BY id DESC LIMIT ?
            ) AS m
            CROSS JOIN (SELECT 'like' AS reaction UNION ALL SELECT 'heart') AS kinds
            LEFT JOIN chat_reactions AS r
                ON r.message_id = m.id AND r.reaction = kinds.reaction
            GROUP BY m.id, kinds.reaction
            ORDER BY m.id, kinds.reaction
            """,
            (user, user, recipient, recipient, user, now, MAX_PAGE_SIZE),
        ).fetchall()
    updates: dict[int, list[dict]] = {}
    for row in rows:
        updates.setdefault(row["message_id"], []).append({
            "reaction": row["reaction"],
            "count": row["count"],
            "reacted": bool(row["reacted"]),
        })
    return [{"message_id": message_id, "reactions": values} for message_id, values in updates.items()]


def cleanup_expired(now: float | None = None) -> int:
    current_time = now if now is not None else time.time()
    ensure_schema()
    STORAGE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    STORAGE_DIR.chmod(0o700)
    with connect() as connection:
        expired = connection.execute(
            "SELECT file_key FROM chat_messages WHERE kind = 'file' AND expires_at <= ?",
            (current_time,),
        ).fetchall()
        connection.execute("DELETE FROM chat_messages WHERE expires_at <= ?", (current_time,))
        connection.execute(
            "DELETE FROM chat_favorites WHERE message_id NOT IN (SELECT id FROM chat_messages)"
        )
        connection.execute(
            "DELETE FROM chat_reads WHERE message_id NOT IN (SELECT id FROM chat_messages)"
        )
        connection.execute(
            "DELETE FROM chat_reactions WHERE message_id NOT IN (SELECT id FROM chat_messages)"
        )
        connection.execute("DELETE FROM chat_typing WHERE updated_at < ?", (current_time - TYPING_TTL_SECONDS,))
        connection.execute("DELETE FROM chat_presence WHERE last_seen < ?", (current_time - 90 * 24 * 60 * 60,))
    for row in expired:
        file_key = row["file_key"]
        if file_key and file_key.isalnum():
            (STORAGE_DIR / file_key).unlink(missing_ok=True)
    for temporary in STORAGE_DIR.glob(".upload-*"):
        if temporary.is_file() and current_time - temporary.stat().st_mtime > 24 * 60 * 60:
            temporary.unlink(missing_ok=True)
    return len(expired)


async def cleanup_loop() -> None:
    while True:
        await asyncio.sleep(24 * 60 * 60)
        try:
            removed = await asyncio.to_thread(cleanup_expired)
            if removed:
                print(f"[kyzo] chat cleanup removed {removed} expired files", flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"[kyzo] chat cleanup error: {error}", flush=True)


def _active_file_bytes(connection: sqlite3.Connection, now: float) -> int:
    row = connection.execute(
        "SELECT COALESCE(SUM(file_size), 0) AS total FROM chat_messages "
        "WHERE kind = 'file' AND expires_at > ?",
        (now,),
    ).fetchone()
    return int(row["total"])


@router.get("/api/chat/users")
async def chat_users(user: str = Depends(auth.current_user)):
    users = ensure_data()["users"]
    now = time.time()
    with connect() as connection:
        _touch_presence(connection, user, now)
        online = {
            row["username"]
            for row in connection.execute(
                "SELECT username FROM chat_presence WHERE last_seen >= ?",
                (now - PRESENCE_TTL_SECONDS,),
            )
        }
    return {
        "users": sorted((name for name in users if name != user), key=str.casefold),
        "online_users": sorted((name for name in online if name in users and name != user), key=str.casefold),
    }


@router.get("/api/chat/storage")
async def chat_storage(user: str = Depends(auth.current_user)):
    now = time.time()
    with connect() as connection:
        used = _active_file_bytes(connection, now)
    free = shutil.disk_usage(STORAGE_DIR.parent).free
    available = min(MAX_TOTAL_BYTES - used, max(0, free - MIN_FREE_BYTES))
    return {
        "used_bytes": used,
        "quota_bytes": MAX_TOTAL_BYTES,
        "available_bytes": available,
        "max_file_bytes": MAX_FILE_BYTES,
        "file_retention_days": 7,
        "message_retention_days": 30,
    }


@router.get("/api/chat/conversations/{recipient}")
async def chat_messages(
    recipient: str,
    after_id: int = 0,
    user: str = Depends(auth.current_user),
):
    _checked_room_participant(user, recipient)
    if after_id < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Некорректный номер сообщения")
    now = time.time()
    with connect() as connection:
        _touch_presence(connection, user, now)
        _mark_conversation_read(connection, user, recipient, now)
        if recipient == GROUP_ID:
            if after_id == 0:
                rows = connection.execute(
                    """
                    SELECT m.*, CASE WHEN f.message_id IS NULL THEN 0 ELSE 1 END AS is_favorite
                    FROM (
                        SELECT * FROM chat_messages
                        WHERE recipient = ? ORDER BY id DESC LIMIT ?
                    ) AS m
                    LEFT JOIN chat_favorites AS f
                        ON f.message_id = m.id AND f.username = ?
                    ORDER BY m.id ASC
                    """,
                    (GROUP_ID, MAX_PAGE_SIZE, user),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT m.*, CASE WHEN f.message_id IS NULL THEN 0 ELSE 1 END AS is_favorite
                    FROM chat_messages AS m
                    LEFT JOIN chat_favorites AS f
                        ON f.message_id = m.id AND f.username = ?
                    WHERE m.recipient = ? AND m.id > ?
                    ORDER BY m.id ASC LIMIT ?
                    """,
                    (user, GROUP_ID, after_id, MAX_PAGE_SIZE),
                ).fetchall()
        elif after_id == 0:
            rows = connection.execute(
                """
                SELECT m.*, CASE WHEN f.message_id IS NULL THEN 0 ELSE 1 END AS is_favorite
                FROM (
                    SELECT * FROM chat_messages
                    WHERE ((sender = ? AND recipient = ?) OR (sender = ? AND recipient = ?))
                    ORDER BY id DESC LIMIT ?
                ) AS m
                LEFT JOIN chat_favorites AS f
                    ON f.message_id = m.id AND f.username = ?
                ORDER BY m.id ASC
                """,
                (user, recipient, recipient, user, MAX_PAGE_SIZE, user),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT m.*, CASE WHEN f.message_id IS NULL THEN 0 ELSE 1 END AS is_favorite
                FROM chat_messages AS m
                LEFT JOIN chat_favorites AS f
                    ON f.message_id = m.id AND f.username = ?
                WHERE ((m.sender = ? AND m.recipient = ?) OR (m.sender = ? AND m.recipient = ?))
                    AND m.id > ?
                ORDER BY m.id ASC LIMIT ?
                """,
                (user, user, recipient, recipient, user, after_id, MAX_PAGE_SIZE),
            ).fetchall()
        conversation_state = _conversation_state(connection, user, recipient, now)
        read_receipts = _read_receipts(connection, user, recipient, now)
        reaction_updates = _reaction_updates(connection, user, recipient, now)
        announcements = []
        if recipient == GROUP_ID:
            ann_rows = connection.execute(
                """
                SELECT * FROM chat_messages
                WHERE recipient = ? AND is_announcement = 1 AND expires_at > ?
                ORDER BY id DESC LIMIT 1
                """,
                (GROUP_ID, now),
            ).fetchall()
            announcements = _message_details(ann_rows, user, connection)
        messages = _message_details(rows, user, connection)
    return {
        "messages": messages,
        "announcements": announcements,
        "read_receipts": read_receipts,
        "reaction_updates": reaction_updates,
        **conversation_state,
    }


@router.put("/api/chat/conversations/{recipient}/typing", status_code=status.HTTP_204_NO_CONTENT)
async def set_chat_typing(
    recipient: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    _checked_recipient(user, recipient)
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    typing = payload.get("typing") if isinstance(payload, dict) else None
    if not isinstance(typing, bool):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Ожидался статус ввода")
    now = time.time()
    with connect() as connection:
        if typing:
            connection.execute(
                """
                INSERT INTO chat_typing (username, recipient, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(username, recipient) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (user, recipient, now),
            )
        else:
            connection.execute(
                "DELETE FROM chat_typing WHERE username = ? AND recipient = ?",
                (user, recipient),
            )
    return None


@router.post("/api/chat/conversations/{recipient}", status_code=status.HTTP_201_CREATED)
async def send_chat_message(
    recipient: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    _checked_recipient(user, recipient)
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    body = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(body, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Введите текст сообщения")
    body = body.strip()
    if not body or len(body) > MAX_MESSAGE_LENGTH:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Сообщение должно содержать от 1 до {MAX_MESSAGE_LENGTH} символов",
        )
    now = time.time()
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO chat_messages (sender, recipient, kind, body, created_at, expires_at)
            VALUES (?, ?, 'text', ?, ?, ?)
            """,
            (user, recipient, body, now, now + TEXT_RETENTION_SECONDS),
        )
        item_id = cursor.lastrowid
    destination = "в общий чат" if recipient == GROUP_ID else f"пользователю {recipient}"
    audit.record_request(request, user, "message_sent", f"Сообщение отправлено {destination}")
    try:
        from .main import broadcast_chat_event
        import asyncio
        asyncio.create_task(broadcast_chat_event("message_sent", {
            "id": item_id,
            "sender": user,
            "recipient": recipient,
            "created_at": now,
        }))
    except Exception:
        pass
    return {"id": item_id, "created_at": now}


@router.post("/api/chat/announcements", status_code=status.HTTP_201_CREATED)
async def send_announcement(
    request: Request,
    admin: str = Depends(auth.require_admin),
):
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    body = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(body, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Введите текст объявления")
    body = body.strip()
    if not body or len(body) > MAX_MESSAGE_LENGTH:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Объявление должно содержать от 1 до {MAX_MESSAGE_LENGTH} символов",
        )
    now = time.time()
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO chat_messages (
                sender, recipient, kind, body, is_announcement, created_at, expires_at
            ) VALUES (?, ?, 'text', ?, 1, ?, ?)
            """,
            (admin, GROUP_ID, body, now, now + TEXT_RETENTION_SECONDS),
        )
        item_id = cursor.lastrowid
    audit.record_request(request, admin, "announcement_sent", "Разослано объявление в общий чат")
    try:
        from .main import broadcast_chat_event
        import asyncio
        asyncio.create_task(broadcast_chat_event("message_sent", {
            "id": item_id,
            "sender": admin,
            "recipient": GROUP_ID,
            "created_at": now,
            "is_announcement": True,
        }))
    except Exception:
        pass
    return {"id": item_id, "created_at": now}


@router.get("/api/chat/favorites")
async def favorite_messages(
    after_id: int = 0,
    user: str = Depends(auth.current_user),
):
    if after_id < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Некорректный номер сообщения")
    with connect() as connection:
        if after_id == 0:
            rows = connection.execute(
                """
                SELECT m.*, 1 AS is_favorite
                FROM chat_favorites AS f
                JOIN chat_messages AS m ON m.id = f.message_id
                WHERE f.username = ? AND m.expires_at > ?
                ORDER BY m.id DESC LIMIT ?
                """,
                (user, time.time(), MAX_PAGE_SIZE),
            ).fetchall()
            rows.reverse()
        else:
            rows = connection.execute(
                """
                SELECT m.*, 1 AS is_favorite
                FROM chat_favorites AS f
                JOIN chat_messages AS m ON m.id = f.message_id
                WHERE f.username = ? AND m.id > ? AND m.expires_at > ?
                ORDER BY m.id ASC LIMIT ?
                """,
                (user, after_id, time.time(), MAX_PAGE_SIZE),
            ).fetchall()
        messages = _message_details(rows, user, connection)
    return {"messages": messages, "announcements": []}


@router.put("/api/chat/favorites/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def add_favorite(message_id: int, user: str = Depends(auth.current_user)):
    with connect() as connection:
        message = connection.execute(
            "SELECT sender, recipient, expires_at FROM chat_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        if not message or message["expires_at"] <= time.time():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Сообщение не найдено")
        allowed = (
            message["recipient"] == GROUP_ID
            or user == message["sender"]
            or user == message["recipient"]
        )
        if not allowed:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Сообщение не найдено")
        connection.execute(
            "INSERT OR IGNORE INTO chat_favorites (username, message_id, created_at) VALUES (?, ?, ?)",
            (user, message_id, time.time()),
        )
    try:
        from .main import broadcast_chat_event
        import asyncio
        message = connection.execute(
            "SELECT sender, recipient FROM chat_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        if message:
            asyncio.create_task(broadcast_chat_event("favorite_added", {
                "message_id": message_id,
                "user": user,
                "recipient": message["recipient"],
            }))
    except Exception:
        pass
    return None


@router.delete("/api/chat/favorites/{message_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_favorite(message_id: int, user: str = Depends(auth.current_user)):
    with connect() as connection:
        message = connection.execute(
            "SELECT sender, recipient FROM chat_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        connection.execute(
            "DELETE FROM chat_favorites WHERE username = ? AND message_id = ?",
            (user, message_id),
        )
    try:
        from .main import broadcast_chat_event
        import asyncio
        if message:
            asyncio.create_task(broadcast_chat_event("favorite_removed", {
                "message_id": message_id,
                "user": user,
                "recipient": message["recipient"],
            }))
    except Exception:
        pass
    return None


@router.put("/api/chat/messages/{message_id}/reactions/{reaction}", status_code=status.HTTP_204_NO_CONTENT)
async def add_reaction(
    message_id: int,
    reaction: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    if reaction not in REACTIONS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Реакция не найдена")
    with connect() as connection:
        message = connection.execute(
            "SELECT sender, recipient, expires_at FROM chat_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        if not message or message["expires_at"] <= time.time():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Сообщение не найдено")
        if (
            message["recipient"] != GROUP_ID
            and user not in {message["sender"], message["recipient"]}
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Сообщение не найдено")
        connection.execute(
            """
            INSERT OR IGNORE INTO chat_reactions (message_id, username, reaction, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (message_id, user, reaction, time.time()),
        )
    recipient_for_event = message["recipient"]
    audit.record_request(request, user, "reaction_added", f"Добавлена реакция к сообщению {message_id}")
    try:
        from .main import broadcast_chat_event
        import asyncio
        asyncio.create_task(broadcast_chat_event("reaction_added", {
            "message_id": message_id,
            "reaction": reaction,
            "recipient": recipient_for_event,
        }))
    except Exception:
        pass
    return None


@router.delete(
    "/api/chat/messages/{message_id}/reactions/{reaction}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_reaction(
    message_id: int,
    reaction: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    if reaction not in REACTIONS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Реакция не найдена")
    recipient_for_event = None
    with connect() as connection:
        message = connection.execute(
            "SELECT sender, recipient, expires_at FROM chat_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        if (
            not message
            or message["expires_at"] <= time.time()
            or (
                message["recipient"] != GROUP_ID
                and user not in {message["sender"], message["recipient"]}
            )
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Сообщение не найдено")
        recipient_for_event = message["recipient"]
        connection.execute(
            "DELETE FROM chat_reactions WHERE message_id = ? AND username = ? AND reaction = ?",
            (message_id, user, reaction),
        )
    audit.record_request(request, user, "reaction_removed", f"Убрана реакция с сообщения {message_id}")
    try:
        from .main import broadcast_chat_event
        import asyncio
        if recipient_for_event:
            asyncio.create_task(broadcast_chat_event("reaction_removed", {
                "message_id": message_id,
                "reaction": reaction,
                "recipient": recipient_for_event,
            }))
    except Exception:
        pass
    return None


@router.post("/api/chat/conversations/{recipient}/files", status_code=status.HTTP_201_CREATED)
async def send_chat_file(
    recipient: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    _checked_recipient(user, recipient)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/octet-stream":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Недопустимый формат загрузки")
    raw_name = request.headers.get("x-file-name", "")
    file_name = unquote(raw_name).replace("\\", "/").split("/")[-1]
    file_name = "".join(character for character in file_name if character.isprintable()).strip()
    if not file_name or len(file_name) > MAX_FILENAME_LENGTH:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Некорректное имя файла")
    declared_size = request.headers.get("content-length", "")
    expected_size = int(declared_size) if declared_size.isdigit() else None
    if expected_size is not None and expected_size > MAX_FILE_BYTES:
        async for _ in request.stream():
            pass
        raise HTTPException(CONTENT_TOO_LARGE, "Максимальный размер файла — 50 МБ")

    async with _upload_lock:
        cleanup_expired()
        now = time.time()
        with connect() as connection:
            used = _active_file_bytes(connection, now)
        if expected_size is not None and used + expected_size > MAX_TOTAL_BYTES:
            async for _ in request.stream():
                pass
            raise HTTPException(STORAGE_FULL, "Общее хранилище обмена файлами заполнено")
        if expected_size is not None:
            free = shutil.disk_usage(STORAGE_DIR).free
            if free - expected_size < MIN_FREE_BYTES:
                async for _ in request.stream():
                    pass
                raise HTTPException(STORAGE_FULL, "Недостаточно свободного места на сервере")

        STORAGE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        STORAGE_DIR.chmod(0o700)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".upload-", dir=STORAGE_DIR)
        temporary = Path(temporary_name)
        written = 0
        too_large = False
        try:
            with os.fdopen(descriptor, "wb") as stream:
                async for chunk in request.stream():
                    written += len(chunk)
                    if written > MAX_FILE_BYTES:
                        too_large = True
                    elif not too_large:
                        stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())

            if too_large:
                raise HTTPException(CONTENT_TOO_LARGE, "Максимальный размер файла — 50 МБ")
            if written == 0:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нельзя отправить пустой файл")
            if expected_size is not None and expected_size != written:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "Размер загруженного файла не совпадает")
            if used + written > MAX_TOTAL_BYTES:
                raise HTTPException(STORAGE_FULL, "Общее хранилище обмена файлами заполнено")
            if shutil.disk_usage(STORAGE_DIR).free < MIN_FREE_BYTES:
                raise HTTPException(STORAGE_FULL, "Недостаточно свободного места на сервере")

            file_key = secrets.token_hex(24)
            target = STORAGE_DIR / file_key
            os.chmod(temporary, 0o600)
            temporary.replace(target)
            try:
                with connect() as connection:
                    cursor = connection.execute(
                        """
                        INSERT INTO chat_messages (
                            sender, recipient, kind, file_name, file_size, file_key,
                            created_at, expires_at
                        ) VALUES (?, ?, 'file', ?, ?, ?, ?, ?)
                        """,
                        (
                            user,
                            recipient,
                            file_name,
                            written,
                            file_key,
                            now,
                            now + FILE_RETENTION_SECONDS,
                        ),
                    )
                    item_id = cursor.lastrowid
            except Exception:
                target.unlink(missing_ok=True)
                raise
        finally:
            temporary.unlink(missing_ok=True)

    destination = "в общий чат" if recipient == GROUP_ID else f"пользователю {recipient}"
    audit.record_request(
        request,
        user,
        "file_sent",
        f"Файл передан {destination}: {file_name} ({written} байт)",
    )
    try:
        from .main import broadcast_chat_event
        import asyncio
        asyncio.create_task(broadcast_chat_event("message_sent", {
            "id": item_id,
            "sender": user,
            "recipient": recipient,
            "created_at": now,
            "kind": "file",
            "file_name": file_name,
        }))
    except Exception:
        pass
    return {"id": item_id, "created_at": now, "file_name": file_name, "file_size": written}


@router.get("/api/chat/files/{file_key}")
async def download_chat_file(
    file_key: str,
    request: Request,
    user: str = Depends(auth.current_user),
):
    if len(file_key) != 48 or not file_key.isalnum():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Файл не найден или срок хранения истёк")
    with connect() as connection:
        row = connection.execute(
            """
            SELECT sender, recipient, file_name, expires_at
            FROM chat_messages WHERE kind = 'file' AND file_key = ?
            """,
            (file_key,),
        ).fetchone()
    if (
        not row
        or (
            row["recipient"] != GROUP_ID
            and user not in {row["sender"], row["recipient"]}
        )
        or row["expires_at"] <= time.time()
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Файл не найден или срок хранения истёк")
    file_path = STORAGE_DIR / file_key
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Файл больше не хранится на сервере")
    audit.record_request(request, user, "file_downloaded", f"Скачан файл: {row['file_name']}")
    return FileResponse(
        file_path,
        filename=row["file_name"],
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )
