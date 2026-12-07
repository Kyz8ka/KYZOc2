from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import re
import threading
import time
from collections import deque
from math import ceil
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from . import audit
from .config import DATA_LOCK, ensure_data, save_data

router = APIRouter()

SESSION_TTL = 30 * 24 * 3600
ITERATIONS = 200_000
LOGIN_WINDOW = 15 * 60
LOGIN_LIMIT = 5
MAX_TRACKED_LOGINS = 4096
MAX_LOGIN_BODY_BYTES = 8192
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
PASSWORD_MIN_LENGTH = 12
UNPROCESSABLE_STATUS = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
_LOGIN_LOCK = threading.Lock()
_LOGIN_FAILURES: dict[tuple[str, str], tuple[deque[float], float]] = {}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS, 32)
    return f"pbkdf2_sha256${ITERATIONS}${_b64(salt)}${_b64(derived)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b, hash_b = stored.split("$")
        iterations = int(iters)
        if algo != "pbkdf2_sha256" or not ITERATIONS <= iterations <= 1_000_000:
            return False
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), _unb64(salt_b), iterations, 32)
        return hmac.compare_digest(_b64(derived), hash_b)
    except Exception:
        return False


def _sign(payload: dict) -> str:
    secret = ensure_data()["secret_key"].encode("utf-8")
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64(sig)}"


def _verify(token: str) -> dict | None:
    if len(token) > 2048:
        return None
    secret = ensure_data()["secret_key"].encode("utf-8")
    try:
        body, sig = token.split(".", 1)
        expected = hmac.new(secret, body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64(expected), sig):
            return None
        payload = json.loads(_unb64(body))
        if float(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except Exception:
        return None


def current_user(request: Request) -> str:
    token = request.cookies.get("kyzo_session")
    payload = _verify(token) if token else None
    if not payload:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    username = payload.get("u")
    data = ensure_data()
    if not isinstance(username, str) or username not in data["users"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    if payload.get("v", 0) != data.get("session_versions", {}).get(username, 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not authenticated")
    return username


def require_admin(user: str = Depends(current_user)) -> str:
    if ensure_data()["roles"].get(user) != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin access required")
    return user


def set_password(username: str, password: str) -> None:
    with DATA_LOCK:
        data = ensure_data()
        data["users"][username] = hash_password(password)
        data["roles"].setdefault(username, "user")
        versions = data.setdefault("session_versions", {})
        versions[username] = versions.get(username, 0) + 1
        save_data(data)


def set_admin_password(
    username: str,
    password: str,
    *,
    allow_short_password: bool = False,
) -> None:
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("invalid username")
    minimum_length = PASSWORD_MIN_LENGTH - 1 if allow_short_password else PASSWORD_MIN_LENGTH
    if len(password) < minimum_length or len(password) > 128:
        raise ValueError(f"password must contain {minimum_length} to 128 characters")
    with DATA_LOCK:
        data = ensure_data()
        data["users"][username] = hash_password(password)
        data["roles"][username] = "admin"
        versions = data.setdefault("session_versions", {})
        versions[username] = versions.get(username, 0) + 1
        save_data(data)


def create_user(actor: str, username: str, password: str, request: Request | None = None) -> None:
    if not USERNAME_PATTERN.fullmatch(username):
        raise HTTPException(UNPROCESSABLE_STATUS, "invalid username")
    if len(password) < PASSWORD_MIN_LENGTH or len(password) > 128:
        raise HTTPException(UNPROCESSABLE_STATUS, "invalid password length")

    with DATA_LOCK:
        data = ensure_data()
        if any(name.casefold() == username.casefold() for name in data["users"]):
            raise HTTPException(status.HTTP_409_CONFLICT, "username already exists")
        data["users"][username] = hash_password(password)
        data["roles"][username] = "user"
        data.setdefault("session_versions", {}).setdefault(username, 0)
        save_data(data)
    details = f"Создан пользователь {username}"
    if request:
        audit.record_request(request, actor, "account_created", details)
    else:
        audit.record(actor, "account_created", details)


def delete_user(actor: str, username: str, request: Request | None = None) -> None:
    with DATA_LOCK:
        data = ensure_data()
        if username not in data["users"]:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
        if username == actor or data["roles"].get(username) == "admin":
            raise HTTPException(status.HTTP_409_CONFLICT, "cannot delete this user")
        del data["users"][username]
        data["roles"].pop(username, None)
        data.get("session_versions", {}).pop(username, None)
        save_data(data)
    details = f"Удалена учётная запись {username}"
    if request:
        audit.record_request(request, actor, "account_deleted", details)
    else:
        audit.record(actor, "account_deleted", details)


def change_user_role(actor: str, username: str, role: str, request: Request | None = None) -> None:
    if role not in {"user", "admin"}:
        raise HTTPException(UNPROCESSABLE_STATUS, "Недопустимая роль")
    with DATA_LOCK:
        data = ensure_data()
        if username not in data["users"]:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
        current_role = data["roles"].get(username, "user")
        if current_role == role:
            return
        if actor == username and role != "admin":
            raise HTTPException(status.HTTP_409_CONFLICT, "Нельзя снять собственные права администратора")
        if current_role == "admin" and role != "admin":
            admins = [name for name in data["users"] if data["roles"].get(name) == "admin"]
            if len(admins) <= 1:
                raise HTTPException(status.HTTP_409_CONFLICT, "В системе должен остаться хотя бы один администратор")
        data["roles"][username] = role
        save_data(data)
    role_label = "администратор" if role == "admin" else "пользователь"
    details = f"Изменена роль {username}: {role_label}"
    if request:
        audit.record_request(request, actor, "account_role_changed", details)
    else:
        audit.record(actor, "account_role_changed", details)


def reset_user_password(
    actor: str,
    username: str,
    admin_password: str,
    new_password: str,
    request: Request,
) -> None:
    if len(new_password) < PASSWORD_MIN_LENGTH or len(new_password) > 128:
        raise HTTPException(UNPROCESSABLE_STATUS, "Пароль должен содержать от 12 до 128 символов")
    retry_after = _check_login_limit(request, actor)
    if retry_after:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Слишком много попыток подтверждения. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )
    data = ensure_data()
    stored_admin_password = data["users"].get(actor)
    if not stored_admin_password or not verify_password(admin_password, stored_admin_password):
        _record_login_failure(request, actor)
        audit.record_request(request, actor, "account_password_reset_failed", "Не подтверждён пароль администратора")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Пароль администратора не подтверждён")
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop(_login_key(request, actor), None)

    with DATA_LOCK:
        data = ensure_data()
        if username == actor:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Свой пароль можно изменить только через SSH-команду",
            )
        if username not in data["users"]:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
        data["users"][username] = hash_password(new_password)
        versions = data.setdefault("session_versions", {})
        versions[username] = versions.get(username, 0) + 1
        save_data(data)
    audit.record_request(request, actor, "account_password_reset", f"Сменён пароль учётной записи {username}")


def _login_key(request: Request, username: str) -> tuple[str, str]:
    address = request.client.host if request.client else "unknown"
    return address[:64], username.casefold()[:32]


def _prune_login_failures(now: float) -> None:
    expired = [
        key for key, (attempts, blocked_until) in _LOGIN_FAILURES.items()
        if blocked_until <= now and (not attempts or now - attempts[-1] >= LOGIN_WINDOW)
    ]
    for key in expired:
        _LOGIN_FAILURES.pop(key, None)
    while len(_LOGIN_FAILURES) > MAX_TRACKED_LOGINS:
        _LOGIN_FAILURES.pop(next(iter(_LOGIN_FAILURES)))


def _check_login_limit(request: Request, username: str) -> int:
    now = time.monotonic()
    key = _login_key(request, username)
    with _LOGIN_LOCK:
        _prune_login_failures(now)
        attempts, blocked_until = _LOGIN_FAILURES.get(key, (deque(), 0.0))
        if blocked_until > now:
            return ceil(blocked_until - now)
        while attempts and now - attempts[0] >= LOGIN_WINDOW:
            attempts.popleft()
        if len(attempts) >= LOGIN_LIMIT:
            blocked_until = now + LOGIN_WINDOW
            _LOGIN_FAILURES[key] = (attempts, blocked_until)
            return LOGIN_WINDOW
        _LOGIN_FAILURES[key] = (attempts, 0.0)
        return 0


def _record_login_failure(request: Request, username: str) -> None:
    now = time.monotonic()
    key = _login_key(request, username)
    with _LOGIN_LOCK:
        _prune_login_failures(now)
        attempts, blocked_until = _LOGIN_FAILURES.get(key, (deque(), 0.0))
        while attempts and now - attempts[0] >= LOGIN_WINDOW:
            attempts.popleft()
        attempts.append(now)
        if len(attempts) >= LOGIN_LIMIT:
            blocked_until = now + LOGIN_WINDOW
        _LOGIN_FAILURES[key] = (attempts, blocked_until)
        _prune_login_failures(now)


def origin_matches(origin: str, host: str, scheme: str) -> bool:
    try:
        parsed = urlsplit(origin)
        return (
            parsed.scheme in {"http", "https"}
            and parsed.scheme == scheme
            and parsed.netloc.casefold() == host.casefold()
            and parsed.path in {"", "/"}
            and not parsed.query
            and not parsed.fragment
            and parsed.username is None
            and parsed.password is None
        )
    except ValueError:
        return False


def bootstrap() -> str | None:
    with DATA_LOCK:
        data = ensure_data()
        if data["users"]:
            return None
        password = secrets.token_urlsafe(12)
        data["users"]["admin"] = hash_password(password)
        data["roles"]["admin"] = "admin"
        save_data(data)
        return password


@router.post("/api/login")
async def login(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Ожидается JSON-запрос")
    content_length = request.headers.get("content-length", "")
    if content_length.isdigit() and int(content_length) > MAX_LOGIN_BODY_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Слишком большой запрос")
    raw_body = bytearray()
    async for chunk in request.stream():
        if len(raw_body) + len(chunk) > MAX_LOGIN_BODY_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Слишком большой запрос")
        raw_body.extend(chunk)
    try:
        body = json.loads(raw_body)
    except (ValueError, UnicodeDecodeError) as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ожидался JSON-объект")
    username_value = body.get("username", "")
    password_value = body.get("password", "")
    username = username_value.strip() if isinstance(username_value, str) else ""
    password = password_value if isinstance(password_value, str) else ""
    retry_after = _check_login_limit(request, username)
    if retry_after:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Слишком много попыток входа. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )
    data = ensure_data()
    stored = data["users"].get(username) if len(username) <= 32 else None
    if not stored or len(password) > 128 or not verify_password(password, stored):
        _record_login_failure(request, username)
        audit.record_request(request, username or "unknown", "login_failed", "Неудачная попытка входа")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    with _LOGIN_LOCK:
        _LOGIN_FAILURES.pop(_login_key(request, username), None)
    role = data["roles"].get(username, "user")
    token = _sign({
        "u": username,
        "v": data.get("session_versions", {}).get(username, 0),
        "exp": int(time.time()) + SESSION_TTL,
    })
    response = JSONResponse({"user": username, "role": role})
    response.set_cookie(
        "kyzo_session",
        token,
        max_age=SESSION_TTL,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="lax",
        path="/",
    )
    audit.record_request(request, username, "login", "Вход в панель")
    return response


@router.post("/api/logout")
async def logout(request: Request, user: str = Depends(current_user)):
    response = JSONResponse({"ok": True})
    response.delete_cookie("kyzo_session", path="/")
    audit.record_request(request, user, "logout", "Выход из панели")
    return response


@router.get("/api/session")
async def session(user: str = Depends(current_user)):
    data = ensure_data()
    return {"user": user, "role": data["roles"].get(user, "user")}
