from __future__ import annotations

import json
import os
import secrets
import tempfile
import threading
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA_FILE = BASE / "data.json"
PROJECTS_FILE = BASE / "projects.json"
DATA_LOCK = threading.RLock()

ALLOWED_SERVICES = [
    "nginx", "sshd", "tailscaled", "docker", "cockpit",
    "redis", "postgresql", "cron", "systemd-resolved", "ufw",
]


def load_data() -> dict:
    with DATA_LOCK:
        if DATA_FILE.exists():
            try:
                data = json.loads(DATA_FILE.read_text("utf-8"))
                return data if isinstance(data, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}


def save_data(data: dict) -> None:
    with DATA_LOCK:
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".data-", dir=DATA_FILE.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, DATA_FILE)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def ensure_data() -> dict:
    with DATA_LOCK:
        data = load_data()
        changed = False
        if not data.get("secret_key"):
            data["secret_key"] = secrets.token_urlsafe(40)
            changed = True
        if not isinstance(data.get("users"), dict):
            data["users"] = {}
            changed = True
        if not isinstance(data.get("roles"), dict):
            data["roles"] = {}
            changed = True
        if not isinstance(data.get("session_versions"), dict):
            data["session_versions"] = {}
            changed = True
        roles = data["roles"]
        if data["users"] and not any(roles.get(name) == "admin" for name in data["users"]):
            admin = "admin" if "admin" in data["users"] else next(iter(data["users"]))
            roles[admin] = "admin"
            changed = True
        for username in data["users"]:
            if username not in roles:
                roles[username] = "user"
                changed = True
            if username not in data["session_versions"]:
                data["session_versions"][username] = 0
                changed = True
        for username in list(roles):
            if username not in data["users"]:
                del roles[username]
                changed = True
        for username in list(data["session_versions"]):
            if username not in data["users"]:
                del data["session_versions"][username]
                changed = True
        if changed:
            save_data(data)
        return data


def load_projects() -> list:
    if PROJECTS_FILE.exists():
        try:
            return json.loads(PROJECTS_FILE.read_text("utf-8"))
        except json.JSONDecodeError:
            return []
    return []
