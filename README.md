# Bambu Hub

Local-first multi-printer monitoring and control hub for Bambu Lab printers (**H3C**, **H2D / H2D Pro / H2C / H2S**, **A2L**, **X2D / X1C**, **P3C / P2S / P1S / P1P**, **A1 / A1 Mini**), served from a single FastAPI + React/Vite process on `127.0.0.1:4109`.

## Quick Start

1. Clone and start the hub (bootstraps `.venv` from `requirements.txt` via `uv` or `python3 -m venv`, builds `frontend/dist` if missing, and starts Uvicorn):

   ```bash
   git clone <repo-url> && cd bambu-hub && ./run.sh
   ```

2. Open `http://127.0.0.1:4109` in your browser.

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

---

## Configuration Environment Variables

Set in `.env` (sourced automatically by `./run.sh`) or your shell environment:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `BAMBU_HUB_HOST` | `127.0.0.1` | Bind host for Uvicorn (`backend/config.py`). |
| `BAMBU_HUB_PORT` | `4109` | Bind port for Uvicorn (`backend/config.py`). |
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
