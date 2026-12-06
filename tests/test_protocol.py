"""Tests for Safera BLE report parsing."""

import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "custom_components" / "safera_ble"),
)

from protocol import (
    SaferaCommand,
    SaferaProtocolError,
    build_device_command,
    hood_motor_level_to_value,
    hood_motor_value_to_level,
    light_color_temperature_from_raw,
    light_color_temperature_to_raw,
    parse_dcv_sensor_report,
    parse_hood_settings,
    parse_sensor_report,
)


class SaferaProtocolTests(unittest.TestCase):
    """Test the documented Safera report formats."""

    def test_sensor_report_scaling_and_status(self) -> None:
        """Decode scaled measurements and error bitmaps."""
        data = bytearray(53)
        struct.pack_into("<HHHH", data, 0, 7500, 12500, 5500, 3200)
        data[8] = 60
        data[9] = 1
        struct.pack_into("<HH", data, 10, 45, 80)
        data[14] = 20
        struct.pack_into("<HH", data, 15, 420, 65)
        data[24] = 30
        data[26] = 80
        data[28] = 1
        struct.pack_into("<H", data, 46, 734)
        data[51] = (-62) & 0xFF
        data[52] = 87
        data[33] = 2
        struct.pack_into("<H", data, 34, 1 << 10)
        struct.pack_into("<H", data, 40, 1 << 7)

        report = parse_sensor_report(bytes(data))

        self.assertEqual(report["ambient_temperature"], 25)
        self.assertEqual(report["surface_temperature"], 75)
        self.assertEqual(report["humidity"], 55)
        self.assertEqual(report["ambient_light"], 100)
        self.assertEqual(report["particle_index"], 16)
        self.assertEqual(report["co2_ppm"], 420)
        self.assertEqual(report["tvoc_ppb"], 65)
        self.assertEqual(report["heat_index"], 60)
        self.assertEqual(report["battery_level"], 80)
        self.assertEqual(report["power_consumption"], 734)
        self.assertEqual(report["pcu_lqi"], -62)
        self.assertEqual(report["pcu_ed"], 87)
        self.assertEqual(report["device_state"], "IDLE")
        self.assertEqual(report["sensor_errors"], ["Paired PCU missing"])
        self.assertEqual(report["pcu_errors"], ["Overheat"])

    def test_sensor_report_accepts_documented_extra_byte(self) -> None:
        """Ignore the extra byte mentioned by the protocol documentation."""
        report = parse_sensor_report(bytes(54))

        self.assertEqual(report["ambient_temperature"], -50)
        self.assertFalse(report["hood_data"])

    def test_sensor_report_decodes_hood_telemetry(self) -> None:
        """Decode the optional hood state appended to a sensor report."""
        data = bytearray(64)
        data[53:60] = bytes((2, 180, 3, 3, 40, 50, 25))
        struct.pack_into("<HH", data, 60, 3, 0x0201)

        report = parse_sensor_report(bytes(data))

        self.assertTrue(report["hood_data"])
        self.assertEqual(report["light_step"], 2)
        self.assertEqual(report["motor_step"], 3)
        self.assertEqual(report["filter_dirtiness"], 25)
        self.assertTrue(report["motor_auto"])
        self.assertTrue(report["light_auto"])
        self.assertEqual(report["hood_errors"], 0x0201)

    def test_sensor_report_rejects_truncated_payload(self) -> None:
        """Reject reports too short to contain the documented fields."""
        with self.assertRaises(SaferaProtocolError):
            parse_sensor_report(bytes(52))

    def test_dcv_report_decodes_ventilation_entry(self) -> None:
        """Decode a DCV entry for future fan-state support."""
        data = bytearray(19)
        data[0] = 1
        data[1] = 1
        struct.pack_into("<H", data, 2, 1)
        struct.pack_into(
            "<bBBBBBBBBHHbB",
            data,
            4,
            -40,
            30,
            1,
            2,
            60,
            0,
            50,
            3,
            4,
            0x1234,
            0x5678,
            -60,
            35,
        )

        report = parse_dcv_sensor_report(bytes(data))

        self.assertEqual(report["count"], 1)
        self.assertEqual(report["flags"], 1)
        self.assertEqual(report["entries"][0]["motor1_speed"], 60)
        self.assertEqual(report["entries"][0]["vent_final"], 1)

    def test_dcv_report_rejects_truncated_entry(self) -> None:
        """Reject a DCV report whose count exceeds its payload."""
        with self.assertRaises(SaferaProtocolError):
            parse_dcv_sensor_report(bytes((1, 1, 0, 0)))

    def test_parse_hood_settings(self) -> None:
        """Read supported fan and light steps from the settings array."""
        data = bytearray(201)
        data[0x55] = 4
        data[0x66] = 3

        self.assertEqual(
            parse_hood_settings(bytes(data)),
            {"motor_speed_count": 4, "light_step_count": 3},
        )

    def test_parse_hood_settings_rejects_truncated_payload(self) -> None:
        """Reject settings that do not include the light step count."""
        with self.assertRaises(SaferaProtocolError):
            parse_hood_settings(bytes(0x66))

    def test_build_device_command(self) -> None:
        """Encode hood commands as little-endian 32-bit values."""
        cases = (
            (
                SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP,
                3,
                bytes((0x01, 0x20, 0, 0, 3, 0, 0, 0)),
            ),
            (
                SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP,
                hood_motor_level_to_value(1),
                bytes((0x01, 0x20, 0, 0, 30, 0, 0, 0)),
            ),
            (
                SaferaCommand.SET_HOOD_LIGHT_PRESET,
                2,
                bytes((0x05, 0x20, 0, 0, 2, 0, 0, 0)),
            ),
            (
                SaferaCommand.SET_HOOD_LIGHT_BRIGHTNESS,
                255,
                bytes((0x06, 0x20, 0, 0, 255, 0, 0, 0)),
            ),
            (
                SaferaCommand.SET_HOOD_LIGHT_TEMPERATURE,
                128,
                bytes((0x07, 0x20, 0, 0, 128, 0, 0, 0)),
            ),
            (
                SaferaCommand.SET_HOOD_MOTOR_AUTO_MODE,
                1,
                bytes((0x04, 0x20, 0, 0, 1, 0, 0, 0)),
            ),
        )

        for command, parameter, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(build_device_command(command, parameter), expected)

    def test_hood_motor_level_value_mapping(self) -> None:
        """Map four observed motor values to discrete levels and back."""
        self.assertEqual(
            [hood_motor_level_to_value(level) for level in range(5)],
            [0, 30, 60, 90, 120],
        )
        self.assertEqual(
            [hood_motor_value_to_level(value, 4) for value in (0, 30, 60, 90, 120)],
            [0, 1, 2, 3, 4],
        )

    def test_light_color_temperature_conversion(self) -> None:
        """Map hood raw color values to and from the supported Kelvin range."""
        self.assertEqual(light_color_temperature_from_raw(0), 2700)
        self.assertEqual(light_color_temperature_from_raw(255), 5000)
        self.assertEqual(light_color_temperature_from_raw(128), 3855)
        self.assertEqual(light_color_temperature_to_raw(2700), 0)
        self.assertEqual(light_color_temperature_to_raw(5000), 255)
        self.assertEqual(light_color_temperature_to_raw(3850), 128)
        self.assertEqual(light_color_temperature_to_raw(2000), 0)
        self.assertEqual(light_color_temperature_to_raw(6000), 255)


if __name__ == "__main__":
    unittest.main()
