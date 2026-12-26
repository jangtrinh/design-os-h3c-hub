"""FastAPI application + WebSocket live telemetry hub bound strictly to 127.0.0.1:4109."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager
import ftplib
from pathlib import Path
from typing import Any, Iterator

from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.config import (
    FRONTEND_DIST_DIR,
    MEDIA_CACHE_DIR,
    ensure_data_dirs,
    resolve_printer_credentials,
    resolve_slicer_import,
    sanitize_value,
)
from backend.local_access import LocalAccessMiddleware
from backend.protocol.camera_service import CameraService
from backend.protocol.commands import SUPPORTED_ACTIONS, SafetyInterlockError, check_send_allowed
from backend.protocol.discovery import discover_printers, test_mqtt_connection
from backend.protocol.ftps_client import delete_file_ftps, list_files_ftps, upload_file_ftps
from backend.protocol.hms_decoder import HMSDecoder
from backend.protocol.media_tcp6000 import Tcp6000Error, Tcp6000MediaClient
from backend.protocol.mqtt_manager import CommandBlockedError, MqttManager
from backend.protocol.printer_address import PublicAddressError, printer_address
from backend.storage import HubStorage
from backend.studio_bridge import StudioBridge, require_slot_per_filament


class StrictRequest(BaseModel):
    """Refuses unknown fields: a misspelled dry_run must not turn into a real command."""

    model_config = ConfigDict(extra="forbid")


class PrinterCreateRequest(StrictRequest):
    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=80)
    model: str = Field(default="H3C", min_length=2, max_length=20)
    ip: str = Field(min_length=7, max_length=64)
    serial: str = Field(default="")
    cred_source: str = Field(default="custom")
    access_code: str = Field(default="")
    import_id: str = Field(default="")
    enabled: bool = Field(default=True)


class TestConnectionRequest(StrictRequest):
    ip: str = Field(min_length=1, max_length=64)
    model: str = Field(default="H3C", max_length=20)
    serial: str = Field(default="")
    access_code: str = Field(default="")
    import_id: str = Field(default="")


class CommandRequest(StrictRequest):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = Field(default=False)


class ManualSpoolRequest(StrictRequest):
    ams_id: str = Field(default="32")
    ui_slot: int = Field(ge=1, le=9)
    remain_g: int = Field(ge=0, le=5000)
    total_g: int = Field(default=1000, ge=100, le=5000)
    color_hex: str | None = None
    material: str | None = None
    note: str | None = None


class PrintStudioPlateRequest(StrictRequest):
    product_id: str = Field(default="nodestack-service-pack-v19")
    variant_id: str
    plate_index: int = Field(ge=1, le=64)
    ams_mapping: list[int] = Field(default_factory=lambda: [0])
    bed_leveling: bool = True
    flow_cali: bool = True
    timelapse: bool = True
    use_ams: bool = True
    bed_clear_confirmed: bool = False
    dry_run: bool = False


def refuse_unknown_query(request: Request) -> None:
    """Reject query parameters the route does not declare; FastAPI drops them silently."""
    declared = {p.alias for p in request.scope["route"].dependant.query_params}
    unknown = sorted(set(request.query_params) - declared)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown query parameter: {', '.join(unknown)}")


def create_app(
    storage: HubStorage | None = None,
    mqtt_manager: MqttManager | None = None,
    studio_bridge: StudioBridge | None = None,
    enable_mqtt_startup: bool = True,
) -> FastAPI:
    ensure_data_dirs()
    store = storage or HubStorage()
    hms = HMSDecoder()
    manager = mqtt_manager or MqttManager(store, hms_decoder=hms)
    camera = CameraService()
    studio = studio_bridge or StudioBridge()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        manager.attach_loop(asyncio.get_running_loop())
        if enable_mqtt_startup:
            manager.start_all()
        yield
        if enable_mqtt_startup:
            manager.stop_all()

    app = FastAPI(title="Bambu Hub", version="1.0.0", lifespan=lifespan)
    app.add_middleware(LocalAccessMiddleware)

    def _require_printer_record(printer_id: str, include_secrets: bool = False) -> dict[str, Any]:
        rec = store.get_printer(printer_id, include_secrets=include_secrets)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"Printer '{printer_id}' not found")
        return rec

    @app.exception_handler(CommandBlockedError)
    async def command_blocked(_request: Request, exc: CommandBlockedError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={"error": exc.code, "message": str(exc), "payloads": exc.payloads},
        )

    @contextmanager
    def _send_errors_as_http() -> Iterator[None]:
        try:
            yield
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except SafetyInterlockError as exc:
            raise HTTPException(status_code=422, detail={"error": "safety_interlock", "message": str(exc)}) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    def _validate_remote_path(raw_path: str, *, allow_root: bool) -> str:
        if "\x00" in raw_path or "\\" in raw_path:
            raise HTTPException(status_code=400, detail="Invalid remote path")
        parts = [seg for seg in raw_path.strip().split("/") if seg]
        if any(seg == ".." for seg in parts):
            raise HTTPException(status_code=400, detail="Invalid path: '..' traversal is not allowed")
        clean_parts = [seg for seg in parts if seg != "."]
        if not clean_parts:
            if allow_root:
                return "/"
            raise HTTPException(status_code=400, detail="Invalid remote file path")
        if not allow_root and parts[-1] == ".":
            raise HTTPException(status_code=400, detail="Invalid remote file path")
        return "/" + "/".join(clean_parts)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "service": "bambu-hub",
            "printers_count": len(store.list_printers()),
        }

    @app.get("/api/onboarding/discover")
    def onboarding_discover() -> dict[str, Any]:
        return discover_printers()

    @app.post("/api/onboarding/test-connection", dependencies=[Depends(refuse_unknown_query)])
    def onboarding_test_connection(body: TestConnectionRequest) -> dict[str, Any]:
        sn = body.serial.strip()
        code = body.access_code.strip()
        if body.import_id:
            imported = resolve_slicer_import(body.import_id)
            if imported:
                sn, code, _ = imported
        res = test_mqtt_connection(body.ip, sn, code, model=body.model)
        return sanitize_value(res, serial=sn, access_code=code)

    @app.get("/api/printers")
    def list_printers() -> dict[str, Any]:
        return {"printers": manager.get_all_snapshots()}

    @app.post("/api/printers", dependencies=[Depends(refuse_unknown_query)])
    def add_printer(body: PrinterCreateRequest) -> dict[str, Any]:
        data = body.model_dump()
        import_id = data.pop("import_id", "")
        if import_id:
            imported = resolve_slicer_import(import_id)
            if imported is None:
                raise HTTPException(status_code=404, detail="Selected slicer printer configuration was not found")
            data["serial"] = imported[0]
            data["cred_source"] = "bambu_studio_conf"
        if not data.get("id", "").strip():
            base = "".join(ch.lower() if ch.isalnum() else "-" for ch in data["name"]).strip("-")
            data["id"] = base[:40] or "printer-1"
        try:
            printer_address(data["ip"])
        except PublicAddressError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError:
            pass  # a name that does not resolve yet; every connection checks it again
        rec = store.upsert_printer(data)
        if rec.get("enabled"):
            manager.start_printer(store.get_printer(rec["id"], include_secrets=True))
        return {"printer": manager.get_snapshot(rec["id"]) or rec}

    @app.delete("/api/printers/{printer_id}", dependencies=[Depends(refuse_unknown_query)])
    def delete_printer(printer_id: str) -> dict[str, Any]:
        manager.remove_printer(printer_id)
        deleted = store.delete_printer(printer_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Printer '{printer_id}' not found")
        return {"ok": True}

    @app.post("/api/printers/{printer_id}/refresh", dependencies=[Depends(refuse_unknown_query)])
    def refresh_printer(printer_id: str) -> dict[str, Any]:
        _require_printer_record(printer_id)
        snap = manager.refresh_printer(printer_id)
        return {"printer": snap}

    @app.get("/api/printers/{printer_id}/state")
    def get_printer_state(printer_id: str) -> dict[str, Any]:
        snap = manager.get_snapshot(printer_id)
        if snap is None:
            raise HTTPException(status_code=404, detail=f"Printer '{printer_id}' not found")
        return {"printer": snap}

    @app.get("/api/printers/{printer_id}/history")
    def get_printer_history(printer_id: str, hours: float = Query(6.0, ge=0.1, le=168.0)) -> dict[str, Any]:
        _require_printer_record(printer_id)
        return {"printer_id": printer_id, "samples": store.get_history(printer_id, hours=hours)}

    @app.get("/api/printers/{printer_id}/actions")
    def list_printer_actions(printer_id: str) -> dict[str, Any]:
        _require_printer_record(printer_id)
        return {"actions": list(SUPPORTED_ACTIONS)}

    @app.post("/api/printers/{printer_id}/command", dependencies=[Depends(refuse_unknown_query)])
    def run_command(printer_id: str, body: CommandRequest) -> dict[str, Any]:
        with _send_errors_as_http():
            return manager.execute_command(printer_id, body.action, body.params, dry_run=body.dry_run)

    @app.get("/api/printers/{printer_id}/audit")
    def get_audit(printer_id: str, limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
        _require_printer_record(printer_id)
        return {"entries": store.list_audit(printer_id=printer_id, limit=limit)}

    @app.put("/api/printers/{printer_id}/spools/manual", dependencies=[Depends(refuse_unknown_query)])
    def update_manual_spool(printer_id: str, body: ManualSpoolRequest) -> dict[str, Any]:
        _require_printer_record(printer_id)
        updated = store.set_manual_spool(
            printer_id=printer_id,
            ams_id=body.ams_id,
            ui_slot=body.ui_slot,
            remain_g=body.remain_g,
            total_g=body.total_g,
            color_hex=body.color_hex,
            material=body.material,
            note=body.note,
        )
        return {"manual_spool": updated, "printer": manager.get_snapshot(printer_id)}

    @app.get("/api/printers/{printer_id}/files")
    def list_printer_files(printer_id: str, dir: str = Query("/")) -> dict[str, Any]:
        rec = _require_printer_record(printer_id, include_secrets=True)
        remote_dir = _validate_remote_path(dir, allow_root=True)
        sn, code = resolve_printer_credentials(rec)
        try:
            files = list_files_ftps(rec["ip"], code, remote_dir=remote_dir)
        except (*ftplib.all_errors, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail=sanitize_value(str(exc), serial=sn, access_code=code),
            ) from exc
        return {"printer_id": printer_id, "dir": remote_dir, "files": files}

    @app.delete("/api/printers/{printer_id}/files", dependencies=[Depends(refuse_unknown_query)])
    def delete_printer_file(
        printer_id: str,
        path: str = Query(..., min_length=1),
        dry_run: bool = Query(False),
    ) -> Any:
        rec = _require_printer_record(printer_id, include_secrets=True)
        remote_path = _validate_remote_path(path, allow_root=False)
        snap = manager.get_snapshot(printer_id)
        control_mode = (snap or {}).get("control_mode", "offline")

        if dry_run:
            store.log_audit(
                printer_id,
                "delete_file",
                {"path": remote_path},
                [],
                "dry_run",
                f"control_mode={control_mode}",
            )
            return {"ok": True, "dry_run": True, "path": remote_path}

        if control_mode == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local FTPS delete commands are blocked in read-only cloud mode. "
                "Enable LAN-Only + Developer Mode on the touchscreen to unlock 2-way control."
            )
            store.log_audit(
                printer_id,
                "delete_file",
                {"path": remote_path},
                [],
                "blocked_cloud_mode",
                msg,
            )
            return JSONResponse(
                status_code=409,
                content={"error": "read_only_cloud", "message": msg, "payloads": []},
            )

        try:
            check_send_allowed("delete_file", {}, snap or {})
        except ConnectionError as exc:
            store.log_audit(printer_id, "delete_file", {"path": remote_path}, [], "error_offline", str(exc))
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        sn, code = resolve_printer_credentials(rec)
        try:
            delete_file_ftps(rec["ip"], code, remote_path)
        except (*ftplib.all_errors, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail=sanitize_value(str(exc), serial=sn, access_code=code),
            ) from exc

        store.log_audit(
            printer_id,
            "delete_file",
            {"path": remote_path},
            [],
            "sent",
            "Deleted via FTPS",
        )
        return {"ok": True, "dry_run": False, "deleted": remote_path}

    @app.get("/api/printers/{printer_id}/media")
    def list_printer_media(
        printer_id: str, media_type: str = Query("timelapse", pattern="^(timelapse|model)$")
    ) -> dict[str, Any]:
        rec = _require_printer_record(printer_id, include_secrets=True)
        sn, code = resolve_printer_credentials(rec)
        try:
            with Tcp6000MediaClient(rec["ip"], sn, code, timeout=10.0) as client:
                files = client.list_files(media_type=media_type)
        except (Tcp6000Error, OSError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        cache_dir = MEDIA_CACHE_DIR / printer_id / media_type
        for f in files:
            cached_path = cache_dir / Path(f["name"]).name
            f["cached"] = cached_path.is_file() and cached_path.stat().st_size > 0
            f["stream_url"] = (
                f"/api/printers/{printer_id}/media/file?path={f['path']}&name={f['name']}&media_type={media_type}"
            )
        return {"printer_id": printer_id, "media_type": media_type, "files": files}

    @app.get("/api/printers/{printer_id}/media/file")
    def download_or_stream_media(
        printer_id: str,
        path: str = Query(..., min_length=1),
        name: str = Query("", max_length=255),
        media_type: str = Query("timelapse", pattern="^(timelapse|model)$"),
        download: bool = Query(False),
    ) -> FileResponse:
        rec = _require_printer_record(printer_id, include_secrets=True)
        safe_name = Path(name or path).name
        if not safe_name or safe_name in {".", ".."}:
            raise HTTPException(status_code=400, detail="Invalid filename")
        target = (MEDIA_CACHE_DIR / printer_id / media_type / safe_name).resolve()
        cache_root = (MEDIA_CACHE_DIR / printer_id / media_type).resolve()
        if not str(target).startswith(str(cache_root)):
            raise HTTPException(status_code=400, detail="Invalid path")

        if not target.is_file() or target.stat().st_size == 0:
            sn, code = resolve_printer_credentials(rec)
            try:
                with Tcp6000MediaClient(rec["ip"], sn, code, timeout=12.0) as client:
                    client.download_file(path, target)
            except (Tcp6000Error, OSError) as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc

        media_mime = "video/mp4" if safe_name.lower().endswith(".mp4") else "application/octet-stream"
        return FileResponse(
            path=target,
            media_type=media_mime,
            filename=safe_name if download else None,
        )

    @app.get("/api/printers/{printer_id}/camera/status")
    def camera_status(printer_id: str) -> dict[str, Any]:
        rec = _require_printer_record(printer_id)
        snap = manager.get_snapshot(printer_id) or {}
        return camera.get_status(rec, snap)

    @app.get("/api/printers/{printer_id}/job-cover")
    def job_cover(printer_id: str) -> Response:
        _require_printer_record(printer_id)
        snap = manager.get_snapshot(printer_id) or {}
        job = snap.get("job") or {}
        png = studio.find_cover_for_job(job.get("current_file"), job.get("gcode_file"))
        if png is None:
            raise HTTPException(status_code=404, detail="Job cover thumbnail not found")
        return Response(content=png, media_type="image/png")

    @app.get("/api/printers/{printer_id}/camera/snapshot")
    def camera_snapshot(printer_id: str, source: str = Query("auto")) -> Response:
        rec = _require_printer_record(printer_id, include_secrets=True)
        snap = manager.get_snapshot(printer_id) or {}
        try:
            jpg, used_source = camera.get_snapshot_jpeg(rec, snap, source=source)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return Response(content=jpg, media_type="image/jpeg", headers={"X-Camera-Source": used_source})

    @app.get("/api/printers/{printer_id}/camera/stream")
    async def camera_stream(printer_id: str) -> StreamingResponse:
        rec = _require_printer_record(printer_id, include_secrets=True)
        snap = manager.get_snapshot(printer_id) or {}
        st = camera.get_status(rec, snap)
        if st["mode"] != "rtsp" or not st["live_available"]:
            raise HTTPException(status_code=409, detail="RTSP live stream unavailable in current printer mode")
        try:
            rec = {**rec, "ip": printer_address(rec["ip"])}
        except OSError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return StreamingResponse(
            camera.stream_rtsp_mjpeg(rec),
            media_type="multipart/x-mixed-replace; boundary=ffmpeg",
        )

    @app.get("/api/studio/catalog")
    def studio_catalog() -> dict[str, Any]:
        return studio.get_catalog()

    @app.get("/api/studio/print-log")
    def studio_print_log(limit: int = Query(40, ge=1, le=200)) -> dict[str, Any]:
        return {"rows": studio.get_print_log(limit=limit)}

    @app.get("/api/studio/plates")
    def studio_plates(
        product: str = Query("nodestack-service-pack-v19"),
        variant: str | None = Query(None),
        printer_id: str = Query("h3c-main"),
    ) -> dict[str, Any]:
        snap = manager.get_snapshot(printer_id)
        try:
            return studio.get_plates(product_id=product, variant_id=variant, printer_snapshot=snap)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/studio/plate-thumb")
    def studio_plate_thumb(
        product: str = Query("nodestack-service-pack-v19"),
        plate: int = Query(..., ge=1),
        variant: str | None = Query(None),
    ) -> Response:
        png = studio.get_plate_thumbnail(product_id=product, plate_index=plate, variant_id=variant)
        if png is None:
            raise HTTPException(status_code=404, detail="Plate thumbnail not found")
        return Response(content=png, media_type="image/png")

    @app.post("/api/printers/{printer_id}/print-studio-plate", dependencies=[Depends(refuse_unknown_query)])
    def print_studio_plate(printer_id: str, body: PrintStudioPlateRequest) -> Any:
        rec = _require_printer_record(printer_id, include_secrets=True)
        try:
            local_3mf = studio.find_printable_file(body.product_id, body.variant_id, body.plate_index)
            if body.use_ams:
                require_slot_per_filament(local_3mf, body.plate_index, body.ams_mapping)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        remote_name = local_3mf.name

        cmd_params = {
            "remote_path": remote_name,
            "plate": body.plate_index,
            "ams_mapping": body.ams_mapping,
            "bed_leveling": body.bed_leveling,
            "flow_cali": body.flow_cali,
            "timelapse": body.timelapse,
            "use_ams": body.use_ams,
            "subtask_name": f"{local_3mf.stem}_P{body.plate_index}",
        }

        if body.dry_run:
            with _send_errors_as_http():
                res = manager.execute_command(printer_id, "project_file", cmd_params, dry_run=True)
            res["upload"] = {"local_path": str(local_3mf), "remote_path": remote_name, "bytes": local_3mf.stat().st_size}
            return res

        if not body.bed_clear_confirmed:
            raise HTTPException(status_code=400, detail="bed_clear_confirmed must be true before launching a print")

        with _send_errors_as_http():
            manager.ensure_can_send(printer_id, "project_file", cmd_params)
        sn, code = resolve_printer_credentials(rec)
        try:
            uploaded_bytes = upload_file_ftps(rec["ip"], code, local_3mf, f"/{remote_name}")
        except (*ftplib.all_errors, OSError) as exc:
            raise HTTPException(
                status_code=502,
                detail=sanitize_value(f"FTPS upload failed: {exc}", serial=sn, access_code=code),
            ) from exc
        with _send_errors_as_http():
            res = manager.execute_command(printer_id, "project_file", cmd_params, dry_run=False)
        res["upload"] = {"remote_path": remote_name, "bytes": uploaded_bytes}
        return res

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        manager.add_ws(ws)
        try:
            await ws.send_json({"type": "initial_state", "printers": manager.get_all_snapshots()})
            while True:
                try:
                    msg = await asyncio.wait_for(ws.receive_text(), timeout=25.0)
                    if msg == "ping":
                        await ws.send_text('{"type":"pong"}')
                except asyncio.TimeoutError:
                    await ws.send_json({"type": "heartbeat"})
        except WebSocketDisconnect:
            pass
        finally:
            manager.remove_ws(ws)

    if FRONTEND_DIST_DIR.is_dir():
        assets_dir = FRONTEND_DIST_DIR / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path == "ws":
                raise HTTPException(status_code=404, detail="Not found")
            root = FRONTEND_DIST_DIR.resolve()
            try:
                candidate = (root / full_path).resolve()
                if candidate.is_relative_to(root) and candidate.is_file():
                    return FileResponse(candidate)
            except (OSError, ValueError) as exc:  # e.g. a NUL byte or a name that is too long
                raise HTTPException(status_code=404, detail="Not found") from exc
            return FileResponse(root / "index.html")

    return app


app = create_app()
