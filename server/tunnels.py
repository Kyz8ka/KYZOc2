from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import deploy

POLICY_DIR = Path(__file__).resolve().parent / "tunnel-policies"
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
NGROK_HOST_SUFFIXES = (".ngrok-free.app", ".ngrok.app", ".ngrok.io", ".ngrok.dev")


class TunnelManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, dict] = {}

    def start(self, project_id: str, username: str, password: str) -> dict:
        if not USERNAME_RE.fullmatch(username):
            raise ValueError("Логин для сайта: 3–32 латинских символа, цифры, точка, дефис или подчёркивание")
        if (
            not isinstance(password, str)
            or not 12 <= len(password) <= 128
            or not password.isascii()
            or not all(32 <= ord(character) <= 126 for character in password)
        ):
            raise ValueError("Пароль должен содержать 12–128 печатных ASCII-символов")
        executable = shutil.which("ngrok")
        if not executable:
            raise ValueError("ngrok не установлен. Установите официальный ngrok agent на сервере.")
        if not os.environ.get("NGROK_AUTHTOKEN", "").strip():
            raise ValueError("Задайте NGROK_AUTHTOKEN только в окружении сервера и перезапустите панель.")

        project = deploy.get_project(project_id)
        if not project:
            raise ValueError("Проект не найден")
        if project["kind"] != "website":
            raise ValueError("Публичная ссылка разрешена только для статических сайтов")
        if project["status"] != "running" or not project["port"]:
            raise ValueError("Сначала запустите сайт")
        with self._lock:
            existing = self._sessions.get(project_id)
            if existing and existing["process"].poll() is None:
                return self._snapshot(existing)
            if existing:
                self._sessions.pop(project_id, None)
                self._remove_session(project_id, existing)
            for old_id, old_session in list(self._sessions.items()):
                if old_session["process"].poll() is not None:
                    self._sessions.pop(old_id, None)
                    self._remove_session(old_id, old_session)
            if self._sessions:
                raise ValueError("Одновременно можно публиковать только один сайт")

            if POLICY_DIR.is_symlink():
                raise ValueError("Каталог правил ngrok не должен быть символической ссылкой")
            POLICY_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            POLICY_DIR.chmod(0o700)
            descriptor, path = tempfile.mkstemp(
                prefix=f"{project_id}-",
                suffix=".json",
                dir=POLICY_DIR,
                text=True,
            )
            policy_path = Path(path)
            policy = {
                "on_http_request": [{
                    "actions": [{
                        "type": "basic-auth",
                        "config": {
                            "credentials": [f"{username}:{password}"],
                            "enforce": True,
                        },
                    }],
                }],
            }
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                    json.dump(policy, stream, ensure_ascii=True)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(policy_path, 0o600)
                environment = os.environ.copy()
                process = subprocess.Popen(
                    [
                        executable,
                        "http",
                        f"http://127.0.0.1:{project['port']}",
                        f"--traffic-policy-file={policy_path}",
                        "--log=stdout",
                        "--log-format=json",
                    ],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    env=environment,
                    start_new_session=True,
                    close_fds=True,
                )
            except Exception:
                policy_path.unlink(missing_ok=True)
                raise

            session = {
                "project_id": project_id,
                "process": process,
                "policy_path": policy_path,
                "status": "starting",
                "url": None,
                "error": None,
                "redactions": [f"{username}:{password}", password],
                "started_at": time.time(),
            }
            self._sessions[project_id] = session
            threading.Thread(
                target=self._read_output,
                args=(session,),
                name=f"kyzo-ngrok-{project_id}",
                daemon=True,
            ).start()
            threading.Thread(
                target=self._watch_project,
                args=(project_id, session),
                name=f"kyzo-tunnel-watch-{project_id}",
                daemon=True,
            ).start()
            return self._snapshot(session)

    def stop(self, project_id: str) -> dict:
        with self._lock:
            session = self._sessions.pop(project_id, None)
        if not session:
            return {"status": "stopped", "url": None}
        process = session["process"]
        if process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                process.wait(timeout=2)
        session["policy_path"].unlink(missing_ok=True)
        session["status"] = "stopped"
        session["url"] = None
        return self._snapshot(session)

    def stop_all(self) -> None:
        with self._lock:
            project_ids = list(self._sessions)
        for project_id in project_ids:
            self.stop(project_id)

    def get(self, project_id: str) -> dict:
        with self._lock:
            session = self._sessions.get(project_id)
            if not session:
                return {"status": "stopped", "url": None}
            if session["process"].poll() is not None and session["status"] in {"starting", "active"}:
                session["status"] = "error"
                session["error"] = session["error"] or "ngrok завершил работу"
                session["url"] = None
                session["policy_path"].unlink(missing_ok=True)
            return self._snapshot(session)

    def _watch_project(self, project_id: str, session: dict) -> None:
        while True:
            time.sleep(2)
            with self._lock:
                if self._sessions.get(project_id) is not session:
                    return
                if session["process"].poll() is not None:
                    return
            project = deploy.get_project(project_id)
            if not project or project["status"] != "running":
                self.stop(project_id)
                return

    def _read_output(self, session: dict) -> None:
        output = session["process"].stdout
        if output is None:
            return
        try:
            for raw_line in iter(output.readline, b""):
                line = raw_line.decode("utf-8", errors="replace")
                url = self._public_url(line)
                with self._lock:
                    if self._sessions.get(session["project_id"]) is not session:
                        continue
                    if url:
                        session["url"] = url
                        session["status"] = "active"
                    else:
                        self._remember_error(session, line)
        finally:
            output.close()
        return_code = session["process"].wait()
        with self._lock:
            if self._sessions.get(session["project_id"]) is session:
                if session["status"] in {"starting", "active"}:
                    session["status"] = "error"
                    session["error"] = session["error"] or f"ngrok завершился с кодом {return_code}"
                    session["url"] = None
                session["policy_path"].unlink(missing_ok=True)

    @staticmethod
    def _remember_error(session: dict, line: str) -> None:
        try:
            record = json.loads(line)
        except ValueError:
            return
        if not isinstance(record, dict) or str(record.get("lvl", "")).lower() not in {
            "error", "eror", "critical", "fatal",
        }:
            return
        message = record.get("msg") or record.get("err")
        if not isinstance(message, str):
            return
        for secret in session["redactions"]:
            message = message.replace(secret, "[скрыто]")
        token = os.environ.get("NGROK_AUTHTOKEN", "")
        if token:
            message = message.replace(token, "[скрыто]")
        message = re.sub(r"\s+", " ", message).strip()
        if message:
            session["error"] = f"ngrok: {message[:200]}"

    @staticmethod
    def cleanup_stale_policies() -> int:
        if not POLICY_DIR.exists() or POLICY_DIR.is_symlink():
            return 0
        removed = 0
        for path in POLICY_DIR.glob("*.json"):
            if path.is_file() and not path.is_symlink():
                path.unlink(missing_ok=True)
                removed += 1
        return removed

    @staticmethod
    def _public_url(line: str) -> str | None:
        try:
            record = json.loads(line)
        except ValueError:
            record = {"message": line}
        candidates: list[str] = []
        if isinstance(record, dict):
            for key, value in record.items():
                if key.lower() in {"url", "public_url", "endpoint"} and isinstance(value, str):
                    candidates.append(value)
            candidates.extend(re.findall(r"https://[^\s\"']+", line))
        for candidate in candidates:
            candidate = candidate.rstrip(".,;)")
            parsed = urlsplit(candidate)
            if (
                parsed.scheme == "https"
                and parsed.hostname
                and any(parsed.hostname.endswith(suffix) for suffix in NGROK_HOST_SUFFIXES)
                and not parsed.username
                and not parsed.password
            ):
                return f"https://{parsed.netloc}"
        return None

    @staticmethod
    def _snapshot(session: dict) -> dict:
        return {
            "status": session["status"],
            "url": session["url"],
            "error": session["error"],
            "started_at": session["started_at"],
        }

    @staticmethod
    def _remove_session(project_id: str, session: dict) -> None:
        session["policy_path"].unlink(missing_ok=True)
        if session["process"].poll() is None:
            try:
                session["process"].kill()
            except ProcessLookupError:
                pass


manager = TunnelManager()
