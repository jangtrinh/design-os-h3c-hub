"""Headless Typer CLI for Bambu Hub (LAN MQTT + FTPS + TCP 6000 + Hub REST API)."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import time
from typing import Annotated, Any, Callable

import typer
import uvicorn

from backend.cli_client import (
    CliCloudBlockedError,
    CliSafetyError,
    CliTransportError,
    CliValidationError,
    DirectCredentials,
    HubClient,
)
from backend.config import HOST, PORT

JsonFlag = Annotated[bool, typer.Option("--json", help="Emit machine-readable JSON output.")]
DryRunFlag = Annotated[bool, typer.Option("--dry-run", help="Preview command payloads without sending.")]

_SPEED_MAP: dict[str, int] = {
    "1": 1,
    "silent": 1,
    "2": 2,
    "standard": 2,
    "3": 3,
    "sport": 3,
    "4": 4,
    "ludicrous": 4,
}

_CAMERA_MAP: dict[str, int] = {
    "main": 4,
    "4": 4,
    "birdseye": 5,
    "5": 5,
}


@dataclass
class CliState:
    printer: str | None = None
    mode: str = "auto"
    hub_url: str | None = None
    timeout: float = 10.0
    json_output: bool = False
    ip: str | None = None
    serial: str | None = None
    access_code: str | None = None
    model: str = "H3C"
    import_id: str = ""


app = typer.Typer(
    name="bambu-hub",
    no_args_is_help=True,
    rich_markup_mode=None,
    help="Headless CLI for Bambu Lab printers (LAN MQTT + FTPS + Hub).",
)

printers_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Manage configured printers.")
job_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Control active print jobs.")
print_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Start 3MF prints from local or SD files.")
temp_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Set nozzle, bed, or chamber temperatures.")
fan_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Control cooling and chamber fans.")
light_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Control chamber and heatbed lighting.")
airduct_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Switch H3C/dual-chamber airduct mode.")
motion_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Home, jog axes, extrude/retract, and swap tools.")
ams_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Inspect and control AMS / AMS 3H slots and drying.")
xcam_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Configure AI vision detection modules.")
sound_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Control printer prompt sound and buzzer.")
camera_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Check camera status, capture snapshots, switch feeds.")
media_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="List and download TCP 6000 timelapses and models.")
files_app = typer.Typer(no_args_is_help=True, rich_markup_mode=None, help="Browse, upload, download, and delete SD/FTPS files.")

app.add_typer(printers_app, name="printers")
app.add_typer(job_app, name="job")
app.add_typer(print_app, name="print")
app.add_typer(temp_app, name="temp")
app.add_typer(fan_app, name="fan")
app.add_typer(light_app, name="light")
app.add_typer(airduct_app, name="airduct")
app.add_typer(motion_app, name="motion")
app.add_typer(ams_app, name="ams")
app.add_typer(xcam_app, name="xcam")
app.add_typer(sound_app, name="sound")
app.add_typer(camera_app, name="camera")
app.add_typer(media_app, name="media")
app.add_typer(files_app, name="files")


@app.callback()
def root_options(
    ctx: typer.Context,
    printer: Annotated[
        str | None,
        typer.Option("--printer", "-p", envvar="BAMBU_HUB_PRINTER", help="Target printer ID."),
    ] = None,
    mode: Annotated[
        str,
        typer.Option("--mode", envvar="BAMBU_HUB_MODE", help="Transport mode: auto, hub, or direct."),
    ] = "auto",
    hub_url: Annotated[
        str | None,
        typer.Option("--hub-url", envvar="BAMBU_HUB_URL", help="Hub daemon base URL."),
    ] = None,
    timeout: Annotated[
        float,
        typer.Option("--timeout", min=0.5, help="Network/MQTT timeout in seconds."),
    ] = 10.0,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Emit machine-readable JSON output."),
    ] = False,
    ip: Annotated[
        str | None,
        typer.Option("--ip", help="Ad-hoc printer LAN IP (bypasses Hub DB)."),
    ] = None,
    serial: Annotated[
        str | None,
        typer.Option("--serial", help="Ad-hoc printer serial number."),
    ] = None,
    access_code: Annotated[
        str | None,
        typer.Option("--access-code", help="Ad-hoc printer LAN access code."),
    ] = None,
    model: Annotated[
        str,
        typer.Option("--model", help="Ad-hoc printer model (default: H3C)."),
    ] = "H3C",
    import_id: Annotated[
        str,
        typer.Option("--import-id", help="Ad-hoc slicer import ID (e.g. studio:0)."),
    ] = "",
) -> None:
    ctx.obj = CliState(
        printer=printer,
        mode=mode,
        hub_url=hub_url,
        timeout=timeout,
        json_output=json_output,
        ip=ip,
        serial=serial,
        access_code=access_code,
        model=model,
        import_id=import_id,
    )


def _get_state(ctx: typer.Context) -> CliState:
    return ctx.find_object(CliState) or CliState()


def _build_client(state: CliState) -> HubClient:
    direct_creds = None
    if state.ip:
        direct_creds = DirectCredentials(
            ip=state.ip,
            serial=state.serial or "",
            access_code=state.access_code or "",
            model=state.model or "H3C",
            import_id=state.import_id or "",
        )
    return HubClient(
        mode=state.mode,
        hub_url=state.hub_url,
        timeout=state.timeout,
        direct_creds=direct_creds,
    )


def _emit_error(message: str, exit_code: int, want_json: bool) -> None:
    if want_json:
        typer.echo(json.dumps({"ok": False, "error": message, "exit_code": exit_code}, indent=2))
    else:
        typer.echo(f"Error: {message}", err=True)


def _run(
    ctx: typer.Context,
    fn: Callable[[HubClient, CliState], Any],
    json_flag: bool = False,
    formatter: Callable[[Any], str] | None = None,
    *,
    stream: bool = False,
) -> None:
    state = _get_state(ctx)
    want_json = bool(state.json_output or json_flag)
    client: HubClient | None = None
    try:
        client = _build_client(state)
        result = fn(client, state)
    except CliSafetyError as exc:
        _emit_error(str(exc), 3, want_json)
        raise typer.Exit(code=3) from exc
    except CliValidationError as exc:
        _emit_error(str(exc), 2, want_json)
        raise typer.Exit(code=2) from exc
    except CliCloudBlockedError as exc:
        _emit_error(str(exc), 4, want_json)
        raise typer.Exit(code=4) from exc
    except CliTransportError as exc:
        _emit_error(str(exc), 1, want_json)
        raise typer.Exit(code=1) from exc
    finally:
        if client is not None:
            client.close()

    if stream:
        return
    if want_json:
        typer.echo(json.dumps(result, indent=2, default=str))
    elif formatter is not None:
        text = formatter(result)
        if text:
            typer.echo(text)
    else:
        typer.echo(json.dumps(result, indent=2, default=str))


def _parse_on_off(value: str) -> bool:
    norm = value.strip().lower()
    if norm in {"on", "1", "true", "yes"}:
        return True
    if norm in {"off", "0", "false", "no"}:
        return False
    raise CliValidationError(f"Invalid state '{value}'; expected 'on' or 'off'.")


def _parse_ams_mapping(raw: str | None) -> list[int] | None:
    if raw is None:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        raise CliValidationError("--ams-mapping cannot be empty.")
    try:
        return [int(p) for p in parts]
    except ValueError as exc:
        raise CliValidationError(f"Invalid --ams-mapping '{raw}'; expected comma-separated ints like '0,1'.") from exc


def _parse_obj_ids(items: list[str]) -> list[int]:
    out: list[int] = []
    for item in items:
        for tok in item.split(","):
            clean = tok.strip()
            if not clean:
                continue
            try:
                out.append(int(clean))
            except ValueError as exc:
                raise CliValidationError(f"Invalid object ID '{clean}'; expected integer.") from exc
    if not out:
        raise CliValidationError("At least one object ID is required.")
    return out


def _fmt_command_result(data: dict[str, Any]) -> str:
    mode = data.get("control_mode", "?")
    transport = data.get("transport", "auto")
    if data.get("dry_run"):
        return f"[dry-run] transport={transport} control_mode={mode}\n{json.dumps(data.get('payloads', []), indent=2)}"
    return f"OK ({transport}, control_mode={mode}, payloads={len(data.get('payloads', []))})"


def _fmt_status(snap: dict[str, Any]) -> str:
    job = snap.get("job") or {}
    th = snap.get("thermals") or {}
    fans = snap.get("fans") or {}
    lines = [
        f"{snap.get('name', snap.get('id'))} ({snap.get('id')}, {snap.get('model')}) @ {snap.get('ip')} [{snap.get('serial_masked')}]",
        f"Mode: {snap.get('control_mode')} | Connected: {snap.get('connected')} | State: {job.get('gcode_state')} ({job.get('progress_pct', 0)}%)",
        f"Stage: {job.get('stage_label')} | Layer: {job.get('layer_num', 0)}/{job.get('total_layer_num', 0)} | Remaining: {job.get('remaining_min', 0)}m",
        f"Thermals: Nozzle {th.get('nozzle_c')}/{th.get('nozzle_target_c')} C | Bed {th.get('bed_c')}/{th.get('bed_target_c')} C | Chamber {th.get('chamber_c')}/{th.get('chamber_target_c')} C",
        f"Fans: Part {fans.get('part_pct', 0)}% | Aux {fans.get('aux_pct', 0)}% | Chamber {fans.get('chamber_pct', 0)}%",
    ]
    if job.get("current_file"):
        lines.append(f"Job File: {job['current_file']}")
    units = (snap.get("ams") or {}).get("units") or []
    if units:
        lines.append(f"AMS Units: {len(units)}")
        for u in units:
            trays = [t for t in (u.get("trays") or []) if t.get("loaded")]
            summary = ", ".join(
                f"S{t.get('ui_slot')}:{t.get('sub_brand') or t.get('filament_type') or '?'}({t.get('effective_remain_g') or t.get('remain_pct') or '?'})"
                for t in trays
            )
            lines.append(f"  AMS {u.get('unit_id')} ({u.get('model')}, {u.get('humidity_pct')}% RH): {summary or 'empty'}")
    hms = snap.get("hms") or []
    if hms:
        lines.append(f"HMS Alerts: {len(hms)}")
    return "\n".join(lines)


def _fmt_status_line(snap: dict[str, Any]) -> str:
    job = snap.get("job") or {}
    th = snap.get("thermals") or {}
    return (
        f"[{snap.get('id')}] {job.get('gcode_state')} {job.get('progress_pct', 0)}% "
        f"L{job.get('layer_num', 0)}/{job.get('total_layer_num', 0)} "
        f"N:{th.get('nozzle_c')}->{th.get('nozzle_target_c')}C "
        f"B:{th.get('bed_c')}->{th.get('bed_target_c')}C "
        f"C:{th.get('chamber_c')}C ({snap.get('control_mode')})"
    )


def _fmt_ams(data: dict[str, Any]) -> str:
    ams = data.get("ams") or {}
    units = ams.get("units") or []
    if not units:
        return "No AMS units reported."
    lines: list[str] = []
    for u in units:
        lines.append(
            f"AMS {u.get('unit_id')} ({u.get('model')}) temp={u.get('temp_c')}C humidity={u.get('humidity_pct')}%"
        )
        for z in u.get("zones") or []:
            lines.append(
                f"  Zone {z.get('zone_id')}: slots={z.get('ui_slots')} temp={z.get('temp_c')}C rh={z.get('humidity_pct')}% dry_state={z.get('dry_state')}"
            )
        for t in u.get("trays") or []:
            if t.get("loaded"):
                lines.append(
                    f"  Slot {t.get('ui_slot')} (id={t.get('slot_id')}): {t.get('sub_brand') or t.get('filament_type')} "
                    f"{t.get('color_name') or t.get('color_hex') or ''} remain={t.get('effective_remain_g')}g ({t.get('remain_pct')}%)"
                )
            else:
                lines.append(f"  Slot {t.get('ui_slot')} (id={t.get('slot_id')}): empty")
    return "\n".join(lines)


def _fmt_discover(data: dict[str, Any]) -> str:
    cands = data.get("candidates") or []
    ips = data.get("active_studio_ips") or []
    lines = [f"Active slicer IPs: {', '.join(ips) if ips else 'none'}"]
    if not cands:
        lines.append("No printer candidates found.")
    for c in cands:
        lines.append(
            f"- {c.get('name')} | model={c.get('model')} | ip={c.get('ip') or '?'} | "
            f"serial={c.get('serial_masked')} | import_id={c.get('import_id') or '-'} | source={c.get('source')}"
        )
    return "\n".join(lines)


def _fmt_printers(printers: list[dict[str, Any]]) -> str:
    if not printers:
        return "No printers configured."
    lines = []
    for p in printers:
        lines.append(
            f"{p.get('id')} | {p.get('name')} | {p.get('model')} | {p.get('ip')} | "
            f"serial={p.get('serial_masked')} | mode={p.get('control_mode', 'db')}"
        )
    return "\n".join(lines)


# --- Top-level commands ---


@app.command()
def discover(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """List local slicer configs and LAN SSDP printer candidates (masked serials)."""
    _run(ctx, lambda c, _s: c.discover(), json_flag=json_flag, formatter=_fmt_discover)


@app.command()
def test(
    ctx: typer.Context,
    ip: Annotated[str | None, typer.Option("--ip", help="Printer LAN IP address.")] = None,
    import_id: Annotated[str, typer.Option("--import-id", help="Slicer import ID (e.g. studio:0).")] = "",
    serial: Annotated[str, typer.Option("--serial", help="Printer serial number.")] = "",
    access_code: Annotated[str, typer.Option("--access-code", help="LAN access code.")] = "",
    model: Annotated[str, typer.Option("--model", help="Printer model (e.g. H3C, X1C).")] = "H3C",
    json_flag: JsonFlag = False,
) -> None:
    """Run a non-destructive TLS 8883 MQTT handshake check."""

    def _fn(c: HubClient, s: CliState) -> dict[str, Any]:
        target_ip = (ip or s.ip or "").strip()
        if not target_ip:
            raise CliValidationError("Pass --ip <address> to test a printer connection.")
        target_import = import_id or s.import_id
        target_sn = serial or (s.serial or "")
        target_code = access_code or (s.access_code or "")
        target_model = model if model != "H3C" or not s.model else s.model
        res = c.test_connection(
            ip=target_ip,
            model=target_model,
            serial=target_sn,
            access_code=target_code,
            import_id=target_import,
        )
        want_json = bool(s.json_output or json_flag)
        if not res.get("ok"):
            if want_json:
                typer.echo(json.dumps(res, indent=2, default=str))
            else:
                typer.echo(f"[{res.get('status')}] {res.get('message')}", err=True)
            code = 2 if res.get("status") in {"invalid_ip", "missing_credentials"} else 1
            raise typer.Exit(code=code)
        return res

    _run(
        ctx,
        _fn,
        json_flag=json_flag,
        formatter=lambda r: (
            f"Connected ({r.get('control_mode')}): state={r.get('gcode_state')} "
            f"nozzle={r.get('nozzle_c')}C bed={r.get('bed_c')}C rtsp={r.get('rtsp_enabled')}"
        ),
    )


@app.command()
def status(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """Show live telemetry, thermals, job progress, fans, and AMS summary."""
    _run(ctx, lambda c, s: c.get_status(s.printer), json_flag=json_flag, formatter=_fmt_status)


@app.command()
def hms(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """Show active HMS alerts and print error details."""

    def _fn(c: HubClient, s: CliState) -> dict[str, Any]:
        snap = c.get_status(s.printer)
        job = snap.get("job") or {}
        return {
            "printer_id": snap.get("id"),
            "hms": snap.get("hms") or [],
            "print_error": job.get("print_error") or 0,
            "print_error_text": job.get("print_error_text"),
        }

    def _fmt(data: dict[str, Any]) -> str:
        alerts = data.get("hms") or []
        lines: list[str] = []
        if data.get("print_error"):
            lines.append(f"Print Error {data['print_error']}: {data.get('print_error_text') or 'Unknown'}")
        if not alerts:
            lines.append("No active HMS alerts.")
        else:
            for a in alerts:
                lines.append(
                    f"[{a.get('severity', '?').upper()}] {a.get('code')} ({a.get('module')}): {a.get('message')}"
                    + (f" -> {a['wiki_url']}" if a.get("wiki_url") else "")
                )
        return "\n".join(lines)

    _run(ctx, _fn, json_flag=json_flag, formatter=_fmt)


@app.command()
def audit(
    ctx: typer.Context,
    limit: Annotated[int, typer.Option("--limit", min=1, max=200, help="Maximum entries to return.")] = 50,
    json_flag: JsonFlag = False,
) -> None:
    """Show recent command audit log entries."""

    def _fmt(data: dict[str, Any]) -> str:
        entries = data.get("entries") or []
        if not entries:
            return "No audit entries found."
        return "\n".join(
            f"#{e.get('id')} {e.get('ts')} {e.get('action')} [{e.get('status')}] {e.get('detail')}"
            for e in entries
        )

    _run(ctx, lambda c, s: c.get_audit(s.printer, limit=limit), json_flag=json_flag, formatter=_fmt)


@app.command()
def watch(
    ctx: typer.Context,
    interval: Annotated[float, typer.Option("--interval", min=0.2, help="Polling interval in seconds.")] = 2.0,
    count: Annotated[int, typer.Option("--count", min=0, help="Samples to print (0 = continuous until Ctrl-C).")] = 0,
    json_flag: JsonFlag = False,
) -> None:
    """Continuously poll printer status (emits NDJSON when --json is set)."""

    def _fn(c: HubClient, s: CliState) -> None:
        want_json = bool(s.json_output or json_flag)
        seen = 0
        try:
            while count == 0 or seen < count:
                snap = c.get_status(s.printer)
                if want_json:
                    typer.echo(json.dumps(snap, separators=(",", ":"), default=str))
                else:
                    typer.echo(_fmt_status_line(snap))
                seen += 1
                if count > 0 and seen >= count:
                    break
                time.sleep(interval)
        except KeyboardInterrupt:
            pass

    _run(ctx, _fn, json_flag=json_flag, stream=True)


@app.command()
def gcode(
    ctx: typer.Context,
    line: Annotated[str, typer.Argument(help="Arbitrary G-code line(s) to send.")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Send raw G-code line(s) to the printer."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "gcode", {"gcode": line}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@app.command()
def actions(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """List all supported Bambu Hub command actions."""

    def _fmt(data: dict[str, Any]) -> str:
        return "\n".join(data.get("actions") or [])

    _run(ctx, lambda c, s: c.get_actions(s.printer), json_flag=json_flag, formatter=_fmt)


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind host.")] = HOST,
    port: Annotated[int, typer.Option("--port", help="Bind port.")] = PORT,
    reload: Annotated[bool, typer.Option("--reload", help="Enable Uvicorn auto-reload.")] = False,
) -> None:
    """Launch the FastAPI Bambu Hub daemon headlessly."""
    uvicorn.run("backend.app:app", host=host, port=port, reload=reload)


# --- printers sub-app ---


@printers_app.command("list")
def printers_list(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """List configured printers."""
    state = _get_state(ctx)
    want_json = bool(state.json_output or json_flag)

    def _fn(c: HubClient, _s: CliState) -> Any:
        printers = c.list_printers()
        return {"printers": printers} if want_json else printers

    _run(ctx, _fn, json_flag=json_flag, formatter=_fmt_printers)


@printers_app.command("add")
def printers_add(
    ctx: typer.Context,
    name: Annotated[str, typer.Option("--name", help="Display name for the printer.")],
    ip: Annotated[str, typer.Option("--ip", help="Printer LAN IPv4 address.")],
    model: Annotated[str, typer.Option("--model", help="Printer model (e.g. H3C, X1C, P1S, A1).")] = "H3C",
    printer_id: Annotated[str, typer.Option("--id", help="Optional custom printer ID slug.")] = "",
    serial: Annotated[str, typer.Option("--serial", help="Printer serial number.")] = "",
    access_code: Annotated[str, typer.Option("--access-code", help="LAN access code.")] = "",
    import_id: Annotated[str, typer.Option("--import-id", help="Slicer import ID (e.g. studio:0).")] = "",
    cred_source: Annotated[str, typer.Option("--cred-source", help="bambu_studio_conf or custom.")] = "",
    enabled: Annotated[bool, typer.Option("--enabled/--disabled", help="Enable MQTT worker on Hub startup.")] = True,
    json_flag: JsonFlag = False,
) -> None:
    """Add or update a printer in Hub storage."""
    _run(
        ctx,
        lambda c, _s: c.add_printer(
            name=name,
            ip=ip,
            model=model,
            printer_id=printer_id,
            serial=serial,
            cred_source=cred_source,
            access_code=access_code,
            import_id=import_id,
            enabled=enabled,
        ),
        json_flag=json_flag,
        formatter=lambda d: f"Saved printer '{(d.get('printer') or {}).get('id')}' ({(d.get('printer') or {}).get('ip')}).",
    )


@printers_app.command("remove")
def printers_remove(
    ctx: typer.Context,
    printer_id: Annotated[str, typer.Argument(help="Printer ID to remove.")],
    json_flag: JsonFlag = False,
) -> None:
    """Remove a printer from Hub storage."""
    _run(
        ctx,
        lambda c, _s: c.remove_printer(printer_id),
        json_flag=json_flag,
        formatter=lambda _d: f"Removed printer '{printer_id}'.",
    )


# --- job sub-app ---


@job_app.command("pause")
def job_pause(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Pause the active print job."""
    _run(ctx, lambda c, s: c.execute_command(s.printer, "pause", {}, dry_run=dry_run), json_flag=json_flag, formatter=_fmt_command_result)


@job_app.command("resume")
def job_resume(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Resume a paused print job."""
    _run(ctx, lambda c, s: c.execute_command(s.printer, "resume", {}, dry_run=dry_run), json_flag=json_flag, formatter=_fmt_command_result)


@job_app.command("stop")
def job_stop(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Cancel/stop the active print job."""
    _run(ctx, lambda c, s: c.execute_command(s.printer, "stop", {}, dry_run=dry_run), json_flag=json_flag, formatter=_fmt_command_result)


@job_app.command("speed")
def job_speed(
    ctx: typer.Context,
    level: Annotated[str, typer.Argument(help="1..4 or silent|standard|sport|ludicrous")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set print speed profile."""

    def _fn(c: HubClient, s: CliState) -> dict[str, Any]:
        lvl = _SPEED_MAP.get(level.strip().lower())
        if lvl is None:
            raise CliValidationError(f"Invalid speed level '{level}'; use 1..4 or silent|standard|sport|ludicrous.")
        return c.execute_command(s.printer, "speed_profile", {"level": lvl}, dry_run=dry_run)

    _run(ctx, _fn, json_flag=json_flag, formatter=_fmt_command_result)


@job_app.command("skip")
def job_skip(
    ctx: typer.Context,
    obj_ids: Annotated[list[str], typer.Argument(help="Object IDs (comma-separated or space-separated ints).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Skip one or more objects during an active print."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "skip_objects", {"obj_list": _parse_obj_ids(obj_ids)}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- print sub-app ---


@print_app.command("file")
def print_file(
    ctx: typer.Context,
    file_path: Annotated[Path, typer.Argument(help="Local .3mf / .gcode.3mf file to upload and print.")],
    plate: Annotated[int, typer.Option("--plate", min=1, help="Plate number (1-based).")] = 1,
    ams_mapping: Annotated[str | None, typer.Option("--ams-mapping", help="One slot number per filament of the file, -1 if unused. AMS 3H slots 1-9 are 28-36, a regular AMS starts at 0.")] = None,
    bed_leveling: Annotated[bool, typer.Option("--bed-leveling/--no-bed-leveling", help="Enable auto bed leveling.")] = True,
    flow_cali: Annotated[bool, typer.Option("--flow-cali/--no-flow-cali", help="Enable flow calibration.")] = True,
    timelapse: Annotated[bool, typer.Option("--timelapse/--no-timelapse", help="Enable timelapse recording.")] = True,
    use_ams: Annotated[bool, typer.Option("--use-ams/--no-use-ams", help="Use AMS filament mapping.")] = True,
    bed_clear: Annotated[bool, typer.Option("--bed-clear", help="Confirm build plate is clear (required unless --dry-run).")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Upload a local .3mf file via FTPS and start printing."""
    _run(
        ctx,
        lambda c, s: c.print_local_file(
            s.printer,
            file_path=file_path,
            plate=plate,
            ams_mapping=_parse_ams_mapping(ams_mapping),
            bed_leveling=bed_leveling,
            flow_cali=flow_cali,
            timelapse=timelapse,
            use_ams=use_ams,
            bed_clear=bed_clear,
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@print_app.command("sd")
def print_sd(
    ctx: typer.Context,
    remote_path: Annotated[str, typer.Argument(help="Remote .3mf path already on printer SD/storage.")],
    plate: Annotated[int, typer.Option("--plate", min=1, help="Plate number (1-based).")] = 1,
    ams_mapping: Annotated[str | None, typer.Option("--ams-mapping", help="One slot number per filament of the file, -1 if unused. AMS 3H slots 1-9 are 28-36, a regular AMS starts at 0.")] = None,
    bed_leveling: Annotated[bool, typer.Option("--bed-leveling/--no-bed-leveling", help="Enable auto bed leveling.")] = True,
    flow_cali: Annotated[bool, typer.Option("--flow-cali/--no-flow-cali", help="Enable flow calibration.")] = True,
    timelapse: Annotated[bool, typer.Option("--timelapse/--no-timelapse", help="Enable timelapse recording.")] = True,
    use_ams: Annotated[bool, typer.Option("--use-ams/--no-use-ams", help="Use AMS filament mapping.")] = True,
    bed_clear: Annotated[bool, typer.Option("--bed-clear", help="Confirm build plate is clear (required unless --dry-run).")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Start printing a .3mf file already stored on the printer."""
    _run(
        ctx,
        lambda c, s: c.print_sd_file(
            s.printer,
            remote_path=remote_path,
            plate=plate,
            ams_mapping=_parse_ams_mapping(ams_mapping),
            bed_leveling=bed_leveling,
            flow_cali=flow_cali,
            timelapse=timelapse,
            use_ams=use_ams,
            bed_clear=bed_clear,
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- temp sub-app ---


@temp_app.command("nozzle")
def temp_nozzle(
    ctx: typer.Context,
    temp_c: Annotated[int, typer.Argument(help="Target nozzle temperature in C (0..350).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set target nozzle temperature."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_temperature", {"target": "nozzle", "temp_c": temp_c}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@temp_app.command("bed")
def temp_bed(
    ctx: typer.Context,
    temp_c: Annotated[int, typer.Argument(help="Target bed temperature in C (0..120).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set target heatbed temperature."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_temperature", {"target": "bed", "temp_c": temp_c}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@temp_app.command("chamber")
def temp_chamber(
    ctx: typer.Context,
    temp_c: Annotated[int, typer.Argument(help="Target chamber temperature in C (0..70).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set target chamber temperature."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_temperature", {"target": "chamber", "temp_c": temp_c}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- fan sub-app ---


@fan_app.command("part")
def fan_part(
    ctx: typer.Context,
    pct: Annotated[int, typer.Argument(help="Fan percentage (0..100).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set part cooling fan percentage."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_fan", {"fan": "part", "pct": pct}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@fan_app.command("aux")
def fan_aux(
    ctx: typer.Context,
    pct: Annotated[int, typer.Argument(help="Fan percentage (0..100).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set auxiliary cooling fan percentage."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_fan", {"fan": "aux", "pct": pct}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@fan_app.command("chamber")
def fan_chamber(
    ctx: typer.Context,
    pct: Annotated[int, typer.Argument(help="Fan percentage (0..100).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set chamber fan percentage."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_fan", {"fan": "chamber", "pct": pct}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@fan_app.command("secondary-aux")
def fan_secondary_aux(
    ctx: typer.Context,
    pct: Annotated[int, typer.Argument(help="Fan percentage (0..100).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set secondary auxiliary fan percentage."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_fan", {"fan": "secondary_aux", "pct": pct}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- light sub-app ---


@light_app.command("chamber")
def light_chamber(
    ctx: typer.Context,
    state_val: Annotated[str, typer.Argument(help="on or off")],
    dual: Annotated[bool, typer.Option("--dual", help="Also toggle chamber_light2.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Turn chamber light on or off."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer, "chamber_light", {"on": _parse_on_off(state_val), "dual": dual}, dry_run=dry_run
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@light_app.command("heatbed")
def light_heatbed(
    ctx: typer.Context,
    state_val: Annotated[str, typer.Argument(help="on or off")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Turn heatbed status light on or off."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer, "heatbed_light", {"on": _parse_on_off(state_val)}, dry_run=dry_run
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- airduct sub-app ---


@airduct_app.command("cooling")
def airduct_cooling(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Switch airduct to Cooling mode (mode_id=0)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_airduct", {"mode_id": 0}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@airduct_app.command("heating")
def airduct_heating(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Switch airduct to Heating & Filtration mode (mode_id=1)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_airduct", {"mode_id": 1}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- motion sub-app ---


@motion_app.command("home")
def motion_home(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Home all printer axes (G28)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "home", {}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@motion_app.command("jog")
def motion_jog(
    ctx: typer.Context,
    axis: Annotated[str, typer.Argument(help="Axis: X, Y, or Z.")],
    distance_mm: Annotated[float, typer.Argument(help="Signed move distance in mm (-50..50, non-zero).")],
    speed: Annotated[int | None, typer.Option("--speed", help="Feedrate in mm/min.")] = None,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Jog X, Y, or Z axis safely (|distance| <= 50 mm)."""
    params: dict[str, Any] = {"axis": axis, "distance_mm": distance_mm}
    if speed is not None:
        params["speed"] = speed
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "move_axis", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@motion_app.command("extrude")
def motion_extrude(
    ctx: typer.Context,
    distance_mm: Annotated[int, typer.Argument(help="Extrude distance in mm (1..50).")] = 10,
    force: Annotated[bool, typer.Option("--force", help="Override cold-extrusion (<170 C) safety check.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Extrude filament (blocked below 170 C unless --force)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer,
            "extrude_retract",
            {"direction": "extrude", "distance_mm": distance_mm, "force": force},
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@motion_app.command("retract")
def motion_retract(
    ctx: typer.Context,
    distance_mm: Annotated[int, typer.Argument(help="Retract distance in mm (1..50).")] = 10,
    force: Annotated[bool, typer.Option("--force", help="Override cold-retraction (<170 C) safety check.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Retract filament (blocked below 170 C unless --force)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer,
            "extrude_retract",
            {"direction": "retract", "distance_mm": distance_mm, "force": force},
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@motion_app.command("tool")
def motion_tool(
    ctx: typer.Context,
    tool_idx: Annotated[int, typer.Argument(help="SwapTek tool index (0..8).")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Switch active SwapTek tool (T0..T8)."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "switch_tool", {"tool": tool_idx}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- ams sub-app ---


@ams_app.command("list")
def ams_list(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """List AMS units, drying zones, and spool slots."""

    def _fn(c: HubClient, s: CliState) -> dict[str, Any]:
        snap = c.get_status(s.printer)
        return {"printer_id": snap.get("id"), "ams": snap.get("ams") or {}}

    _run(ctx, _fn, json_flag=json_flag, formatter=_fmt_ams)


@ams_app.command("set")
def ams_set(
    ctx: typer.Context,
    slot: Annotated[int, typer.Option("--slot", min=0, help="0-indexed tray slot ID (0..8).")],
    filament_id: Annotated[str, typer.Option("--filament-id", help="Bambu filament profile ID, e.g. GFG00.")],
    tray_type: Annotated[str, typer.Option("--type", help="Filament type, e.g. PETG or PLA.")],
    ams_id: Annotated[int | None, typer.Option("--ams-id", help="AMS unit ID (default: 32 for H3C, else 0).")] = None,
    color: Annotated[str, typer.Option("--color", help="Hex RGBA/RGB color (e.g. FFFFFFFF or #000000).")] = "FFFFFFFF",
    min_temp: Annotated[int, typer.Option("--min-temp", help="Minimum nozzle temperature in C.")] = 230,
    max_temp: Annotated[int, typer.Option("--max-temp", help="Maximum nozzle temperature in C.")] = 260,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Configure filament profile and color for an AMS slot."""
    params: dict[str, Any] = {
        "slot_id": slot,
        "tray_info_idx": filament_id,
        "tray_type": tray_type,
        "color_hex": color,
        "nozzle_temp_min": min_temp,
        "nozzle_temp_max": max_temp,
    }
    if ams_id is not None:
        params["ams_id"] = ams_id
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "set_ams_filament", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("manual-spool")
def ams_manual_spool(
    ctx: typer.Context,
    slot: Annotated[int, typer.Option("--slot", min=1, max=9, help="1-based UI slot (1..9).")],
    remain_g: Annotated[int, typer.Option("--remain-g", min=0, max=5000, help="Remaining filament weight in grams.")],
    ams_id: Annotated[str, typer.Option("--ams-id", help="AMS unit ID.")] = "32",
    total_g: Annotated[int | None, typer.Option("--total-g", min=100, max=5000, help="Total spool weight in grams.")] = None,
    note: Annotated[str, typer.Option("--note", help="Optional note.")] = "",
    json_flag: JsonFlag = False,
) -> None:
    """Save a manual remaining-weight override in Hub SQLite."""
    _run(
        ctx,
        lambda c, s: c.set_manual_spool(
            s.printer, ams_id=ams_id, ui_slot=slot, remain_g=remain_g, total_g=total_g, note=note
        ),
        json_flag=json_flag,
        formatter=lambda d: f"Updated manual spool: slot={d.get('manual_spool', {}).get('ui_slot')} remain={d.get('manual_spool', {}).get('remain_g')}g",
    )


@ams_app.command("dry")
def ams_dry(
    ctx: typer.Context,
    temp: Annotated[int, typer.Option("--temp", help="Drying temperature in C (35..85).")] = 65,
    hours: Annotated[int, typer.Option("--hours", help="Drying duration in hours (1..72).")] = 8,
    ams_id: Annotated[int | None, typer.Option("--ams-id", help="AMS unit ID (default: 32 for H3C, else 0).")] = None,
    zone_id: Annotated[int | None, typer.Option("--zone-id", help="AMS 3H drying zone ID.")] = None,
    rotate: Annotated[bool, typer.Option("--rotate/--no-rotate", help="Rotate spool during drying.")] = False,
    force: Annotated[bool, typer.Option("--force", help="Override PLA softening safety interlock.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Start AMS filament drying (enforces PLA >=55 C bay safety interlock)."""
    params: dict[str, Any] = {
        "mode": 1,
        "temp_c": temp,
        "duration_hours": hours,
        "rotate_tray": rotate,
        "force_override": force,
    }
    if ams_id is not None:
        params["ams_id"] = ams_id
    if zone_id is not None:
        params["zone_id"] = zone_id
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "ams_drying", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("dry-stop")
def ams_dry_stop(
    ctx: typer.Context,
    ams_id: Annotated[int | None, typer.Option("--ams-id", help="AMS unit ID (default: 32 for H3C, else 0).")] = None,
    zone_id: Annotated[int | None, typer.Option("--zone-id", help="AMS 3H drying zone ID.")] = None,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Stop active AMS filament drying."""
    params: dict[str, Any] = {"mode": 0}
    if ams_id is not None:
        params["ams_id"] = ams_id
    if zone_id is not None:
        params["zone_id"] = zone_id
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "ams_drying", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("load")
def ams_load(
    ctx: typer.Context,
    ams_id: Annotated[int | None, typer.Option("--ams-id", help="AMS unit ID.")] = None,
    slot: Annotated[int, typer.Option("--slot", min=0, help="0-indexed slot ID.")] = 0,
    temp: Annotated[int, typer.Option("--temp", min=0, help="Target nozzle temperature in C (0 = auto).")] = 0,
    external: Annotated[bool, typer.Option("--external", help="Load from external spool holder.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Load filament from an AMS slot or external spool."""
    params: dict[str, Any] = {"slot_id": slot, "temperature": temp, "external": external}
    if ams_id is not None:
        params["ams_id"] = ams_id
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "load_filament", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("unload")
def ams_unload(
    ctx: typer.Context,
    ams_id: Annotated[int | None, typer.Option("--ams-id", help="AMS unit ID.")] = None,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Unload active filament back to AMS."""
    params: dict[str, Any] = {}
    if ams_id is not None:
        params["ams_id"] = ams_id
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "unload_filament", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("retry-load")
def ams_retry_load(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Retry stalled AMS filament load."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "retry_load_filament", {}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("done-load")
def ams_done_load(ctx: typer.Context, dry_run: DryRunFlag = False, json_flag: JsonFlag = False) -> None:
    """Confirm filament load completion."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "done_load_filament", {}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("read-rfid")
def ams_read_rfid(
    ctx: typer.Context,
    ams_id: Annotated[int, typer.Option("--ams-id", min=0, help="AMS unit ID.")] = 0,
    slot: Annotated[int, typer.Option("--slot", min=0, help="0-indexed slot ID.")] = 0,
    use_gcode: Annotated[bool | None, typer.Option("--gcode/--mqtt", help="Force M620 G-code vs ams_get_rfid.")] = None,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Trigger RFID spool read on an AMS slot."""
    params: dict[str, Any] = {"ams_id": ams_id, "slot_id": slot}
    if use_gcode is not None:
        params["use_gcode"] = use_gcode
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "read_rfid", params, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@ams_app.command("settings")
def ams_settings(
    ctx: typer.Context,
    ams_id: Annotated[int, typer.Option("--ams-id", min=0, help="AMS unit ID.")] = 0,
    startup_read: Annotated[bool, typer.Option("--startup-read/--no-startup-read", help="Read RFID on startup.")] = True,
    tray_read: Annotated[bool, typer.Option("--tray-read/--no-tray-read", help="Read RFID on spool insertion.")] = True,
    calibrate_remain: Annotated[bool, typer.Option("--calibrate-remain/--no-calibrate-remain", help="Calibrate remaining filament.")] = False,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Update AMS user settings."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer,
            "ams_user_setting",
            {
                "ams_id": ams_id,
                "startup_read_option": startup_read,
                "tray_read_option": tray_read,
                "calibrate_remain_flag": calibrate_remain,
            },
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- xcam sub-app ---


@xcam_app.command("set")
def xcam_set(
    ctx: typer.Context,
    module_name: Annotated[str, typer.Argument(help="XCam module (e.g. spaghetti_detector, first_layer_inspector).")],
    state_val: Annotated[str, typer.Argument(help="on or off")],
    halt: Annotated[bool, typer.Option("--halt/--no-halt", help="Pause print on detection.")] = True,
    sensitivity: Annotated[str, typer.Option("--sensitivity", help="low, medium, or high.")] = "medium",
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Enable or disable an XCam AI vision detector."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer,
            "xcam_control",
            {
                "module_name": module_name,
                "control": _parse_on_off(state_val),
                "print_halt": halt,
                "halt_print_sensitivity": sensitivity,
            },
            dry_run=dry_run,
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- sound sub-app ---


@sound_app.command("set")
def sound_set(
    ctx: typer.Context,
    state_val: Annotated[str, typer.Argument(help="on or off")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Enable or disable printer prompt sound."""
    _run(
        ctx,
        lambda c, s: c.execute_command(
            s.printer, "prompt_sound", {"enable": _parse_on_off(state_val)}, dry_run=dry_run
        ),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


@sound_app.command("buzzer")
def sound_buzzer(
    ctx: typer.Context,
    mode: Annotated[str, typer.Argument(help="silent, alarm, or beeping")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Set printer buzzer mode."""
    _run(
        ctx,
        lambda c, s: c.execute_command(s.printer, "buzzer", {"mode": mode}, dry_run=dry_run),
        json_flag=json_flag,
        formatter=_fmt_command_result,
    )


# --- camera sub-app ---


@camera_app.command("status")
def camera_status(ctx: typer.Context, json_flag: JsonFlag = False) -> None:
    """Show camera stream mode and availability."""
    _run(
        ctx,
        lambda c, s: c.camera_status(s.printer),
        json_flag=json_flag,
        formatter=lambda d: f"mode={d.get('mode')} live_available={d.get('live_available')} rtsp_enabled={d.get('rtsp_enabled')} resolution={d.get('resolution')}",
    )


@camera_app.command("snapshot")
def camera_snapshot(
    ctx: typer.Context,
    out: Annotated[Path, typer.Option("--out", help="Output JPEG file path.")] = Path("snap.jpg"),
    source: Annotated[str, typer.Option("--source", help="auto, rtsp, tcp6000, or timelapse.")] = "auto",
    json_flag: JsonFlag = False,
) -> None:
    """Capture a single JPEG camera snapshot to disk."""
    _run(
        ctx,
        lambda c, s: c.camera_snapshot(s.printer, source=source, out_path=out),
        json_flag=json_flag,
        formatter=lambda d: f"Saved {d.get('bytes')} bytes ({d.get('source')}) -> {d.get('out_path')}",
    )


@camera_app.command("switch")
def camera_switch(
    ctx: typer.Context,
    target: Annotated[str, typer.Argument(help="main, birdseye, 4, or 5.")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Switch liveview camera feed."""

    def _fn(c: HubClient, s: CliState) -> dict[str, Any]:
        cam_id = _CAMERA_MAP.get(target.strip().lower())
        if cam_id is None:
            raise CliValidationError(f"Invalid camera target '{target}'; use main, birdseye, 4, or 5.")
        return c.execute_command(s.printer, "switch_camera", {"camera_id": cam_id}, dry_run=dry_run)

    _run(ctx, _fn, json_flag=json_flag, formatter=_fmt_command_result)


# --- media sub-app ---


@media_app.command("list")
def media_list(
    ctx: typer.Context,
    media_type: Annotated[str, typer.Option("--type", help="timelapse or model.")] = "timelapse",
    json_flag: JsonFlag = False,
) -> None:
    """List timelapse videos or stored models over TCP 6000."""

    def _fmt(data: dict[str, Any]) -> str:
        files = data.get("files") or []
        if not files:
            return f"No {data.get('media_type')} files found."
        return "\n".join(
            f"{f.get('size', 0):>10}  {f.get('modified') or '-':<25}  {f.get('path')}"
            for f in files
        )

    _run(ctx, lambda c, s: c.list_media(s.printer, media_type=media_type), json_flag=json_flag, formatter=_fmt)


@media_app.command("download")
def media_download(
    ctx: typer.Context,
    remote_path: Annotated[str, typer.Argument(help="Remote path returned by `media list`.")],
    out: Annotated[Path | None, typer.Option("--out", help="Destination path (default: ./<filename>).")] = None,
    media_type: Annotated[str, typer.Option("--type", help="timelapse or model.")] = "timelapse",
    json_flag: JsonFlag = False,
) -> None:
    """Download a timelapse or model file over TCP 6000."""
    dest = out or Path(Path(remote_path.replace("\\", "/")).name or "media.bin")
    _run(
        ctx,
        lambda c, s: c.download_media(s.printer, remote_path=remote_path, out_path=dest, media_type=media_type),
        json_flag=json_flag,
        formatter=lambda d: f"Downloaded {d.get('bytes')} bytes -> {d.get('out_path')}",
    )


# --- files sub-app ---


@files_app.command("list")
def files_list(
    ctx: typer.Context,
    remote_dir: Annotated[str, typer.Argument(help="Remote directory on printer SD card.")] = "/",
    json_flag: JsonFlag = False,
) -> None:
    """List files on printer storage via FTPS."""

    def _fmt(data: dict[str, Any]) -> str:
        files = data.get("files") or []
        if not files:
            return f"Empty directory: {data.get('dir')}"
        return "\n".join(
            f"{'DIR ' if f.get('is_dir') else 'FILE'} {f.get('size', 0):>10}  {f.get('path')}"
            for f in files
        )

    _run(ctx, lambda c, s: c.list_files(s.printer, remote_dir=remote_dir), json_flag=json_flag, formatter=_fmt)


@files_app.command("upload")
def files_upload(
    ctx: typer.Context,
    local_file: Annotated[Path, typer.Argument(help="Local file to upload.")],
    remote: Annotated[str | None, typer.Option("--remote", help="Remote destination path (default: /<filename>).")] = None,
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Upload a file to printer storage via FTPS."""
    _run(
        ctx,
        lambda c, s: c.upload_file(s.printer, local_path=local_file, remote_path=remote, dry_run=dry_run),
        json_flag=json_flag,
        formatter=lambda d: (
            f"[dry-run] Would upload {d.get('local_path')} ({d.get('bytes')} bytes) -> {d.get('remote_path')}"
            if d.get("dry_run")
            else f"Uploaded {d.get('bytes')} bytes -> {d.get('remote_path')}"
        ),
    )


@files_app.command("download")
def files_download(
    ctx: typer.Context,
    remote_path: Annotated[str, typer.Argument(help="Remote file path on printer storage.")],
    out: Annotated[Path | None, typer.Option("--out", help="Local destination path (default: ./<filename>).")] = None,
    json_flag: JsonFlag = False,
) -> None:
    """Download a file from printer storage via FTPS."""
    dest = out or Path(Path(remote_path).name or "download.bin")
    _run(
        ctx,
        lambda c, s: c.download_file(s.printer, remote_path=remote_path, out_path=dest),
        json_flag=json_flag,
        formatter=lambda d: f"Downloaded {d.get('bytes')} bytes -> {d.get('out_path')}",
    )


@files_app.command("delete")
def files_delete(
    ctx: typer.Context,
    remote_path: Annotated[str, typer.Argument(help="Remote file path to delete via FTPS.")],
    dry_run: DryRunFlag = False,
    json_flag: JsonFlag = False,
) -> None:
    """Delete a file from printer storage via FTPS."""
    _run(
        ctx,
        lambda c, s: c.delete_file(s.printer, remote_path=remote_path, dry_run=dry_run),
        json_flag=json_flag,
        formatter=lambda d: (
            f"[dry-run] Would delete {d.get('path')}"
            if d.get("dry_run")
            else f"Deleted {d.get('deleted')}"
        ),
    )


def main() -> None:
    app(prog_name="bambu-hub")


if __name__ == "__main__":
    main()
