from __future__ import annotations

import os
import re
import secrets
import signal
import shutil
import stat
import tempfile
import threading
import time
import io
import zlib
import zipfile
from pathlib import Path
from pathlib import PurePosixPath

from .config import BASE
from .db import connect, init_db

WORKSPACES = BASE / "workspaces"
MAX_PROJECTS = 12
MAX_PROJECT_LOG_BYTES = 2 * 1024 * 1024
PROJECT_LOG_BACKUPS = 1
WORKSPACE_MAX_BYTES = 6 * 1024 * 1024 * 1024
MAX_PROJECT_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_PROJECT_ARCHIVE_FILES = 500
MAX_PROJECT_ARCHIVE_TOTAL_BYTES = 100 * 1024 * 1024
CACHE_DIRECTORY_NAMES = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
SERVER_ONLY_ENV_VARS = {"NGROK_AUTHTOKEN"}
PROJECT_FILE_BLOCKED_DIRS = {
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".cache",
}
NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$")
_log_lock = threading.Lock()
_project_files_lock = threading.Lock()

TEMPLATES = {
    "telegram-python": {
        "label": "Telegram-бот · Python",
        "runtime": "python",
        "kind": "telegram-bot",
        "description": "Простой polling-бот на python-telegram / requests",
        "start_command": "python3 bot.py",
        "files": {
            "bot.py": '''#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
API = f"https://api.telegram.org/bot{TOKEN}"
STATE = Path(__file__).with_name(".telegram-state.sqlite3")


def call(method: str, **params):
    data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()
    request = urllib.request.Request(f"{API}/{method}", data=data)
    try:
        with urllib.request.urlopen(request, timeout=65) as response:
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        if error.code == 409:
            raise SystemExit("Telegram вернул 409: проверьте webhook и убедитесь, что запущен только один экземпляр бота.")
        raise RuntimeError(f"Telegram HTTP {error.code}") from error
    if not payload.get("ok"):
        if payload.get("error_code") == 409:
            raise SystemExit("Telegram вернул 409: проверьте webhook и убедитесь, что запущен только один экземпляр бота.")
        raise RuntimeError(payload.get("description", "Telegram API вернул ошибку"))
    return payload.get("result")


def load_offset() -> int:
    with sqlite3.connect(STATE) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS bot_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        row = connection.execute("SELECT value FROM bot_state WHERE key = 'offset'").fetchone()
    os.chmod(STATE, 0o600)
    return int(row[0]) if row else 0


def save_offset(offset: int) -> None:
    with sqlite3.connect(STATE) as connection:
        connection.execute(
            "INSERT INTO bot_state (key, value) VALUES ('offset', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(offset),),
        )
    os.chmod(STATE, 0o600)


def main() -> None:
    if not TOKEN:
        raise SystemExit("BOT_TOKEN is not set")
    offset = load_offset()
    webhook_checked = False
    retry_delay = 3
    print("Telegram bot polling started", flush=True)
    while True:
        try:
            if not webhook_checked:
                webhook = call("getWebhookInfo") or {}
                if webhook.get("url"):
                    raise SystemExit("Для polling отключите webhook у этого бота.")
                webhook_checked = True
            updates = call("getUpdates", offset=offset, timeout=50) or []
            retry_delay = 3
            for update in updates:
                next_offset = update["update_id"] + 1
                message = update.get("message") or {}
                chat = message.get("chat") or {}
                text = message.get("text") or ""
                chat_id = chat.get("id")
                if chat_id and text:
                    call("sendMessage", chat_id=chat_id, text=f"KYZO: {text}")
                save_offset(next_offset)
                offset = next_offset
        except urllib.error.URLError as error:
            print(f"Telegram network error: {error.reason}", flush=True)
        except (RuntimeError, ValueError) as error:
            print(f"Telegram error: {error}", flush=True)
        time.sleep(retry_delay)
        retry_delay = min(retry_delay * 2, 30)


if __name__ == "__main__":
    main()
''',
            "requirements.txt": "# optional: add packages here\n",
            "README.md": "Set BOT_TOKEN and start the project from KYZO Deploy.\n",
        },
        "env": {"BOT_TOKEN": {"secret": True, "required": True}},
    },
    "telegram-node": {
        "label": "Telegram-бот · Node.js",
        "runtime": "node",
        "kind": "telegram-bot",
        "description": "Polling-бот на чистом Node.js без тяжёлых зависимостей",
        "start_command": "node bot.js",
        "files": {
            "bot.js": '''const fs = require("node:fs/promises");
const path = require("node:path");

const token = (process.env.BOT_TOKEN || "").trim();
if (!token) {
  console.error("BOT_TOKEN is not set");
  process.exit(1);
}
const api = `https://api.telegram.org/bot${token}`;
const statePath = path.join(__dirname, ".telegram-state.json");
let offset = 0;
let webhookChecked = false;
let retryDelay = 3000;

async function call(method, params = {}) {
  const body = new URLSearchParams(params);
  const response = await fetch(`${api}/${method}`, {
    method: "POST",
    body,
    signal: AbortSignal.timeout(65000)
  });
  const payload = await response.json();
  if (!response.ok || !payload.ok) {
    if (response.status === 409 || payload.error_code === 409) {
      throw new Error("Telegram вернул 409: проверьте webhook и убедитесь, что запущен только один экземпляр бота.");
    }
    throw new Error(payload.description || `Telegram HTTP ${response.status}`);
  }
  return payload.result;
}

async function loadOffset() {
  try {
    const state = JSON.parse(await fs.readFile(statePath, "utf8"));
    return Number.isSafeInteger(state.offset) && state.offset >= 0 ? state.offset : 0;
  } catch (error) {
    if (error.code === "ENOENT") return 0;
    throw error;
  }
}

async function saveOffset(value) {
  const temporary = `${statePath}.tmp`;
  await fs.writeFile(temporary, JSON.stringify({ offset: value }), { mode: 0o600 });
  await fs.rename(temporary, statePath);
}

async function run() {
  offset = await loadOffset();
  console.log("Telegram bot polling started");
  for (;;) {
    try {
      if (!webhookChecked) {
        const webhook = await call("getWebhookInfo");
        if (webhook && webhook.url) {
          throw new Error("Для polling отключите webhook у этого бота.");
        }
        webhookChecked = true;
      }
      const updates = await call("getUpdates", { offset: String(offset), timeout: "50" }) || [];
      retryDelay = 3000;
      for (const update of updates) {
        const nextOffset = update.update_id + 1;
        const message = update.message || {};
        const chatId = message.chat && message.chat.id;
        const text = message.text || "";
        if (chatId && text) {
          await call("sendMessage", { chat_id: String(chatId), text: `KYZO: ${text}` });
        }
        await saveOffset(nextOffset);
        offset = nextOffset;
      }
    } catch (error) {
      console.error("Telegram error:", error.message || error);
      if (String(error.message).includes("409") || String(error.message).includes("webhook")) {
        process.exitCode = 1;
        return;
      }
      await new Promise(resolve => setTimeout(resolve, retryDelay));
      retryDelay = Math.min(retryDelay * 2, 30000);
    }
  }
}

run().catch(error => {
  console.error("Telegram startup error:", error.message || error);
  process.exitCode = 1;
});
''',
            "package.json": '{\n  "name": "kyzo-telegram-bot",\n  "private": true,\n  "type": "commonjs"\n}\n',
            "README.md": "Set BOT_TOKEN and start the project from KYZO Deploy.\n",
        },
        "env": {"BOT_TOKEN": {"secret": True, "required": True}},
    },
    "static-site": {
        "label": "Статический сайт",
        "runtime": "python",
        "kind": "website",
        "description": "Простой HTTP-сервер для статики на выбранном порту",
        "start_command": "python3 -m http.server {port} --bind 127.0.0.1",
        "default_port": 8088,
        "files": {
            "index.html": """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>KYZO Site</title>
<style>body{font-family:system-ui;background:#111;color:#eee;display:grid;place-items:center;min-height:100vh;margin:0}
main{max-width:40rem;padding:2rem}h1{letter-spacing:.08em}</style></head>
<body><main><h1>KYZO Site</h1><p>Сайт развёрнут через KYZO Deploy. Замените файлы в каталоге проекта.</p></main></body></html>
""",
            "README.md": "Static files are served on 127.0.0.1:<port>. Put Nginx/Tailscale in front for remote access.\n",
        },
        "env": {},
    },
    "python-api": {
        "label": "Python API",
        "runtime": "python",
        "kind": "api",
        "description": "Лёгкий HTTP API на стандартной библиотеке",
        "start_command": "python3 app.py",
        "default_port": 8090,
        "files": {
            "app.py": '''#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8090"))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = json.dumps({"ok": True, "service": "kyzo-python-api", "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):  # noqa: A003
        print("%s - %s" % (self.address_string(), format % args), flush=True)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"listening on 127.0.0.1:{PORT}", flush=True)
    server.serve_forever()
''',
            "README.md": "Set PORT if needed. Bind is localhost only — publish via Nginx/Tailscale.\n",
        },
        "env": {"PORT": {"secret": False, "required": False}},
    },
}


def ensure() -> None:
    init_db()
    WORKSPACES.mkdir(parents=True, exist_ok=True)


def templates() -> list[dict]:
    return [
        {
            "id": key,
            "label": value["label"],
            "runtime": value["runtime"],
            "kind": value["kind"],
            "description": value["description"],
            "default_port": value.get("default_port"),
            "env": [
                {"key": env_key, "secret": meta.get("secret", False), "required": meta.get("required", False)}
                for env_key, meta in value.get("env", {}).items()
            ],
        }
        for key, value in TEMPLATES.items()
    ]


def list_projects() -> list[dict]:
    ensure()
    with connect() as connection:
        rows = connection.execute("SELECT * FROM projects ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            project = _project_dict(row)
            _refresh_status(connection, project)
            result.append(_public_project(project, connection))
        return result


def get_project(project_id: str) -> dict | None:
    ensure()
    with connect() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            return None
        project = _project_dict(row)
        _refresh_status(connection, project)
        return _public_project(project, connection, include_env=True)


def create_project(payload: dict) -> dict:
    ensure()
    name = str(payload.get("name", "")).strip()
    template_id = str(payload.get("template", "")).strip()
    description = str(payload.get("description", "")).strip()
    env_values = payload.get("env") if isinstance(payload.get("env"), dict) else {}
    port = payload.get("port")

    if not NAME_RE.match(name):
        raise ValueError("Имя проекта: латиница, цифры, ._- , до 48 символов")
    template = TEMPLATES.get(template_id)
    if not template:
        raise ValueError("Неизвестный шаблон")

    with connect() as connection:
        count = connection.execute("SELECT COUNT(*) AS c FROM projects").fetchone()["c"]
        if count >= MAX_PROJECTS:
            raise ValueError(f"Лимит проектов: {MAX_PROJECTS}")
        exists = connection.execute("SELECT 1 FROM projects WHERE name = ?", (name,)).fetchone()
        if exists:
            raise ValueError("Проект с таким именем уже есть")

        for key, meta in template.get("env", {}).items():
            if meta.get("required") and not str(env_values.get(key, "")).strip():
                raise ValueError(f"Нужно указать {key}")

        project_id = secrets.token_hex(8)
        workdir = WORKSPACES / project_id
        workdir.mkdir(parents=True, exist_ok=False)
        for filename, content in template["files"].items():
            target = workdir / filename
            target.write_text(content, encoding="utf-8")

        resolved_port = None
        if template.get("default_port") is not None or port is not None:
            try:
                resolved_port = int(port if port is not None else template.get("default_port"))
            except (TypeError, ValueError) as error:
                raise ValueError("Некорректный порт") from error
            if resolved_port < 1024 or resolved_port > 65535:
                raise ValueError("Порт должен быть в диапазоне 1024–65535")

        start_command = template["start_command"].format(port=resolved_port or 0)
        now = time.time()
        connection.execute(
            """
            INSERT INTO projects (
                id, name, kind, runtime, description, workdir, start_command, port,
                status, pid, created_at, updated_at, last_started_at, last_error
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'stopped', NULL, ?, ?, NULL, NULL)
            """,
            (
                project_id,
                name,
                template["kind"],
                template["runtime"],
                description or template["description"],
                str(workdir),
                start_command,
                resolved_port,
                now,
                now,
            ),
        )

        for key, meta in template.get("env", {}).items():
            value = str(env_values.get(key, "")).strip()
            if key == "PORT" and resolved_port is not None and not value:
                value = str(resolved_port)
            if not value:
                continue
            connection.execute(
                "INSERT INTO project_env (project_id, key, value, secret) VALUES (?, ?, ?, ?)",
                (project_id, key, value, 1 if meta.get("secret") else 0),
            )
        if resolved_port is not None:
            connection.execute(
                "INSERT OR REPLACE INTO project_env (project_id, key, value, secret) VALUES (?, 'PORT', ?, 0)",
                (project_id, str(resolved_port)),
            )
        _event(connection, project_id, "info", "Проект создан")

    return get_project(project_id) or {"id": project_id}


def start_project(project_id: str) -> dict:
    return _start_with_argv(project_id)


def _start_with_argv(project_id: str) -> dict:
    import shlex
    import subprocess

    ensure()
    with connect() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise ValueError("Проект не найден")
        project = _project_dict(row)
        _refresh_status(connection, project)
        if project["status"] == "running" and project.get("pid"):
            return _public_project(project, connection, include_env=True)

        argv = shlex.split(project["start_command"])
        if not argv:
            raise ValueError("Пустая команда запуска")
        # Only allow known interpreters / binaries from PATH basename whitelist
        binary = Path(argv[0]).name
        if binary not in {"python3", "python", "node", "nodejs"}:
            raise ValueError("Команда запуска не разрешена")

        env = os.environ.copy()
        env.pop("NGROK_AUTHTOKEN", None)
        for item in connection.execute(
            "SELECT key, value FROM project_env WHERE project_id = ?",
            (project_id,),
        ):
            if item["key"] not in SERVER_ONLY_ENV_VARS:
                env[item["key"]] = item["value"]

        log_path = Path(project["workdir"]) / "kyzo.log"
        _append_project_log(log_path, f"\n--- start {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n".encode())
        process = subprocess.Popen(
            argv,
            cwd=project["workdir"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        if process.stdout is None:
            process.terminate()
            raise RuntimeError("Не удалось открыть поток журнала проекта")
        threading.Thread(
            target=_pump_project_log,
            args=(process.stdout, log_path, process, project_id),
            name=f"kyzo-log-{project_id}",
            daemon=True,
        ).start()

        now = time.time()
        connection.execute(
            """
            UPDATE projects
            SET status = 'running', pid = ?, last_started_at = ?, updated_at = ?, last_error = NULL
            WHERE id = ?
            """,
            (process.pid, now, now, project_id),
        )
        _event(connection, project_id, "info", f"Запущен pid={process.pid}")
        project = _project_dict(
            connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        )
        return _public_project(project, connection, include_env=True)


def stop_project(project_id: str) -> dict:
    ensure()
    with connect() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise ValueError("Проект не найден")
        project = _project_dict(row)
        pid = project.get("pid")
        if pid and project["status"] == "running":
            connection.execute(
                "UPDATE projects SET status = 'stopping', updated_at = ? WHERE id = ? AND pid = ?",
                (time.time(), project_id, pid),
            )
    if pid:
        _terminate_pid(pid)
    with connect() as connection:
        connection.execute(
            "UPDATE projects SET status = 'stopped', pid = NULL, updated_at = ?, last_error = NULL WHERE id = ?",
            (time.time(), project_id),
        )
        _event(connection, project_id, "info", "Остановлен")
        project = _project_dict(
            connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        )
        return _public_project(project, connection, include_env=True)


def stop_all_projects() -> int:
    ensure()
    with connect() as connection:
        rows = connection.execute(
            "SELECT id, pid FROM projects WHERE status IN ('running', 'stopping') AND pid IS NOT NULL"
        ).fetchall()
        now = time.time()
        for row in rows:
            connection.execute(
                "UPDATE projects SET status = 'stopping', updated_at = ? WHERE id = ? AND pid = ?",
                (now, row["id"], row["pid"]),
            )
    project_pids = {int(row["pid"]) for row in rows}
    for pid in project_pids:
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            continue
        except PermissionError:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                continue
    pending = project_pids
    deadline = time.time() + 3
    while pending and time.time() < deadline:
        pending = {pid for pid in pending if _pid_alive(pid)}
        if pending:
            time.sleep(0.1)
    for pid in pending:
        try:
            os.killpg(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    with connect() as connection:
        for row in rows:
            connection.execute(
                """
                UPDATE projects
                SET status = 'stopped', pid = NULL, updated_at = ?, last_error = NULL
                WHERE id = ? AND pid = ?
                """,
                (time.time(), row["id"], row["pid"]),
            )
            _event(connection, row["id"], "info", "Остановлен при завершении панели")
    return len(rows)


def restart_project(project_id: str) -> dict:
    stop_project(project_id)
    time.sleep(0.4)
    return _start_with_argv(project_id)


def delete_project(project_id: str) -> dict:
    ensure()
    stop_project(project_id)
    with connect() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise ValueError("Проект не найден")
        workdir = Path(row["workdir"])
        connection.execute("DELETE FROM project_env WHERE project_id = ?", (project_id,))
        connection.execute("DELETE FROM deploy_events WHERE project_id = ?", (project_id,))
        connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    if workdir.exists() and WORKSPACES in workdir.resolve().parents:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)
    return {"ok": True, "id": project_id}


def project_logs(project_id: str, lines: int = 120) -> dict:
    ensure()
    lines = max(10, min(int(lines), 500))
    with connect() as connection:
        row = connection.execute("SELECT workdir, name FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise ValueError("Проект не найден")
    log_path = Path(row["workdir"]) / "kyzo.log"
    if not log_path.exists():
        return {"project_id": project_id, "name": row["name"], "lines": [], "available": False}
    log_files = [log_path.with_name(f"{log_path.name}.{index}") for index in range(PROJECT_LOG_BACKUPS, 0, -1)]
    log_files.append(log_path)
    content = []
    for path in log_files:
        if path.is_file():
            content.extend(path.read_text("utf-8", errors="replace").splitlines())
    content = content[-lines:]
    # Never leak secrets that might have been echoed
    redacted = [_redact_line(line) for line in content]
    return {"project_id": project_id, "name": row["name"], "lines": redacted, "available": True}


def list_project_files(project_id: str) -> list[dict]:
    root = _project_workdir(project_id)
    files = []
    for current, directories, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if name not in PROJECT_FILE_BLOCKED_DIRS
            and not name.startswith(".kyzo-extract-")
            and not (current_path / name).is_symlink()
        ]
        for name in filenames:
            path = current_path / name
            if (
                path.is_symlink()
                or name == "kyzo.log"
                or name.startswith("kyzo.log.")
                or name.startswith(".telegram-state")
            ):
                continue
            try:
                relative = path.relative_to(root).as_posix()
                stat_result = path.stat()
            except OSError:
                continue
            files.append({
                "path": relative,
                "size": stat_result.st_size,
                "modified_at": stat_result.st_mtime,
            })
            if len(files) >= 1000:
                return sorted(files, key=lambda item: item["path"].casefold())
    return sorted(files, key=lambda item: item["path"].casefold())


def project_file_path(project_id: str, relative_path: str) -> Path:
    root = _project_workdir(project_id)
    safe_parts = _project_path_parts(relative_path)
    target = root.joinpath(*safe_parts)
    _reject_symlink_components(root, target)
    try:
        resolved = target.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ValueError("Файл не найден") from error
    if root not in resolved.parents or not resolved.is_file():
        raise ValueError("Файл не найден")
    return resolved


def upload_project_archive(project_id: str, archive_data: bytes) -> dict:
    if not archive_data:
        raise ValueError("ZIP-архив пуст")
    if len(archive_data) > MAX_PROJECT_ARCHIVE_BYTES:
        raise ValueError("Размер ZIP-архива не должен превышать 25 МБ")
    root = _project_workdir(project_id)
    with _project_files_lock:
        try:
            archive = zipfile.ZipFile(io.BytesIO(archive_data))
        except (OSError, zipfile.BadZipFile) as error:
            raise ValueError("Не удалось прочитать ZIP-архив") from error
        with archive:
            entries = []
            seen_paths = set()
            total_size = 0
            archive_entries = archive.infolist()
            if len(archive_entries) > MAX_PROJECT_ARCHIVE_FILES * 2:
                raise ValueError("В архиве слишком много элементов")
            for info in archive_entries:
                name = info.filename.rstrip("/") if info.is_dir() else info.filename
                parts = _project_path_parts(name)
                relative = PurePosixPath(*parts).as_posix()
                mode = info.external_attr >> 16
                file_type = stat.S_IFMT(mode)
                if file_type not in {0, stat.S_IFREG, stat.S_IFDIR}:
                    raise ValueError("Архив содержит ссылку или специальный файл")
                if info.is_dir():
                    if file_type not in {0, stat.S_IFDIR}:
                        raise ValueError("Архив содержит ссылку или специальный файл")
                    continue
                if file_type == stat.S_IFDIR:
                    raise ValueError("Архив содержит ссылку или специальный файл")
                if relative in seen_paths:
                    raise ValueError("В архиве есть повторяющиеся пути")
                seen_paths.add(relative)
                if info.flag_bits & 0x1:
                    raise ValueError("Зашифрованные ZIP-архивы не поддерживаются")
                if info.file_size > MAX_PROJECT_ARCHIVE_TOTAL_BYTES:
                    raise ValueError("Файл в архиве превышает допустимый размер")
                total_size += info.file_size
                if total_size > MAX_PROJECT_ARCHIVE_TOTAL_BYTES:
                    raise ValueError("Распакованный архив не должен превышать 100 МБ")
                if info.compress_size and info.file_size > info.compress_size * 1000:
                    raise ValueError("Архив содержит подозрительно сжатый файл")
                entries.append((info, relative))
                if len(entries) > MAX_PROJECT_ARCHIVE_FILES:
                    raise ValueError("В архиве слишком много файлов")

            if not entries:
                raise ValueError("В архиве нет файлов")
            if shutil.disk_usage(root).free < total_size + 512 * 1024 * 1024:
                raise ValueError("На сервере недостаточно свободного места для распаковки архива")
            for _, relative in entries:
                parts = relative.split("/")
                if any("/".join(parts[:index]) in seen_paths for index in range(1, len(parts))):
                    raise ValueError("Путь файла конфликтует с другим файлом в архиве")
                target = root.joinpath(*parts)
                _reject_symlink_components(root, target)
                if target.exists() and not target.is_file():
                    raise ValueError("Путь архива конфликтует с каталогом проекта")

            staging_root = Path(tempfile.mkdtemp(prefix=".kyzo-extract-", dir=WORKSPACES))
            staged_files = []
            actual_total = 0
            try:
                for info, relative in entries:
                    staged = staging_root.joinpath(*relative.split("/"))
                    staged.parent.mkdir(parents=True, exist_ok=True)
                    actual_size = 0
                    with archive.open(info) as source, staged.open("xb") as target:
                        while chunk := source.read(64 * 1024):
                            actual_size += len(chunk)
                            actual_total += len(chunk)
                            if actual_size > info.file_size or actual_total > MAX_PROJECT_ARCHIVE_TOTAL_BYTES:
                                raise ValueError("Распакованный архив превышает допустимый размер")
                            target.write(chunk)
                    if actual_size != info.file_size:
                        raise ValueError("Размер файла в архиве не совпадает с объявленным")
                    os.chmod(staged, 0o600)
                    staged_files.append((staged, relative))

                for staged, relative in staged_files:
                    destination = root.joinpath(*relative.split("/"))
                    _reject_symlink_components(root, destination)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(staged, destination)
            except (OSError, RuntimeError, NotImplementedError, EOFError, zlib.error, zipfile.BadZipFile) as error:
                raise ValueError("Не удалось безопасно распаковать ZIP-архив") from error
            finally:
                shutil.rmtree(staging_root, ignore_errors=True)
    return {"files_uploaded": len(entries), "bytes_uploaded": actual_total}


def _project_workdir(project_id: str) -> Path:
    ensure()
    with connect() as connection:
        row = connection.execute(
            "SELECT workdir FROM projects WHERE id = ?",
            (project_id,),
        ).fetchone()
    if not row:
        raise ValueError("Проект не найден")
    workspaces_root = WORKSPACES.resolve()
    raw_path = Path(row["workdir"])
    if raw_path.is_symlink():
        raise ValueError("Каталог проекта недоступен")
    try:
        root = raw_path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ValueError("Каталог проекта недоступен") from error
    if root.parent != workspaces_root or not root.is_dir():
        raise ValueError("Каталог проекта недоступен")
    return root


def _project_path_parts(relative_path: str) -> tuple[str, ...]:
    if (
        not isinstance(relative_path, str)
        or not relative_path
        or len(relative_path) > 1024
        or "\x00" in relative_path
        or "\\" in relative_path
        or relative_path.startswith("/")
        or not relative_path.isprintable()
    ):
        raise ValueError("Некорректный путь файла")
    parts = relative_path.split("/")
    if any(part in {"", ".", ".."} or ":" in part or len(part) > 255 for part in parts):
        raise ValueError("Некорректный путь файла")
    if any(
        part in PROJECT_FILE_BLOCKED_DIRS
        or part.startswith(".kyzo-extract-")
        for part in parts
    ):
        raise ValueError("Системные каталоги проекта недоступны")
    if (
        parts[-1] == "kyzo.log"
        or parts[-1].startswith("kyzo.log.")
    ):
        raise ValueError("Журналы доступны в разделе «Логи»")
    if parts[-1].startswith(".telegram-state"):
        raise ValueError("Системные файлы проекта недоступны")
    return tuple(parts)


def _reject_symlink_components(root: Path, target: Path) -> None:
    try:
        relative = target.relative_to(root)
    except ValueError as error:
        raise ValueError("Путь выходит за пределы проекта") from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Символические ссылки недоступны")


def _append_project_log(log_path: Path, chunk: bytes) -> None:
    if not chunk:
        return
    with _log_lock:
        if log_path.is_file() and log_path.stat().st_size + len(chunk) > MAX_PROJECT_LOG_BYTES:
            for index in range(PROJECT_LOG_BACKUPS, 0, -1):
                source = log_path.with_name(f"{log_path.name}.{index - 1}") if index > 1 else log_path
                target = log_path.with_name(f"{log_path.name}.{index}")
                if source.exists():
                    if target.exists():
                        target.unlink()
                    source.replace(target)
                    os.chmod(target, 0o600)
        with log_path.open("ab") as stream:
            stream.write(chunk)
        os.chmod(log_path, 0o600)


def _pump_project_log(output, log_path: Path, process, project_id: str) -> None:
    try:
        while chunk := output.read1(8192):
            _append_project_log(log_path, chunk)
    finally:
        output.close()
    return_code = process.wait()
    with connect() as connection:
        row = connection.execute(
            "SELECT status FROM projects WHERE id = ? AND pid = ?",
            (project_id, process.pid),
        ).fetchone()
        if not row or row["status"] != "running":
            return
        message = (
            "Процесс завершился"
            if return_code == 0
            else f"Процесс завершился с кодом {return_code}"
        )
        connection.execute(
            """
            UPDATE projects
            SET status = 'stopped', pid = NULL, updated_at = ?, last_error = ?
            WHERE id = ? AND pid = ? AND status = 'running'
            """,
            (time.time(), None if return_code == 0 else message, project_id, process.pid),
        )
        _event(connection, project_id, "info" if return_code == 0 else "warning", message)


def cleanup_logs() -> int:
    trimmed = 0
    for workspace in WORKSPACES.iterdir():
        if not workspace.is_dir() or workspace.is_symlink():
            continue
        for name in ("kyzo.log.1", "kyzo.log"):
            path = workspace / name
            if not path.is_file() or path.is_symlink() or path.stat().st_size <= MAX_PROJECT_LOG_BYTES:
                continue
            with path.open("rb") as source:
                source.seek(-MAX_PROJECT_LOG_BYTES, os.SEEK_END)
                tail = source.read(MAX_PROJECT_LOG_BYTES)
            with tempfile.NamedTemporaryFile(dir=workspace, prefix=".kyzo-log-", delete=False) as target:
                target.write(tail)
                temporary = Path(target.name)
            os.chmod(temporary, 0o600)
            temporary.replace(path)
            trimmed += 1
    return trimmed


def _directory_size(root: Path) -> int:
    total = 0
    pending = [root]
    while pending:
        current = pending.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                elif entry.is_file(follow_symlinks=False):
                    total += entry.stat(follow_symlinks=False).st_size
    return total


def _cache_directories(workspace: Path) -> list[Path]:
    candidates = []
    pending = [workspace]
    while pending:
        current = pending.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                    continue
                child = Path(entry.path)
                if entry.name in CACHE_DIRECTORY_NAMES or (
                    entry.name == ".cache" and current.name == "node_modules"
                ):
                    candidates.append(child)
                else:
                    pending.append(child)
    return candidates


def cleanup_workspace_caches() -> dict[str, int | bool]:
    WORKSPACES.mkdir(parents=True, exist_ok=True)
    before_bytes = sum(
        _directory_size(workspace)
        for workspace in WORKSPACES.iterdir()
        if workspace.is_dir() and not workspace.is_symlink()
    )
    if before_bytes <= WORKSPACE_MAX_BYTES:
        return {
            "triggered": False,
            "before_bytes": before_bytes,
            "after_bytes": before_bytes,
            "removed_bytes": 0,
        }

    for workspace in WORKSPACES.iterdir():
        if not workspace.is_dir() or workspace.is_symlink():
            continue
        root = workspace.resolve()
        for cache in _cache_directories(root):
            if cache.is_symlink() or root not in cache.resolve().parents:
                continue
            shutil.rmtree(cache)

    after_bytes = sum(
        _directory_size(workspace)
        for workspace in WORKSPACES.iterdir()
        if workspace.is_dir() and not workspace.is_symlink()
    )
    return {
        "triggered": True,
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "removed_bytes": max(0, before_bytes - after_bytes),
    }


def _redact_line(line: str) -> str:
    return re.sub(r"(BOT_TOKEN|TOKEN|SECRET|PASSWORD)\s*[:=]\s*\S+", r"\1=***", line, flags=re.I)


def _terminate_pid(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except PermissionError:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    deadline = time.time() + 3
    while time.time() < deadline:
        if not _pid_alive(pid):
            return
        time.sleep(0.1)
    try:
        os.killpg(pid, signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _refresh_status(connection, project: dict) -> None:
    pid = project.get("pid")
    if project.get("status") == "running" and pid and not _pid_alive(int(pid)):
        connection.execute(
            "UPDATE projects SET status = 'stopped', pid = NULL, updated_at = ?, last_error = ? WHERE id = ?",
            (time.time(), "Процесс завершился", project["id"]),
        )
        project["status"] = "stopped"
        project["pid"] = None
        project["last_error"] = "Процесс завершился"


def _project_dict(row) -> dict:
    return {key: row[key] for key in row.keys()}


def _public_project(project: dict, connection, include_env: bool = False) -> dict:
    data = {
        "id": project["id"],
        "name": project["name"],
        "kind": project["kind"],
        "runtime": project["runtime"],
        "description": project["description"],
        "port": project["port"],
        "status": project["status"],
        "pid": project["pid"],
        "created_at": project["created_at"],
        "updated_at": project["updated_at"],
        "last_started_at": project["last_started_at"],
        "last_error": project["last_error"],
        "start_command": project["start_command"],
    }
    if include_env:
        env_rows = connection.execute(
            "SELECT key, secret FROM project_env WHERE project_id = ?",
            (project["id"],),
        ).fetchall()
        data["env"] = [
            {"key": item["key"], "secret": bool(item["secret"]), "set": True}
            for item in env_rows
        ]
    return data


def _event(connection, project_id: str, level: str, message: str) -> None:
    connection.execute(
        "INSERT INTO deploy_events (project_id, ts, level, message) VALUES (?, ?, ?, ?)",
        (project_id, time.time(), level, message),
    )
