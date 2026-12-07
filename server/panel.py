from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse

from . import audit, auth
from .config import ensure_data

router = APIRouter()

PROFILE_DIR = Path(__file__).resolve().parent / "profiles"
MAX_AVATAR_BYTES = 10 * 1024 * 1024
CONTENT_TOO_LARGE_STATUS = getattr(status, "HTTP_413_CONTENT_TOO_LARGE", 413)
UNPROCESSABLE_STATUS = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
AVATAR_TYPES = {
    "image/jpeg": (".jpg", lambda data: data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")),
    "image/png": (".png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n") and b"IEND" in data[-16:]),
    "image/webp": (".webp", lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP"),
}
PAGE_TITLES = {
    "overview": "Обзор",
    "server": "Сервер",
    "network": "Сеть",
    "storage": "Диски",
    "deploy": "Проекты",
    "applications": "Приложения",
    "services": "Службы",
    "chat": "Обмен",
    "settings": "Настройки",
    "admin": "Администрирование",
}


def _avatar_file(username: str) -> Path | None:
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()
    for extension, _ in AVATAR_TYPES.values():
        candidate = PROFILE_DIR / f"{digest}{extension}"
        if candidate.is_file():
            return candidate
    return None


def _avatar_url(username: str) -> str:
    avatar = _avatar_file(username)
    version = avatar.stat().st_mtime_ns if avatar else "default"
    return f"/api/profile/avatar?v={version}"


@router.get("/api/processes")
async def processes_endpoint(limit: int = 40, user: str = Depends(auth.current_user)):
    from . import metrics

    return metrics.processes(limit)


@router.get("/api/profile")
async def profile_endpoint(user: str = Depends(auth.current_user)):
    data = ensure_data()
    return {"user": user, "role": data["roles"].get(user, "user"), "avatar_url": _avatar_url(user)}


@router.get("/api/profile/avatar")
async def profile_avatar_endpoint(user: str = Depends(auth.current_user)):
    avatar = _avatar_file(user)
    if avatar:
        return FileResponse(str(avatar), headers={"Cache-Control": "private, no-store"})
    base = Path(__file__).resolve().parent.parent / "kyzo.jpg"
    return FileResponse(str(base), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.get("/api/chat/users/{username}/avatar")
async def chat_user_avatar_endpoint(username: str, user: str = Depends(auth.current_user)):
    if username not in ensure_data()["users"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Пользователь не найден")
    avatar = _avatar_file(username)
    if avatar:
        return FileResponse(str(avatar), headers={"Cache-Control": "private, no-store"})
    base = Path(__file__).resolve().parent.parent / "kyzo.jpg"
    return FileResponse(str(base), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.put("/api/profile/avatar")
async def upload_profile_avatar(request: Request, user: str = Depends(auth.current_user)):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in AVATAR_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Выберите JPEG, PNG или WebP")
    content_length = request.headers.get("content-length")
    declared_too_large = bool(content_length and content_length.isdigit() and int(content_length) > MAX_AVATAR_BYTES)

    image = bytearray()
    too_large = declared_too_large
    async for chunk in request.stream():
        if len(image) + len(chunk) > MAX_AVATAR_BYTES:
            too_large = True
        elif not too_large:
            image.extend(chunk)
    if too_large:
        raise HTTPException(CONTENT_TOO_LARGE_STATUS, "Размер изображения — не более 10 МБ")
    extension, valid_signature = AVATAR_TYPES[content_type]
    if not valid_signature(image):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Файл не является корректным изображением выбранного формата")

    PROFILE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    PROFILE_DIR.chmod(0o700)
    digest = hashlib.sha256(user.encode("utf-8")).hexdigest()
    target = PROFILE_DIR / f"{digest}{extension}"
    with tempfile.NamedTemporaryFile(dir=PROFILE_DIR, prefix=".avatar-", delete=False) as stream:
        stream.write(image)
        temporary = Path(stream.name)
    try:
        os.chmod(temporary, 0o600)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    for other_extension, _ in AVATAR_TYPES.values():
        other = PROFILE_DIR / f"{digest}{other_extension}"
        if other != target:
            other.unlink(missing_ok=True)
    audit.record_request(request, user, "avatar_updated", "Изменена фотография профиля")
    return {"avatar_url": _avatar_url(user)}


@router.delete("/api/profile/avatar")
async def delete_profile_avatar(request: Request, user: str = Depends(auth.current_user)):
    avatar = _avatar_file(user)
    if avatar:
        avatar.unlink(missing_ok=True)
        audit.record_request(request, user, "avatar_removed", "Удалена фотография профиля")
    return {"avatar_url": _avatar_url(user)}


@router.get("/api/admin/users")
async def admin_users_endpoint(admin: str = Depends(auth.require_admin)):
    data = ensure_data()
    return {
        "users": [
            {"username": username, "role": data["roles"].get(username, "user")}
            for username in sorted(data["users"], key=str.casefold)
        ]
    }


@router.post("/api/admin/users", status_code=status.HTTP_201_CREATED)
async def create_user_endpoint(request: Request, admin: str = Depends(auth.require_admin)):
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ожидался JSON-объект")
    username_value = body.get("username", "")
    password = body.get("password", "")
    if not isinstance(username_value, str) or not isinstance(password, str):
        raise HTTPException(UNPROCESSABLE_STATUS, "Некорректный логин или пароль")
    username = username_value.strip()
    auth.create_user(admin, username, password, request)
    return {"username": username, "role": "user"}


@router.put("/api/admin/users/{username}/role")
async def change_user_role_endpoint(request: Request, username: str, admin: str = Depends(auth.require_admin)):
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    if not isinstance(body, dict) or not isinstance(body.get("role"), str):
        raise HTTPException(UNPROCESSABLE_STATUS, "Укажите роль пользователя")
    role = body["role"]
    auth.change_user_role(admin, username, role, request)
    return {"username": username, "role": role}


@router.put("/api/admin/users/{username}/password")
async def reset_user_password_endpoint(
    request: Request,
    username: str,
    admin: str = Depends(auth.require_admin),
):
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ожидался JSON-объект")
    admin_password = body.get("admin_password")
    new_password = body.get("new_password")
    if not isinstance(admin_password, str) or not isinstance(new_password, str):
        raise HTTPException(UNPROCESSABLE_STATUS, "Заполните пароль администратора и новый пароль")
    auth.reset_user_password(admin, username, admin_password, new_password, request)
    return {"username": username, "ok": True}


@router.delete("/api/admin/users/{username}")
async def delete_user_endpoint(request: Request, username: str, admin: str = Depends(auth.require_admin)):
    auth.delete_user(admin, username, request)
    avatar = _avatar_file(username)
    if avatar:
        avatar.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/api/admin/audit")
async def admin_audit_endpoint(
    limit: int = 100,
    before_id: int | None = None,
    admin: str = Depends(auth.require_admin),
):
    return {"events": audit.recent(limit, before_id)}


@router.post("/api/audit")
async def record_panel_action(request: Request, user: str = Depends(auth.current_user)):
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Некорректный JSON") from error
    if not isinstance(body, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Ожидался JSON-объект")
    action = body.get("action")
    details = body.get("details", "")
    if not isinstance(action, str) or not isinstance(details, str):
        raise HTTPException(UNPROCESSABLE_STATUS, "Это действие нельзя записать")
    if action == "page_view" and details in PAGE_TITLES.values():
        audit.record_request(request, user, action, details)
    elif action == "theme_changed" and details in {"dark", "light"}:
        audit.record_request(request, user, action, "Тема: " + ("светлая" if details == "light" else "тёмная"))
    else:
        raise HTTPException(UNPROCESSABLE_STATUS, "Это действие нельзя записать")
    return {"ok": True}
