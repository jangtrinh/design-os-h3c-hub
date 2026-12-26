# Bambu Hub

Local-first multi-printer monitoring and control hub for Bambu Lab printers (**H3C**, **H2D / H2D Pro / H2C / H2S**, **A2L**, **X2D / X1C**, **P3C / P2S / P1S / P1P**, **A1 / A1 Mini**), served from a single FastAPI + React/Vite process on `127.0.0.1:4109`.

![Bambu Hub Overview](docs/screenshots/overview-desktop.png)

## Quick Start

1. Clone and start the hub (bootstraps `.venv` from `requirements.txt` via `uv` or `python3 -m venv`, builds `frontend/dist` if missing, and starts Uvicorn):

   ```bash
   git clone https://github.com/jangtrinh/design-os-h3c-hub.git && cd design-os-h3c-hub && ./run.sh
   ```

2. Open `http://127.0.0.1:4109` in your browser.

---

## Screenshots

### Guided Onboarding (LAN & Slicer Auto-Discovery)
![Guided Onboarding Desktop](docs/screenshots/onboarding-desktop.png)

### Controls & Dry-Run Safety
![Controls View](docs/screenshots/controls-desktop.png)

### Studio 3MF Queue
![Studio Queue View](docs/screenshots/queue-desktop.png)

### Responsive Mobile Views
<table>
  <tr>
    <th align="center">Overview (375px)</th>
    <th align="center">Onboarding (375px)</th>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/overview-mobile.png" alt="Bambu Hub Mobile Overview" width="280" /></td>
    <td align="center"><img src="docs/screenshots/onboarding-mobile.png" alt="Bambu Hub Mobile Onboarding" width="280" /></td>
  </tr>
</table>

<details>
<summary>Media &amp; Timelapse Browser (TCP 6000)</summary>

![Media Browser](docs/screenshots/media-desktop.png)

</details>

---

## Onboarding & Connection Guide

### Auto-Discovery (`GET /api/onboarding/discover`)

Bambu Hub discovers printers without manual credential entry when available:

- **Slicer Configs:** Reads `access_code` / `user_access_code` maps from local `BambuStudio.conf` or `OrcaSlicer.conf`:
  - **macOS:** `~/Library/Application Support/BambuStudio/BambuStudio.conf`, `~/Library/Application Support/OrcaSlicer/OrcaSlicer.conf`
  - **Linux:** `~/.config/BambuStudio/BambuStudio.conf`, `~/.config/OrcaSlicer/OrcaSlicer.conf`
  - **Windows:** `%APPDATA%\BambuStudio\BambuStudio.conf`, `%APPDATA%\OrcaSlicer\OrcaSlicer.conf`
- **Active Slicer Sockets:** Checks established `TLS:8883` connections from `BambuStudio` / `OrcaSlicer` (`lsof`) for RFC 1918 printer IPs.
- **Passive LAN SSDP:** Listens on `239.255.255.250` (`UDP 2021` and `1990`) for Bambu Lab LAN announcements.
- **Test Connection (`POST /api/onboarding/test-connection`):** Runs a strictly read-only TLS `8883` MQTT probe (`bblp` + `pushall`, never mutates printer state) and reports `connected`, `auth_failed`, `serial_mismatch`, `unreachable`, `invalid_ip`, or `missing_credentials`.

### Manual Setup (Printer Touchscreen Paths)

If your printer is not in a local slicer config, find its **LAN IP**, **8-char LAN Access Code**, and **Serial Number** on the printer screen:

| Model | LAN IP | 8-Char LAN Access Code | Serial Number |
| :--- | :--- | :--- | :--- |
| **H2D / H3C** | `Settings -> WLAN` | `Settings -> WLAN` | `Settings -> Device` |
| **X1C** | `Settings -> Network` | `Settings -> Network` | `Settings -> General -> Device Info` |
| **P1S / P1P** | `Settings -> WLAN` | `Settings -> WLAN` | `Settings -> Device` |
| **A1 / A1 Mini** | `Settings -> LAN Only Mode` / `Wi-Fi` | `Settings -> LAN Only Mode` / `Wi-Fi` | `Settings -> Device` |

When registering via `POST /api/printers` without an `id`, the backend derives a slug from `name` (or use `import_id` such as `studio:0` to resolve the serial and access code server-side from slicer config).

---

## Printer Control Modes

| Mode | Printer Setting | Hub Behavior |
| :--- | :--- | :--- |
| **Cloud** (`read_only_cloud`) | Default Cloud-bound mode (`MQTT_SIGNATURE_REQUIRED = 1`) | Full live telemetry, AMS / SwapTek state, HMS decoding, and `dry_run=true` payload previews. Write commands (`POST /api/printers/{id}/command`) return HTTP `409 Conflict`. |
| **LAN Liveview** | `Network -> LAN Only Liveview` enabled (Cloud stays active) | Adds local `RTSPS:322` camera streaming (`backend/protocol/camera_service.py`) while keeping Cloud access. |
| **LAN + Dev Mode** (`unlocked_lan_dev`) | `LAN Only Mode` + `Developer Mode` enabled (`MQTT_SIGNATURE_REQUIRED = 0`) | Unlocks local commands (pause/stop, lights, fans, temperatures, AMS drying with PLA safety interlock, and `FTPS:990` `.3mf` upload + `project_file` print start with `bed_clear_confirmed=true`). |
| **Not ready** (`offline`) | Not connected, or no full status report yet on this connection | Telemetry is shown as it arrives. Writes return HTTP `503` until the printer has reported its mode, job and spools. |

### When a write is refused

These checks are the same for the web UI, the API and both CLI modes. `dry_run=true` previews skip the first two.

- **State unknown (`503`, CLI exit `1`):** no full status report since the last connect. `pause`, `stop`, stopping a dryer and setting a heater to `0` are never held back by this. In CLI `--mode direct` they still need the printer to answer at least once, since silence can mean a wrong serial.
- **Job active (`422`, CLI exit `3`):** new prints, homing, jogging and tool changes are refused while a job is running or paused. Extruding, loading, unloading and reading RFID are refused while it is running and allowed during a pause.
- **Drying at 55 °C or more (`422`, CLI exit `3`):** refused when the heated bay holds PLA or a spool the hub cannot identify, or when the printer has not reported that AMS unit. The drying command has no zone field and the AMS 3H heats its two-slot bay, so that bay is checked whatever `zone_id` says. Set the filament type of an unidentified spool, or pass `force_override=true`.
- **Unknown field, query or parameter (`422` / `400`, CLI exit `2`):** a misspelled name such as `dryRun` is an error and nothing is sent.
- **Studio print (`404` / `400`):** the named 3MF variant must exist and contain G-code for the chosen plate.
- **AMS mapping (`400`, CLI exit `2`):** `ams_mapping` holds one slot number per filament of the file, `-1` if the plate does not use it. AMS 3H slots 1-9 are `28`-`36`, AMS 3P slots start at `37` and a regular AMS starts at `0`. A slot the printer did not report, or a used filament without a slot, is refused before the upload. For an H3C pass `--ams-mapping`, because the default is slot `0`.
- **Colour not loaded (Queue view):** the Queue opens the sliced file named in the print plan and assigns an AMS slot to each filament of that file. When a colour is not loaded, or the AMS has not reported, it says so and both launch buttons stay disabled.

---

## Headless CLI

Control and monitor printers directly from the terminal without opening the web UI via `./bambu-hub` (auto-bootstraps `.venv` if needed) or `.venv/bin/bambu-hub`:

```bash
./bambu-hub discover --json
./bambu-hub status --json
./bambu-hub --mode direct --ip <printer-ip> --serial <serial> --access-code <access-code> status
```

### Transport Modes & Global Flags

- **Transport selection (`--mode auto|hub|direct`, env `BAMBU_HUB_MODE`):**
  - `auto` *(default)*: Uses the running Hub daemon (`--hub-url` / `BAMBU_HUB_URL`, default `http://127.0.0.1:4109`) if `/api/health` is reachable; otherwise falls back to direct LAN protocols (`TLS:8883` MQTT, `FTPS:990`, `TCP:6000`).
  - `hub`: Requires the Hub REST API daemon (`./bambu-hub serve`).
  - `direct`: Connects directly to the printer over LAN using Hub SQLite credentials or ad-hoc flags.
- **Printer targeting:** `--printer` / `-p` or `BAMBU_HUB_PRINTER` (auto-selected when only one printer is configured).
- **Ad-hoc direct credentials (bypass Hub DB):** `--ip`, `--serial`, `--access-code`, `--model` (default `H3C`), `--import-id` (e.g. `studio:0`), plus `--timeout` (seconds, default `10.0`).
- **JSON & safety flags:**
  - `--json`: Emits machine-readable JSON (NDJSON for `watch`); accepted either before or after subcommands (e.g. `./bambu-hub --json status` or `./bambu-hub status --json`).
  - `--dry-run`: Available on write commands to preview MQTT payloads / FTPS paths without sending to the printer.
  - `--bed-clear`: Required on `print file` and `print sd` unless `--dry-run` is passed.

### Exit Codes

| Code | Meaning |
| :--- | :--- |
| `0` | Success |
| `1` | Network / transport error (unreachable printer, MQTT auth failure, Hub daemon unavailable, FTPS / TCP 6000 error) |
| `2` | Validation or CLI input error (invalid arguments, missing `--bed-clear`, ambiguous or missing printer) |
| `3` | Hardware safety interlock triggered (e.g. AMS drying `>= 55 C` with PLA in bay, cold nozzle extrusion/retraction `< 170 C` without `--force`, or homing / jogging / printing over an active job) |
| `4` | Blocked by read-only Cloud Mode (`read_only_cloud`; enable LAN-Only + Developer Mode to unlock writes) |

### Command Reference

| Command | Subcommands / Usage | Description |
| :--- | :--- | :--- |
| `discover` | `discover` | List local slicer configs and LAN SSDP printer candidates (masked serials). |
| `test` | `test --ip <ip> [--serial ... \| --import-id ...]` | Non-destructive `TLS:8883` MQTT handshake check. |
| `status` | `status` | Live telemetry, thermals, job progress, fans, and AMS summary. |
| `hms` | `hms` | Active HMS alerts and print error details. |
| `audit` | `audit [--limit N]` | Recent command audit log entries (`1..200`). |
| `watch` | `watch [--interval S] [--count N]` | Continuously poll status (`--json` emits NDJSON). |
| `gcode` | `gcode <line> [--dry-run]` | Send raw G-code line(s). |
| `actions` | `actions` | List all supported Hub command actions. |
| `serve` | `serve [--host ...] [--port ...] [--reload]` | Launch the FastAPI Bambu Hub daemon headlessly. |
| `printers` | `list`, `add`, `remove <id>` | Manage printers in Hub SQLite storage. |
| `job` | `pause`, `resume`, `stop`, `speed <level>`, `skip <obj_ids...>` | Control active print jobs (`silent\|standard\|sport\|ludicrous` or `1..4`). |
| `print` | `file <path>`, `sd <remote_path>` | Upload `.3mf` / start print from local or SD storage (`--bed-clear` or `--dry-run`). |
| `temp` | `nozzle <0..350>`, `bed <0..120>`, `chamber <0..70>` | Set target nozzle, bed, or chamber temperatures. |
| `fan` | `part <pct>`, `aux <pct>`, `chamber <pct>`, `secondary-aux <pct>` | Set cooling and chamber fan percentages (`0..100`). |
| `light` | `chamber <on\|off> [--dual]`, `heatbed <on\|off>` | Control chamber and heatbed LEDs. |
| `airduct` | `cooling`, `heating` | Switch H3C/dual-chamber airduct mode. |
| `motion` | `home`, `jog <X\|Y\|Z> <mm>`, `extrude [mm]`, `retract [mm]`, `tool <0..8>` | Home, safe jog (`\|mm\| <= 50`), extrude/retract (`--force` overrides `< 170 C`), SwapTek tool switch. |
| `ams` | `list`, `set`, `manual-spool`, `dry`, `dry-stop`, `load`, `unload`, `retry-load`, `done-load`, `read-rfid`, `settings` | Inspect and control AMS / AMS 3H slots, drying (with PLA safety interlock), RFID, and manual spool weights. |
| `xcam` | `set <module> <on\|off> [--halt/--no-halt] [--sensitivity ...]` | Configure AI vision detectors (e.g. `spaghetti_detector`). |
| `sound` | `set <on\|off>`, `buzzer <silent\|alarm\|beeping>` | Control prompt sound and printer buzzer. |
| `camera` | `status`, `snapshot [--out snap.jpg] [--source ...]`, `switch <main\|birdseye\|4\|5>` | Check camera status, capture JPEG snapshot, switch feeds. |
| `media` | `list [--type timelapse\|model]`, `download <remote_path>` | List and download `TCP:6000` timelapses or models. |
| `files` | `list [dir]`, `upload <local>`, `download <remote>`, `delete <remote>` | Browse, upload, download, and delete SD/FTPS files. |

---

## Configuration Environment Variables

Set in `.env` (sourced automatically by `./run.sh`) or your shell environment:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `BAMBU_HUB_HOST` | `127.0.0.1` | Bind host for Uvicorn (`backend/config.py`). |
| `BAMBU_HUB_PORT` | `4109` | Bind port for Uvicorn (`backend/config.py`). |
| `BAMBU_HUB_ALLOWED_HOSTS` | *(unset)* | Extra host names, separated by commas, that may be used to open the hub. `localhost`, `*.localhost`, IP addresses and `BAMBU_HUB_HOST` always work; other names get HTTP `403`. |
| `BAMBU_HUB_ALLOW_PUBLIC_IP` | *(unset)* | Set to `1` to let the hub and the CLI connect to a printer at a public IP address. By default the access code is only sent to private, loopback, link-local and VPN (`100.64.0.0/10`) addresses. |
| `BAMBU_HUB_DATA_DIR` | `./data` | Directory for SQLite DB (`bambu_hub.db`) and `media_cache/`. |
| `BAMBU_STUDIO_REPO` | `../h3c-print-studio` | Optional local print-studio repo for `/api/studio/*`; returns `studio_configured: false` when absent. |
| `BAMBU_STUDIO_CONF` | *(auto-detect)* | Explicit override path to `BambuStudio.conf` or `OrcaSlicer.conf`. |
| `BAMBU_HUB_AUTO_SEED` | *(unset)* | Set to `1` to seed `h3c-main` from local slicer socket + config on startup (`HubStorage.seed_defaults`). Fresh clones start with `0` printers. |
| `H3C_IP` | *(unset)* | Optional LAN IP override for discovery / `h3c-main`. |
| `H3C_SERIAL` | *(unset)* | Optional serial override for `h3c-main` in `resolve_printer_credentials()`. |
| `H3C_ACCESS_CODE` | *(unset)* | Optional 8-char LAN access code override for `h3c-main` in `resolve_printer_credentials()`. |

---

## Architecture & Security

- **Single-Port Local Server:** `backend/app.py` (`create_app`) serves `/api/*`, `/ws`, and static SPA assets from `frontend/dist` on `http://127.0.0.1:4109`.
- **Local Printer Protocols:** `MqttManager` / `PrinterWorker` maintain persistent `TLS:8883` MQTT connections (`backend/protocol/mqtt_manager.py`), alongside `FTPS:990` (`ftps_client.py`), `TCP:6000` (`media_tcp6000.py`), and `RTSPS:322` (`camera_service.py`).
- **Zero-Secret APIs:** Access codes and raw serials stay on disk in local SQLite (`data/bambu_hub.db`) or local slicer `.conf` files. Discovery returns opaque `import_id` handles (`studio:<n>`), `mask_serial()` truncates serials to `XXXX***`, and `sanitize_value()` strips secrets from HTTP and WebSocket responses.
- **Local Printers Only:** `backend/protocol/printer_address.py` checks the address before every connection that carries the access code. A host name is resolved once and the hub connects to the address it checked. See `BAMBU_HUB_ALLOW_PUBLIC_IP`.
- **Local Callers Only:** The hub has no login. `backend/local_access.py` refuses requests that come from another web origin or use a host name the hub does not know (see `BAMBU_HUB_ALLOWED_HOSTS`).

---

## Running Tests & Building Frontend

Python dependencies are listed in `requirements.txt` (`pyproject.toml` configures Python `>=3.12` and `pytest`):

```bash
# Run backend test suite (without syncing away requirements.txt packages)
uv run --no-sync pytest -q
# Or directly with the bootstrapped venv:
.venv/bin/pytest -q

# Typecheck & build frontend SPA into frontend/dist
pnpm --dir frontend run build
```

`test_api_studio_bridge_real_repo` needs the optional print-studio repo (`BAMBU_STUDIO_REPO`) and is skipped without it.

---

## License

[PolyForm Shield 1.0.0](LICENSE). The source is available to read, use and change, but not to build a competing product. Alert tables, printer pictures and the font come from other projects and keep their own licenses, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
