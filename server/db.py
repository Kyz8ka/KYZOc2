from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .config import BASE

DB_PATH = BASE / "kyzo.db"


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    os.chmod(DB_PATH, 0o600)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{DB_PATH}{suffix}")
        if sidecar.exists():
            os.chmod(sidecar, 0o600)
    return connection


def init_db() -> None:
    with connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metric_samples (
                ts REAL NOT NULL PRIMARY KEY,
                cpu REAL,
                ram REAL,
                swap REAL,
                disk REAL,
                temp REAL,
                load1 REAL,
                net_rx REAL,
                net_tx REAL,
                net_rx_pps REAL,
                net_tx_pps REAL,
                disk_read REAL,
                disk_write REAL
            );

            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                runtime TEXT NOT NULL,
                description TEXT,
                workdir TEXT NOT NULL,
                start_command TEXT NOT NULL,
                port INTEGER,
                status TEXT NOT NULL DEFAULT 'stopped',
                pid INTEGER,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                last_started_at REAL,
                last_error TEXT
            );

            CREATE TABLE IF NOT EXISTS project_env (
                project_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                secret INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (project_id, key),
                FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS deploy_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL,
                ts REAL NOT NULL,
                level TEXT NOT NULL,
                message TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender TEXT NOT NULL,
                recipient TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('text', 'file')),
                body TEXT NOT NULL DEFAULT '',
                file_name TEXT,
                file_size INTEGER,
                file_key TEXT UNIQUE,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS chat_conversation_idx
                ON chat_messages (sender, recipient, id);
            CREATE INDEX IF NOT EXISTS chat_expiration_idx
                ON chat_messages (expires_at);
            """
        )
