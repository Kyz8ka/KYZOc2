from __future__ import annotations

import os
import time
from typing import Any

from . import metrics
from .db import connect, init_db

# Retention buckets (seconds)
WINDOW_5M = 5 * 60
WINDOW_1H = 60 * 60
WINDOW_24H = 24 * 60 * 60

# Downsample steps outside the densest window
STEP_1H = 30
STEP_24H = 300

COLLECT_INTERVAL = min(300.0, max(10.0, float(os.environ.get("KYZO_COLLECT_INTERVAL", "15"))))


def ensure() -> None:
    init_db()


def record_sample(sample: dict[str, Any] | None = None) -> dict[str, Any]:
    data = sample or _collect_sample()
    with connect() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO metric_samples (
                ts, cpu, ram, swap, disk, temp, load1,
                net_rx, net_tx, net_rx_pps, net_tx_pps, disk_read, disk_write
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data["ts"],
                data.get("cpu"),
                data.get("ram"),
                data.get("swap"),
                data.get("disk"),
                data.get("temp"),
                data.get("load1"),
                data.get("net_rx"),
                data.get("net_tx"),
                data.get("net_rx_pps"),
                data.get("net_tx_pps"),
                data.get("disk_read"),
                data.get("disk_write"),
            ),
        )
        _prune(connection)
    return data


def _collect_sample() -> dict[str, Any]:
    overview = metrics.overview()
    network = metrics.network()
    primary = network.get("primary") or {}
    disk_io = overview.get("disk_io") or {}
    load = overview.get("load") or [None, None, None]
    return {
        "ts": time.time(),
        "cpu": overview.get("cpu_percent"),
        "ram": (overview.get("ram") or {}).get("percent"),
        "swap": (overview.get("swap") or {}).get("percent"),
        "disk": (overview.get("disk") or {}).get("percent"),
        "temp": overview.get("temp"),
        "load1": load[0] if load else None,
        "net_rx": primary.get("receive_rate"),
        "net_tx": primary.get("send_rate"),
        "net_rx_pps": primary.get("receive_packets_rate"),
        "net_tx_pps": primary.get("send_packets_rate"),
        "disk_read": disk_io.get("read_bytes_rate"),
        "disk_write": disk_io.get("write_bytes_rate"),
    }


def _prune(connection) -> None:
    now = time.time()
    # Drop anything older than 24h
    connection.execute("DELETE FROM metric_samples WHERE ts < ?", (now - WINDOW_24H,))

    # Thin 1h–24h to ~5 minute steps
    rows = connection.execute(
        "SELECT ts FROM metric_samples WHERE ts < ? AND ts >= ? ORDER BY ts",
        (now - WINDOW_1H, now - WINDOW_24H),
    ).fetchall()
    _thin(connection, [row["ts"] for row in rows], STEP_24H)

    # Thin 5m–1h to ~30 second steps
    rows = connection.execute(
        "SELECT ts FROM metric_samples WHERE ts < ? AND ts >= ? ORDER BY ts",
        (now - WINDOW_5M, now - WINDOW_1H),
    ).fetchall()
    _thin(connection, [row["ts"] for row in rows], STEP_1H)


def _thin(connection, timestamps: list[float], step: float) -> None:
    if not timestamps:
        return
    keep = timestamps[0]
    drop: list[float] = []
    for ts in timestamps[1:]:
        if ts - keep < step:
            drop.append(ts)
        else:
            keep = ts
    if drop:
        connection.executemany("DELETE FROM metric_samples WHERE ts = ?", [(ts,) for ts in drop])


def query(range_key: str = "5m", fields: list[str] | None = None) -> dict[str, Any]:
    windows = {
        "5m": WINDOW_5M,
        "1h": WINDOW_1H,
        "24h": WINDOW_24H,
    }
    if range_key not in windows:
        range_key = "5m"
    since = time.time() - windows[range_key]
    allowed = {
        "cpu", "ram", "swap", "disk", "temp", "load1",
        "net_rx", "net_tx", "net_rx_pps", "net_tx_pps", "disk_read", "disk_write",
    }
    selected = [name for name in (fields or ["cpu", "ram", "net_rx", "net_tx"]) if name in allowed]
    if not selected:
        selected = ["cpu", "ram"]

    columns = ", ".join(["ts"] + selected)
    with connect() as connection:
        rows = connection.execute(
            f"SELECT {columns} FROM metric_samples WHERE ts >= ? ORDER BY ts",
            (since,),
        ).fetchall()

    points = []
    for row in rows:
        point = {"ts": row["ts"]}
        for name in selected:
            point[name] = row[name]
        points.append(point)

    return {
        "range": range_key,
        "since": since,
        "count": len(points),
        "fields": selected,
        "points": points,
        "collected_at": time.time(),
    }
