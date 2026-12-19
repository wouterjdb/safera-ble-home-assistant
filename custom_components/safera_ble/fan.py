"""Fan control for the Safera cooker hood."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.fan import (
    FanEntity,
    FanEntityDescription,
    FanEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SaferaCoordinator
from .entity import SaferaHoodEntity
from .protocol import (
    SaferaCommand,
    hood_motor_level_to_value,
    hood_motor_value_to_level,
)

PARALLEL_UPDATES = 1

PRESET_AUTO = "auto"

FAN_DESCRIPTION = FanEntityDescription(
    key="hood_fan",
    name="Hood fan",
    translation_key="hood_fan",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the hood fan."""
    coordinator: SaferaCoordinator = entry.runtime_data
    if coordinator.hood_controls_supported:
        async_add_entities([SaferaFan(coordinator, entry)])


class SaferaFan(SaferaHoodEntity, FanEntity):
    """Manual multi-step hood fan control."""

    entity_description = FAN_DESCRIPTION

    def __init__(self, coordinator: SaferaCoordinator, entry: ConfigEntry) -> None:
        """Initialize the fan entity."""
        super().__init__(coordinator, entry, FAN_DESCRIPTION.key)
        self._steps = coordinator.data["hood_settings"]["motor_speed_count"]
        self._attr_speed_count = max(1, self._steps)
        self._attr_preset_modes = [PRESET_AUTO]
        features = (
            FanEntityFeature.TURN_ON
            | FanEntityFeature.TURN_OFF
            | FanEntityFeature.PRESET_MODE
        )
        if self._steps > 1:
            features |= FanEntityFeature.SET_SPEED
        self._attr_supported_features = features

    @property
    def is_on(self) -> bool | None:
        """Return whether the hood fan is running."""
        report = self.hood_report
        if report is None:
            return None
        return report["motor_step"] > 0

    @property
    def percentage(self) -> int | None:
        """Map the current fan step to Home Assistant's percentage scale."""
        report = self.hood_report
        if report is None:
            return None
        raw_step = report["motor_step"]
        if raw_step <= 0:
            return 0
        if self._steps <= 1:
            return 100
        step = hood_motor_value_to_level(raw_step, self._steps)
        return round(min(step, self._steps) * 100 / self._steps)

    @property
    def preset_mode(self) -> str | None:
        """Return auto when the hood's own sensor control is enabled."""
        report = self.hood_report
        if report is None:
            return None
        return PRESET_AUTO if report["motor_auto"] else None

    @property
    def extra_state_attributes(self) -> dict[str, int | bool] | None:
        """Expose reported motor values to help diagnose fan control."""
        report = self.hood_report
        if report is None:
            return None
        raw_step = report["motor_step"]
        step = (
            hood_motor_value_to_level(raw_step, self._steps)
            if self._steps > 1
            else int(raw_step > 0)
        )
        return {
            "step": step,
            "step_count": self._steps,
            "raw_step": raw_step,
            "motor1_speed": report["motor1_speed"],
            "motor2_speed": report["motor2_speed"],
            "automatic": report["motor_auto"],
        }

    async def async_set_percentage(self, percentage: int) -> None:
        """Set a manual fan step; zero stops the fan."""
        if percentage <= 0:
            await self.send_command(SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP, 0)
            return

        steps = max(1, self._steps)
        step = math.ceil(min(percentage, 100) * steps / 100)
        await self.send_command(
            SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP,
            hood_motor_level_to_value(max(1, min(step, steps))),
        )

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Start the fan manually or enable its automatic mode."""
        if preset_mode == PRESET_AUTO:
            await self.async_set_preset_mode(preset_mode)
            return

        if percentage is not None:
            await self.async_set_percentage(percentage)
        else:
            await self.send_command(
                SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP,
                hood_motor_level_to_value(1),
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Enable the hood's automatic fan control."""
        await self.send_command(SaferaCommand.SET_HOOD_MOTOR_AUTO_MODE, 1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the fan."""
        await self.send_command(SaferaCommand.SET_HOOD_MOTOR_SPEED_STEP, 0)
