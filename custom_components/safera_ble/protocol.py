"""Decoders for the documented Safera BLE reports."""

from __future__ import annotations

import struct
from enum import IntEnum
from typing import Any

SENSOR_REPORT_LENGTH = 53
HOOD_REPORT_LENGTH = 64
SENSOR_REPORT_FORMAT = struct.Struct("<HHHHBBHHBHHIBBBBBBhhBHIHBBBBHHBbB")
DCV_ENTRY_FORMAT = struct.Struct("<bBBBBBBBBHHbB")
DCV_HEADER_LENGTH = 4
DCV_ENTRY_LENGTH = 15
LIGHT_COLOR_TEMP_MIN_KELVIN = 2700
LIGHT_COLOR_TEMP_MAX_KELVIN = 5000
HOOD_MOTOR_STEP_VALUE_PER_LEVEL = 30

DEVICE_COMMAND_UUID = "0000babe-1212-efde-1523-785fef13d123"
READ_SETTINGS_UUID = "0000dcba-1212-efde-1523-785fef13d123"
HOOD_MOTOR_SPEED_COUNT_OFFSET = 0x55
HOOD_LIGHT_STEP_COUNT_OFFSET = 0x66


class SaferaCommand(IntEnum):
    """Hood commands used by this integration."""

    SET_HOOD_MOTOR_SPEED_STEP = 0x2001
    SET_HOOD_MOTOR_AUTO_MODE = 0x2004
    SET_HOOD_LIGHT_PRESET = 0x2005
    SET_HOOD_LIGHT_BRIGHTNESS = 0x2006
    SET_HOOD_LIGHT_TEMPERATURE = 0x2007
    SET_HOOD_LIGHT_AUTO_MODE = 0x2008
    SET_HOOD_FILTER_CHANGED = 0x2009


DEVICE_STATES = {
    0x00: "NONE",
    0x01: "START",
    0x02: "IDLE",
    0x03: "SELF_CHECK",
    0x05: "PAIRING_RCL2",
    0x06: "PAIRING_BLE",
    0x07: "POWEROFF_WARNING",
    0x08: "POWEROFF",
    0x09: "FIRE_WARNING",
    0x0A: "FIRE",
    0x0B: "LOCKED_WARNING",
    0x0C: "LOCKED_POWEROFF",
    0x0D: "LOCKOFF_POWER_CHECK",
    0x0E: "LOCKOFF_POWER_CHECK_WARN",
    0x0F: "CURRENT_CAL",
    0x10: "REMOTE_MAINTENANCE",
}

SENSOR_ERRORS = {
    0: "Temp Sensor",
    1: "TOF Sensor",
    2: "ADC Sensor",
    3: "Gas Sensor A",
    4: "Gas Sensor B",
    5: "Particle Sensor",
    6: "Orientation Sensor",
    7: "Humidity Sensor",
    8: "Orientation",
    9: "Battery Low",
    10: "Paired PCU missing",
    11: "Processor Error",
    12: "Sensor Lens Dirty",
    13: "Battery Critically Low",
    14: "External Memory",
    15: "IO Expander",
}

PCU_ERRORS = {
    0: "Volt Meas",
    1: "Cur Meas",
    2: "Water Meas",
    3: "Processor",
    4: "Temp Sensor",
    5: "Power Supply",
    6: "Relay",
    7: "Overheat",
    10: "Overcurrent",
}


class SaferaProtocolError(ValueError):
    """Raised when a Safera BLE report is incomplete or malformed."""


def _decode_bitmap(value: int, mapping: dict[int, str]) -> list[str]:
    """Decode a bit field to its known labels."""
    return [name for bit, name in mapping.items() if value & (1 << bit)]


def build_device_command(command: SaferaCommand, parameter: int = 0) -> bytes:
    """Build the 8-byte little-endian command record."""
    return struct.pack("<II", command, parameter)


def light_color_temperature_from_raw(raw: int) -> int:
    """Convert the hood's 0-255 color value to Kelvin."""
    raw = min(max(raw, 0), 255)
    return round(
        LIGHT_COLOR_TEMP_MIN_KELVIN
        + raw * (LIGHT_COLOR_TEMP_MAX_KELVIN - LIGHT_COLOR_TEMP_MIN_KELVIN) / 255
    )


def light_color_temperature_to_raw(kelvin: int) -> int:
    """Convert Kelvin to the hood's 0-255 color value."""
    kelvin = min(
        max(kelvin, LIGHT_COLOR_TEMP_MIN_KELVIN),
        LIGHT_COLOR_TEMP_MAX_KELVIN,
    )
    return round(
        (kelvin - LIGHT_COLOR_TEMP_MIN_KELVIN)
        * 255
        / (LIGHT_COLOR_TEMP_MAX_KELVIN - LIGHT_COLOR_TEMP_MIN_KELVIN)
    )


def hood_motor_level_to_value(level: int) -> int:
    """Convert a discrete hood fan level to its observed device value."""
    return max(0, level) * HOOD_MOTOR_STEP_VALUE_PER_LEVEL


def hood_motor_value_to_level(value: int, level_count: int) -> int:
    """Convert the hood's reported motor value to a discrete fan level."""
    if value <= 0 or level_count <= 0:
        return 0
    return min(level_count, round(value / HOOD_MOTOR_STEP_VALUE_PER_LEVEL))


def parse_hood_settings(data: bytes) -> dict[str, int]:
    """Read the fan and light step counts from READ_SETTINGS."""
    required_length = max(
        HOOD_MOTOR_SPEED_COUNT_OFFSET, HOOD_LIGHT_STEP_COUNT_OFFSET
    ) + 1
    if len(data) < required_length:
        raise SaferaProtocolError(
            f"Settings report is {len(data)} bytes; expected at least {required_length}"
        )

    return {
        "motor_speed_count": data[HOOD_MOTOR_SPEED_COUNT_OFFSET],
        "light_step_count": data[HOOD_LIGHT_STEP_COUNT_OFFSET],
    }


def parse_sensor_report(data: bytes) -> dict[str, Any]:
    """Parse the base sensor report and an optional hood telemetry extension."""
    if len(data) < SENSOR_REPORT_LENGTH:
        raise SaferaProtocolError(
            f"Sensor report is {len(data)} bytes; expected at least {SENSOR_REPORT_LENGTH}"
        )

    unpacked = SENSOR_REPORT_FORMAT.unpack_from(data)
    report: dict[str, Any] = {
        "ambient_temperature": (unpacked[0] * 0.01) - 50,
        "surface_temperature": (unpacked[1] * 0.01) - 50,
        "humidity": unpacked[2] / 100.0,
        "ambient_light": unpacked[3] / 32.0,
        "mounting_height": unpacked[4],
        "emf": unpacked[5],
        "air_quality_index": unpacked[6],
        "particle_index": unpacked[7] / 5.0,
        "voc_uba": unpacked[8] / 20.0,
        "co2_ppm": unpacked[9],
        "tvoc_ppb": unpacked[10],
        "heat_index": unpacked[13] * 2,
        "connected_accessories": unpacked[14],
        "battery_level": unpacked[15],
        "seconds_since_ok_press": unpacked[16],
        "alarm_status": unpacked[17],
        "device_state": DEVICE_STATES.get(
            unpacked[20], f"UNKNOWN_0x{unpacked[20]:02x}"
        ),
        "sensor_errors": _decode_bitmap(unpacked[21], SENSOR_ERRORS),
        "pcu_errors": _decode_bitmap(unpacked[23], PCU_ERRORS),
        "activity_type": unpacked[25],
        "alarm_level": unpacked[26],
        "activity_level": unpacked[27],
        "power_consumption": unpacked[28],
        "pcu_lqi": unpacked[31],
        "pcu_ed": unpacked[32],
        "hood_data": len(data) >= HOOD_REPORT_LENGTH,
    }
    if len(data) >= HOOD_REPORT_LENGTH:
        hood_status = struct.unpack_from("<H", data, 60)[0]
        report.update(
            {
                "light_step": data[53],
                "light_brightness": data[54],
                "light_color": data[55],
                "motor_step": data[56],
                "motor1_speed": data[57],
                "motor2_speed": data[58],
                "filter_dirtiness": data[59],
                "hood_status": hood_status,
                "hood_errors": struct.unpack_from("<H", data, 62)[0],
                "motor_auto": bool(hood_status & 0x0001),
                "light_auto": bool(hood_status & 0x0002),
            }
        )
    return report


def parse_dcv_sensor_report(data: bytes) -> dict[str, Any]:
    """Parse the optional DCV report and its ventilation-node entries."""
    if len(data) < DCV_HEADER_LENGTH:
        raise SaferaProtocolError(
            f"DCV report is {len(data)} bytes; expected at least {DCV_HEADER_LENGTH}"
        )

    data_version = data[0]
    count = data[1]
    flags = struct.unpack_from("<H", data, 2)[0]
    expected_length = DCV_HEADER_LENGTH + count * DCV_ENTRY_LENGTH
    if len(data) < expected_length:
        raise SaferaProtocolError(
            f"DCV report is {len(data)} bytes; expected at least {expected_length}"
        )

    entries = []
    for index in range(count):
        values = DCV_ENTRY_FORMAT.unpack_from(
            data, DCV_HEADER_LENGTH + index * DCV_ENTRY_LENGTH
        )
        entries.append(
            {
                "index": index + 1,
                "hub_lqi": values[0],
                "hub_ed": values[1],
                "vent_final": values[2],
                "vent_auto": values[3],
                "motor1_speed": values[4],
                "stove_alarm": values[5],
                "aqi": values[6],
                "activity": values[7],
                "rht_comfort": values[8],
                "status_flags": values[9],
                "error_flags": values[10],
                "sensor_lqi": values[11],
                "sensor_ed": values[12],
            }
        )

    return {"data_version": data_version, "count": count, "flags": flags, "entries": entries}
