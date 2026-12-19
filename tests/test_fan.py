"""Tests for the hood fan entity."""

import importlib
import sys
import types
import unittest
from enum import IntFlag
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch


def load_fan():
    """Load the fan with minimal Home Assistant stand-ins."""
    package = types.ModuleType("safera_fan_test")
    package.__path__ = [
        str(Path(__file__).resolve().parents[1] / "custom_components" / "safera_ble")
    ]

    class FanEntity:
        pass

    class FanEntityDescription:
        def __init__(self, *, key, **_kwargs):
            self.key = key

    class FanEntityFeature(IntFlag):
        SET_SPEED = 1
        PRESET_MODE = 8
        TURN_OFF = 16
        TURN_ON = 32

    class CoordinatorEntity:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, coordinator):
            self.coordinator = coordinator

    modules = {
        "safera_fan_test": package,
        "safera_fan_test.coordinator": types.ModuleType("safera_fan_test.coordinator"),
        "homeassistant": types.ModuleType("homeassistant"),
        "homeassistant.components": types.ModuleType("homeassistant.components"),
        "homeassistant.components.fan": types.ModuleType("homeassistant.components.fan"),
        "homeassistant.config_entries": types.ModuleType("homeassistant.config_entries"),
        "homeassistant.core": types.ModuleType("homeassistant.core"),
        "homeassistant.helpers": types.ModuleType("homeassistant.helpers"),
        "homeassistant.helpers.device_registry": types.ModuleType(
            "homeassistant.helpers.device_registry"
        ),
        "homeassistant.helpers.entity_platform": types.ModuleType(
            "homeassistant.helpers.entity_platform"
        ),
        "homeassistant.helpers.update_coordinator": types.ModuleType(
            "homeassistant.helpers.update_coordinator"
        ),
    }
    modules["safera_fan_test.coordinator"].SaferaCoordinator = object
    modules["homeassistant.components.fan"].FanEntity = FanEntity
    modules["homeassistant.components.fan"].FanEntityDescription = FanEntityDescription
    modules["homeassistant.components.fan"].FanEntityFeature = FanEntityFeature
    modules["homeassistant.config_entries"].ConfigEntry = object
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.helpers.device_registry"].DeviceInfo = lambda **kwargs: kwargs
    modules["homeassistant.helpers.entity_platform"].AddEntitiesCallback = object
    modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = CoordinatorEntity
    with patch.dict(sys.modules, modules):
        return importlib.import_module("safera_fan_test.fan")


fan_module = load_fan()


class SaferaFanTests(unittest.IsolatedAsyncioTestCase):
    """Exercise discrete speed counts and fan commands."""

    def make_fan(self, steps):
        coordinator = MagicMock()
        coordinator.data = {
            "hood_settings": {"motor_speed_count": steps},
            "sensor_report": {"hood_data": True, "motor_step": 0},
        }
        coordinator.async_send_command = AsyncMock()
        entry = MagicMock(data={"address": "address"}, title="Hood")
        return fan_module.SaferaFan(coordinator, entry), coordinator

    async def test_reported_steps_and_button_commands(self):
        for steps in (2, 3, 4):
            fan, coordinator = self.make_fan(steps)
            self.assertEqual(fan._attr_speed_count, steps)
            for step in range(steps + 1):
                with self.subTest(steps=steps, step=step):
                    # The native fan control sends each step rounded down.
                    percentage = int(step * (100 / steps))
                    await fan.async_set_percentage(percentage)
                    coordinator.async_send_command.assert_awaited_with(
                        fan_module.SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP, step * 30
                    )
                    coordinator.data["sensor_report"]["motor_step"] = step * 30
                    self.assertEqual(fan.percentage, round(step * 100 / steps))
                    self.assertEqual(fan.is_on, step > 0)

    async def test_missing_or_single_step_remains_on_off_only(self):
        for steps in (0, 1):
            with self.subTest(steps=steps):
                fan, coordinator = self.make_fan(steps)
                self.assertEqual(fan._attr_speed_count, 1)
                self.assertFalse(
                    fan._attr_supported_features & fan_module.FanEntityFeature.SET_SPEED
                )
                await fan.async_turn_on()
                coordinator.async_send_command.assert_awaited_with(
                    fan_module.SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP, 30
                )
                await fan.async_turn_off()
                coordinator.async_send_command.assert_awaited_with(
                    fan_module.SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP, 0
                )
