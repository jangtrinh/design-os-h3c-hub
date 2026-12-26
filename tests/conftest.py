import json
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any

import pytest


@pytest.fixture
def h3c_sample_payload() -> dict[str, Any]:
    return {
        "gcode_state": "FINISH",
        "mc_percent": 100,
        "mc_remaining_time": 0,
        "layer_num": 909,
        "total_layer_num": 909,
        "subtask_name": "nodestack-service-pack-v19-xl-petg-h3c-black-drawers_P9 Black Hopper XL & Gridfinity 3x4",
        "gcode_file": "/data/Metadata/plate_9.gcode",
        "spd_lvl": 2,
        "spd_mag": 100,
        "wifi_signal": "-33dBm",
        "stg_cur": 255,
        "fun": "14021FD1BB0F9CB7",
        "fun2": "19F833B7F",
        "home_flag": -1066965864,
        "cooling_fan_speed": 0,
        "big_fan1_speed": 0,
        "big_fan2_speed": 0,
        "heatbreak_fan_speed": 0,
        "lights_report": [{"node": "chamber_light", "mode": "off"}],
        "ipcam": {
            "rtsp_url": "disable",
            "resolution": "1080p",
            "tl_internal_free_kb": 811393,
            "tl_internal_total_kb": 962560,
        },
        "xcam": {"printing_monitor": True, "spaghetti_detector": True},
        "RefillInfo": [
            {
                "chain_fila": "GFG00",
                "color": {"cnum": 1, "col": ["000000FF"], "ctype": 2},
                "spool": [{"ext": 0, "pos": 8193}, {"ext": 0, "pos": 8196}],
                "tag": "GFG00_2_1_000000FF_S_0.4",
            },
            {
                "chain_fila": "GFG00",
                "color": {"cnum": 1, "col": ["FFFFFFFF"], "ctype": 2},
                "spool": [{"ext": 0, "pos": 8194}, {"ext": 0, "pos": 8200}],
                "tag": "GFG00_2_1_FFFFFFFF_S_0.4",
            },
        ],
        "ams": {
            "ams": [
                {
                    "id": "32",
                    "dry_info": "1",
                    "zone_info": [
                        {"zone_id": 0, "zone_slots": [5, 7], "temp": 38.9, "humidity_raw": 34, "humidity": 1, "zone_dry_info": "1", "dry_time": 0},
                        {"zone_id": 1, "zone_slots": [0, 1, 2, 3, 4, 6, 8], "temp": 39.2, "humidity_raw": 39, "humidity": 1, "zone_dry_info": "0", "dry_time": 0},
                    ],
                    "tray": [
                        {"id": "0", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "009639FF", "remain": 85, "remain_g": 857, "tray_info_idx": "GFG00", "tray_id_name": "G00-G00", "tag_uid": "642F330F00000100"},
                        {"id": "1", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "000000FF", "remain": 73, "remain_g": 739, "tray_info_idx": "GFG00", "tray_id_name": "G00-K00", "tag_uid": "7E30B59C00000100"},
                        {"id": "2", "tray_type": "PETG", "tray_sub_brands": "", "tray_color": "FFFFFFFF", "remain": -1, "remain_g": -1, "tray_info_idx": "GFG00", "tray_id_name": "", "tag_uid": "0000000000000000"},
                        {"id": "3", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "7F7E83FF", "remain": 100, "remain_g": 1000, "tray_info_idx": "GFG00", "tray_id_name": "G00-D00", "tag_uid": "1111222200000100"},
                        {"id": "4", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "000000FF", "remain": 58, "remain_g": 581, "tray_info_idx": "GFG00", "tray_id_name": "G00-K00", "tag_uid": "2222333300000100"},
                        {"id": "5", "tray_type": "PETG", "tray_sub_brands": "", "tray_color": "000000FF", "remain": 97, "remain_g": 978, "tray_info_idx": "GFG99", "tray_id_name": "", "tag_uid": "0000000000000000"},
                        {"id": "6", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "FF671FFF", "remain": 10, "remain_g": 101, "tray_info_idx": "GFG00", "tray_id_name": "G00-A00", "tag_uid": "4444555500000100"},
                        {"id": "7", "tray_type": "", "tray_sub_brands": "", "tray_color": "00000000", "remain": -1, "remain_g": -1, "tray_info_idx": "", "tray_id_name": "", "tag_uid": "0000000000000000"},
                        {"id": "8", "tray_type": "PETG", "tray_sub_brands": "PETG Basic", "tray_color": "FFFFFFFF", "remain": 11, "remain_g": 116, "tray_info_idx": "GFG00", "tray_id_name": "G00-W00", "tag_uid": "6666777700000100"},
                    ],
                }
            ]
        },
        "device": {
            "bed": {"info": {"temp": 49}},
            "ctc": {"info": {"temp": 40}},
            "extruder": {"info": [{"id": 0, "snow": 8193, "temp": 42, "htar": 0}], "state": 1},
            "plate": {"cur_id": "P0103"},
            "cam": {"timelapse_path": "/userdata/media/timelapse/video_2026-12-14_00-08-25_main.mp4"},
            "airduct": {
                "modeCur": 0,
                "parts": [{"id": 160, "state": 0}, {"id": 240, "state": 10}],
            },
            "nozzle": {
                "info": [
                    {"addr_id": i, "id": 16 + i, "type": "HT01" if i == 7 else "HS01", "diameter": 0.4, "temp": 41, "tm": 350, "c_t": 10 + i, "p_t": 3600 * (i + 1), "snow": 8192 + i, "fila_id": "" if i in (3, 7) else "GFG00", "color_m": "000000FF" if i == 1 else ("00000000" if i in (3, 7) else "FFFFFFFF"), "wear": 0.0}
                    for i in range(9)
                ]
            },
        },
        "hms": [],
        "print_error": 0,
    }


HUB_URL = "http://127.0.0.1:4109"
LAN_DEV_FUN = "3EC18FFF9CFF"


class _Published:
    def __init__(self, delivered: bool) -> None:
        self._delivered = delivered

    def wait_for_publish(self, timeout: float | None = None) -> None:
        return None

    def is_published(self) -> bool:
        return self._delivered


class FakePrinterLink:
    """In-memory stand-in for paho's client: records what the hub sends, replays what a printer reports."""

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.on_connect = self.on_disconnect = self.on_message = None
        self.requests: list[dict[str, Any]] = []
        self.answers: list[dict[str, Any]] = []  # frames replayed when the hub asks for a full report
        self.delivers = True
        self._up = False

    def tls_set_context(self, _ctx: Any) -> None: ...

    def username_pw_set(self, _user: str, _password: str) -> None: ...

    def connect(self, _host: str, _port: int, keepalive: int = 0) -> None: ...

    def subscribe(self, _topic: str, qos: int = 0) -> None: ...

    def loop_start(self) -> None:
        self._up = True
        self.on_connect(self, None, None, 0, None)

    def loop_stop(self) -> None: ...

    def disconnect(self) -> None:
        self._up = False

    def is_connected(self) -> bool:
        return self._up

    def publish(self, _topic: str, payload: str, qos: int = 0) -> _Published:
        request = json.loads(payload)
        self.requests.append(request)
        if "pushing" in request:
            for frame in self.answers:
                self.report(frame)
        return _Published(self.delivers)

    @property
    def commands(self) -> list[dict[str, Any]]:
        return [r for r in self.requests if "pushing" not in r]

    def report(self, print_payload: dict[str, Any]) -> None:
        body = json.dumps({"print": print_payload}).encode()
        self.on_message(self, None, SimpleNamespace(payload=body))

    def drop(self) -> None:
        self._up = False
        self.on_disconnect(self, None, None, 0, None)


class LiveHub:
    """A hub app whose single printer worker runs its real loop against a FakePrinterLink."""

    def __init__(self, api: Any, links: list[FakePrinterLink], store: Any) -> None:
        self.api = api
        self.links = links
        self.store = store

    @property
    def link(self) -> FakePrinterLink:
        return self.links[-1]

    def wait_for_link(self, count: int = 1) -> None:
        deadline = time.monotonic() + 4
        while not (len(self.links) >= count and self.link.is_connected()):
            assert time.monotonic() < deadline, "the hub never connected"
            time.sleep(0.01)

    def command(self, action: str, params: dict[str, Any] | None = None, **body: Any) -> Any:
        return self.api.post(
            "/api/printers/lab/command", json={"action": action, "params": params or {}, **body}
        )


@pytest.fixture
def full_report(h3c_sample_payload) -> dict[str, Any]:
    """Complete status frame from an H3C in LAN-Only + Developer Mode, idle, PETG in every slot."""
    return {"command": "push_status", "msg": 0, **h3c_sample_payload, "fun": LAN_DEV_FUN}


@pytest.fixture
def make_hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from fastapi.testclient import TestClient

    from backend.app import create_app
    from backend.protocol import mqtt_manager
    from backend.storage import HubStorage
    from backend.studio_bridge import StudioBridge

    links: list[FakePrinterLink] = []

    def new_link(*args: Any, **kwargs: Any) -> FakePrinterLink:
        link = FakePrinterLink(*args, **kwargs)
        links.append(link)
        return link

    monkeypatch.setattr(mqtt_manager.mqtt, "Client", new_link)
    opened: list[Any] = []

    def _make(first_report: dict[str, Any] | None, studio_root: Path | None = None) -> LiveHub:
        store = HubStorage(db_path=tmp_path / "hub.db")
        store.upsert_printer({
            "id": "lab",
            "name": "Lab H3C",
            "model": "H3C",
            "ip": "192.0.2.50",
            "serial": "32X0TEST000001",
            "cred_source": "custom",
            "access_code": "TESTCODE1",
        })
        manager = mqtt_manager.MqttManager(store)
        app = create_app(store, manager, StudioBridge(studio_root or tmp_path / "no-studio"))
        api = TestClient(app, base_url=HUB_URL)
        api.__enter__()
        opened.append(api)
        hub = LiveHub(api, links, store)
        hub.wait_for_link()
        if first_report is not None:
            hub.link.report(first_report)
        return hub

    yield _make
    for api in opened:
        api.__exit__(None, None, None)
