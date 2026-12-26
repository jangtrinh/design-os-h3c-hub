"""Bambu Lab MQTT protocol constants aligned with greghesp/ha-bambulab (2026-12-14)."""
from __future__ import annotations

from enum import IntEnum
from typing import Any


class HomeFlagValues(IntEnum):
    X_AXIS = 0x00000001
    Y_AXIS = 0x00000002
    Z_AXIS = 0x00000004
    VOLTAGE220 = 0x00000008
    XCAM_AUTO_RECOVERY_STEP_LOSS = 0x00000010
    CAMERA_RECORDING = 0x00000020
    AMS_CALIBRATE_REMAINING = 0x00000080
    SD_CARD_PRESENT = 0x00000100
    SD_CARD_ABNORMAL = 0x00000200
    AMS_AUTO_SWITCH = 0x00000400
    XCAM_ALLOW_PROMPT_SOUND = 0x00020000
    WIRED_NETWORK = 0x00040000
    FILAMENT_TANGLE_DETECT_SUPPORTED = 0x00080000
    FILAMENT_TANGLE_DETECTED = 0x00100000
    SUPPORTS_MOTOR_CALIBRATION = 0x00200000
    DOOR_OPEN = 0x00800000
    INSTALLED_PLUS = 0x04000000
    SUPPORTED_PLUS = 0x08000000


class PrintFunValues(IntEnum):
    # Bit 29: 1 when LAN Developer Mode is OFF (Cloud Auth control active).
    MQTT_SIGNATURE_REQUIRED = 0x20000000


class PrintFun2Values(IntEnum):
    # Bit 5: firmware accepts ams_filament_drying over MQTT.
    REMOTE_DRYING = 0x00000020


class PrintFlag3Values(IntEnum):
    AUTHORIZATION_CONTROL_ENABLED = 0x00000010
    AUTHORIZATION_CONTROL_SUPPORTED = 0x00010000


class StatFlagValues(IntEnum):
    DOOR_OPEN = 0x00800000
    TOP_COVER_OPEN = 0x01000000


SPEED_PROFILES: dict[int, tuple[str, int]] = {
    1: ("Silent", 50),
    2: ("Standard", 100),
    3: ("Sport", 124),
    4: ("Ludicrous", 166),
}

AIRDUCT_MODES: dict[int, str] = {
    0: "Cooling",
    1: "Heating & Filtration",
}

STAGES: dict[int, str] = {
    -1: "Idle",
    0: "Printing",
    1: "Auto Bed Leveling",
    2: "Heatbed Preheating",
    3: "Sweeping XY Mech Mode",
    4: "Changing Filament",
    5: "M400 Pause",
    6: "Paused (Filament Runout)",
    7: "Heating Hotend",
    8: "Calibrating Extrusion",
    9: "Scanning Bed Surface",
    10: "Inspecting First Layer",
    11: "Identifying Build Plate Type",
    12: "Calibrating Micro Lidar",
    13: "Homing Toolhead",
    14: "Cleaning Nozzle Tip",
    15: "Checking Extruder Temp",
    16: "Paused (User)",
    17: "Paused (User)",
    18: "Paused (Front Cover Falling)",
    19: "Calibrating Micro Lidar",
    20: "Calibrating Extrusion Flow",
    21: "Paused (Nozzle Temp Malfunction)",
    22: "Paused (Heatbed Temp Malfunction)",
    24: "Filament Unloading",
    25: "Paused (Step Loss)",
    26: "Filament Loading",
    27: "Calibrating Motor Noise",
    29: "Paused (Air Printing)",
    82: "Heatbed Stabilizing",
    255: "Idle",
}

HMS_SEVERITY_LEVELS: dict[int | str, str] = {
    "default": "unknown",
    1: "fatal",
    2: "serious",
    3: "common",
    4: "info",
}

HMS_MODULES: dict[int | str, str] = {
    "default": "unknown",
    0x05: "mainboard",
    0x0C: "xcam",
    0x07: "ams",
    0x08: "toolhead",
    0x03: "mc",
}

# Routine progress status codes reported via HMS array rather than hardware faults.
HMS_STATUS_CODES: frozenset[str] = frozenset({
    "0C00_0300_0003_000B",
})

KNOWN_HEX_COLORS: dict[str, str] = {
    "000000": "Black",
    "FFFFFF": "White",
    "009639": "Green",
    "FF671F": "Orange",
    "0078BF": "Blue",
    "C12E1F": "Red",
    "F4EE2A": "Yellow",
    "8E9089": "Gray",
    "7F7E83": "Dark Gray",
    "A6A9AA": "Silver",
    "545454": "Charcoal",
}

MODEL_CAPABILITIES: dict[str, dict[str, Any]] = {
    "H3C": {
        "name": "Bambu Lab H3C",
        "swaptek_slots": 9,
        "ams_3h": True,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [330, 320, 325],
    },
    "P3C": {
        "name": "Bambu Lab P3C",
        "swaptek_slots": 9,
        "ams_3h": True,
        "camera": "rtsp",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [330, 320, 325],
    },
    "H2D": {
        "name": "Bambu Lab H2D",
        "swaptek_slots": 0,
        "dual_nozzle": True,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [350, 320, 325],
    },
    "H2DPRO": {
        "name": "Bambu Lab H2D Pro",
        "swaptek_slots": 0,
        "dual_nozzle": True,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [350, 320, 325],
    },
    "H2C": {
        "name": "Bambu Lab H2C",
        "swaptek_slots": 0,
        "dual_nozzle": True,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [350, 320, 325],
    },
    "H2S": {
        "name": "Bambu Lab H2S",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [340, 320, 340],
    },
    "X2D": {
        "name": "Bambu Lab X2D",
        "swaptek_slots": 0,
        "dual_nozzle": True,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": True,
        "bed_mm": [256, 256, 256],
    },
    "A2L": {
        "name": "Bambu Lab A2L",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "tcp6000_image",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "P2S": {
        "name": "Bambu Lab P2S",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": True,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "P1S": {
        "name": "Bambu Lab P1S",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "tcp6000_image",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "P1P": {
        "name": "Bambu Lab P1P",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "tcp6000_image",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "X1C": {
        "name": "Bambu Lab X1C",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "rtsp",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "A1": {
        "name": "Bambu Lab A1",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "tcp6000_image",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [256, 256, 256],
    },
    "A1MINI": {
        "name": "Bambu Lab A1 Mini",
        "swaptek_slots": 0,
        "ams_3h": False,
        "camera": "tcp6000_image",
        "airduct": False,
        "chamber_heater": False,
        "bed_mm": [180, 180, 180],
    },
}


def get_model_capabilities(model: str) -> dict[str, Any]:
    return MODEL_CAPABILITIES.get(
        (model or "H3C").upper(),
        MODEL_CAPABILITIES["H3C"],
    )

# A 2.85 mm spool on the AMS 3H rack is reported as virtual slot 255 - slot; 254 and 255 are the external spool.
WIDE_SPOOL_IDS = range(247, 254)
