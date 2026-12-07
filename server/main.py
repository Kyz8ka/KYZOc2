from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

import psutil
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse

from . import audit, auth, chat, deploy, history, metrics, panel, tunnels

BASE = Path(__file__).resolve().parent.parent
PUBLIC_FILES = {
    "", "index.html", "styles.css", "app.js", "kyzo.jpg",
    "fonts/InterVariable.ttf", "fonts/JetBrainsMono-Medium.ttf",
}

app = FastAPI(title="KYZKO Dashboard", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)
app.include_router(panel.router)
app.include_router(chat.router)

_live_clients: set[WebSocket] = set()
_collector_task: asyncio.Task | None = None
_chat_cleanup_task: asyncio.Task | None = None
_project_log_cleanup_task: asyncio.Task | None = None


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if not origin and referer:
            parsed_referer = urlsplit(referer)
            origin = f"{parsed_referer.scheme}://{parsed_referer.netloc}"
        if origin:
            host = request.headers.get("host", request.url.netloc)
            if not auth.origin_matches(origin, host, request.url.scheme):
                return JSONResponse({"detail": "Недопустимый источник запроса"}, status_code=403)
        elif request.cookies.get("kyzo_session"):
            return JSONResponse({"detail": "Для изменения данных требуется проверка источника"}, status_code=403)

    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
        "form-action 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self'; connect-src 'self' ws: wss:"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


@app.on_event("startup")
async def _on_startup() -> None:
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)
    history.ensure()
    deploy.ensure()
    tunnels.manager.cleanup_stale_policies()
    audit.ensure()
    chat.ensure_schema()
    await asyncio.to_thread(audit.cleanup)
    await asyncio.to_thread(deploy.cleanup_logs)
    await _cleanup_workspace_caches()
    await asyncio.to_thread(chat.cleanup_expired)
    initial = auth.bootstrap()
    if initial:
        print(
            "[kyzo] Admin account initialized. Set its password with: "
            "python3 -m server.passwd admin",
            flush=True,
        )
    global _collector_task
    _collector_task = asyncio.create_task(_collector_loop())
    global _chat_cleanup_task
    _chat_cleanup_task = asyncio.create_task(chat.cleanup_loop())
    global _project_log_cleanup_task
    _project_log_cleanup_task = asyncio.create_task(_project_log_cleanup_loop())


@app.on_event("shutdown")
async def _on_shutdown() -> None:
    for task in (_collector_task, _chat_cleanup_task, _project_log_cleanup_task):
        if task:
            task.cancel()
    await asyncio.to_thread(tunnels.manager.stop_all)
    await asyncio.to_thread(deploy.stop_all_projects)


async def _project_log_cleanup_loop() -> None:
    while True:
        await asyncio.sleep(24 * 60 * 60)
        try:
            await asyncio.to_thread(audit.cleanup)
            trimmed = await asyncio.to_thread(deploy.cleanup_logs)
            if trimmed:
                print(f"[kyzo] project log files trimmed: {trimmed}", flush=True)
            await _cleanup_workspace_caches()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"[kyzo] project log cleanup error: {error}", flush=True)


async def _cleanup_workspace_caches() -> None:
    result = await asyncio.to_thread(deploy.cleanup_workspace_caches)
    if result["triggered"]:
        print(
            "[kyzo] workspace cache cleanup: "
            f"{result['before_bytes']} -> {result['after_bytes']} bytes; "
            f"removed {result['removed_bytes']} bytes",
            flush=True,
        )


async def _collector_loop() -> None:
    # Warm rate counters so the first persisted sample can compute rates
    try:
        await asyncio.to_thread(_warm_counters)
    except Exception as error:
        print(f"[kyzo] collector warm-up error: {error}", flush=True)
    await asyncio.sleep(1.0)
    while True:
        try:
            snapshot = await asyncio.to_thread(_collect_and_store)
            await _broadcast(snapshot)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"[kyzo] collector error: {error}", flush=True)
        await asyncio.sleep(history.COLLECT_INTERVAL)


def _warm_counters() -> None:
    metrics.overview()
    metrics.network()


def _collect_and_store() -> dict:
    overview = metrics.overview()
    network = metrics.network()
    primary = network.get("primary") or {}
    disk_io = overview.get("disk_io") or {}
    load = overview.get("load") or [None, None, None]
    history.record_sample({
        "ts": overview.get("collected_at") or network.get("collected_at"),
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
    })
    return {
        "type": "snapshot",
        "metrics": overview,
        "network": network,
        "ts": overview.get("collected_at"),
    }


async def _broadcast(payload: dict) -> None:
    if not _live_clients:
        return
    message = json.dumps(payload, ensure_ascii=False, default=str)
    stale: list[WebSocket] = []
    for client in list(_live_clients):
        try:
            await client.send_text(message)
        except Exception:
            stale.append(client)
    for client in stale:
        _live_clients.discard(client)


async def broadcast_chat_event(event_type: str, data: dict) -> None:
    payload = {"type": "chat_event", "event": event_type, "data": data}
    await _broadcast(payload)


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/metrics")
async def metrics_endpoint(user: str = Depends(auth.current_user)):
    return metrics.overview()


@app.get("/api/metrics/history")
async def metrics_history_endpoint(
    range: str = Query("5m"),
    fields: str | None = None,
    user: str = Depends(auth.current_user),
):
    if range not in {"5m", "1h", "24h"}:
        raise HTTPException(status_code=400, detail="range must be 5m, 1h or 24h")
    selected = [item.strip() for item in (fields or "").split(",") if item.strip()] or None
    return history.query(range_key=range, fields=selected)


@app.get("/api/system")
async def system_endpoint(user: str = Depends(auth.current_user)):
    return metrics.system()


@app.get("/api/network")
async def network_endpoint(user: str = Depends(auth.current_user)):
    return metrics.network()


@app.get("/api/network/connections")
async def network_connections_endpoint(
    limit: int = 200,
    state: str | None = None,
    protocol: str | None = None,
    process: str | None = None,
    destination: str | None = None,
    user: str = Depends(auth.current_user),
):
    return metrics.connections(
        limit=limit,
        state=state,
        protocol=protocol,
        process=process,
        destination=destination,
    )


@app.get("/api/storage")
async def storage_endpoint(user: str = Depends(auth.current_user)):
    return metrics.storage()


@app.get("/api/services")
async def services_endpoint(user: str = Depends(auth.current_user)):
    return metrics.services()


@app.get("/api/apps")
async def applications_endpoint(user: str = Depends(auth.current_user)):
    return metrics.applications()


@app.get("/api/deploy/templates")
async def deploy_templates(user: str = Depends(auth.current_user)):
    return {"templates": deploy.templates()}


@app.get("/api/deploy/projects")
async def deploy_projects(user: str = Depends(auth.current_user)):
    return {"projects": deploy.list_projects()}


@app.post("/api/deploy/projects")
async def deploy_create(request: Request, user: str = Depends(auth.require_admin)):
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Ожидался JSON-объект")
    try:
        project = deploy.create_project(payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_created", f"Создан проект {project.get('name', '')}")
    return project


@app.get("/api/deploy/projects/{project_id}")
async def deploy_get(project_id: str, user: str = Depends(auth.current_user)):
    project = deploy.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Проект не найден")
    return project


@app.post("/api/deploy/projects/{project_id}/start")
async def deploy_start(request: Request, project_id: str, user: str = Depends(auth.require_admin)):
    try:
        result = deploy.start_project(project_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_started", f"Запущен проект {project_id}")
    return result


@app.post("/api/deploy/projects/{project_id}/stop")
async def deploy_stop(request: Request, project_id: str, user: str = Depends(auth.require_admin)):
    tunnels.manager.stop(project_id)
    try:
        result = deploy.stop_project(project_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_stopped", f"Остановлен проект {project_id}")
    return result


@app.post("/api/deploy/projects/{project_id}/restart")
async def deploy_restart(request: Request, project_id: str, user: str = Depends(auth.require_admin)):
    tunnels.manager.stop(project_id)
    try:
        result = deploy.restart_project(project_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_restarted", f"Перезапущен проект {project_id}")
    return result


@app.delete("/api/deploy/projects/{project_id}")
async def deploy_delete(request: Request, project_id: str, user: str = Depends(auth.require_admin)):
    tunnels.manager.stop(project_id)
    try:
        result = deploy.delete_project(project_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_deleted", f"Удалён проект {project_id}")
    return result


@app.get("/api/deploy/projects/{project_id}/logs")
async def deploy_logs(
    request: Request,
    project_id: str,
    lines: int = 120,
    user: str = Depends(auth.current_user),
):
    try:
        result = deploy.project_logs(project_id, lines=lines)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    audit.record_request(request, user, "deploy_logs_viewed", f"Открыты логи проекта {project_id}")
    return result


@app.get("/api/deploy/projects/{project_id}/files")
async def deploy_files(
    request: Request,
    project_id: str,
    user: str = Depends(auth.require_admin),
):
    try:
        files = deploy.list_project_files(project_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    audit.record_request(request, user, "deploy_files_viewed", f"Открыт список файлов проекта {project_id}")
    return {"files": files}


@app.post("/api/deploy/projects/{project_id}/files")
async def deploy_upload_files(
    request: Request,
    project_id: str,
    user: str = Depends(auth.require_admin),
):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type not in {"application/zip", "application/x-zip-compressed", "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Загрузите ZIP-архив")
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > deploy.MAX_PROJECT_ARCHIVE_BYTES:
        raise HTTPException(status_code=413, detail="Размер ZIP-архива не должен превышать 25 МБ")
    chunks = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > deploy.MAX_PROJECT_ARCHIVE_BYTES:
            raise HTTPException(status_code=413, detail="Размер ZIP-архива не должен превышать 25 МБ")
        chunks.append(chunk)
    try:
        result = await asyncio.to_thread(
            deploy.upload_project_archive,
            project_id,
            b"".join(chunks),
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(
        request,
        user,
        "deploy_files_uploaded",
        f"Загружен ZIP-архив проекта {project_id}: {result['files_uploaded']} файлов",
    )
    return result


@app.get("/api/deploy/projects/{project_id}/files/download")
async def deploy_download_file(
    request: Request,
    project_id: str,
    path: str,
    user: str = Depends(auth.require_admin),
):
    try:
        file_path = deploy.project_file_path(project_id, path)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    audit.record_request(request, user, "deploy_file_downloaded", f"Скачан файл проекта {project_id}: {path}")
    return FileResponse(
        file_path,
        filename=file_path.name,
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@app.post("/api/deploy/projects/{project_id}/tunnel")
async def deploy_start_tunnel(
    request: Request,
    project_id: str,
    user: str = Depends(auth.require_admin),
):
    try:
        payload = await request.json()
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Некорректный JSON") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Ожидался JSON-объект")
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise HTTPException(status_code=422, detail="Введите имя и пароль для сайта")
    try:
        result = await asyncio.to_thread(tunnels.manager.start, project_id, username, password)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    audit.record_request(request, user, "deploy_tunnel_started", f"Создана защищённая ссылка проекта {project_id}")
    return result


@app.get("/api/deploy/projects/{project_id}/tunnel")
async def deploy_tunnel_status(project_id: str, user: str = Depends(auth.require_admin)):
    return tunnels.manager.get(project_id)


@app.delete("/api/deploy/projects/{project_id}/tunnel")
async def deploy_stop_tunnel(
    request: Request,
    project_id: str,
    user: str = Depends(auth.require_admin),
):
    result = tunnels.manager.stop(project_id)
    audit.record_request(request, user, "deploy_tunnel_stopped", f"Закрыта публичная ссылка проекта {project_id}")
    return result


@app.websocket("/ws/live")
async def live_socket(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host", websocket.url.netloc)
    scheme = "https" if websocket.url.scheme == "wss" else "http"
    if not origin or not auth.origin_matches(origin, host, scheme):
        await websocket.close(code=4403)
        return
    token = websocket.cookies.get("kyzo_session")
    payload = auth._verify(token) if token else None
    username = payload.get("u") if payload else None
    data = auth.ensure_data()
    if (
        not isinstance(username, str)
        or username not in data["users"]
        or payload.get("v", 0) != data.get("session_versions", {}).get(username, 0)
    ):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    _live_clients.add(websocket)
    try:
        await websocket.send_text(json.dumps({"type": "hello", "user": username}, ensure_ascii=False))
        while True:
            # Keep connection open; server pushes snapshots from collector
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _live_clients.discard(websocket)


@app.get("/{path:path}")
async def static(path: str):
    if path not in PUBLIC_FILES:
        raise HTTPException(status_code=404)
    target = "index.html" if path == "" else path
    return FileResponse(str(BASE / target))
