"""Light control for the Safera cooker hood."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
    LightEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SaferaCoordinator
from .entity import SaferaHoodEntity
from .protocol import (
    LIGHT_COLOR_TEMP_MAX_KELVIN,
    LIGHT_COLOR_TEMP_MIN_KELVIN,
    SaferaCommand,
    light_color_temperature_from_raw,
    light_color_temperature_to_raw,
)

PARALLEL_UPDATES = 1

LIGHT_DESCRIPTION = LightEntityDescription(
    key="hood_light",
    name="Hood light",
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the hood light."""
    coordinator: SaferaCoordinator = entry.runtime_data
    if coordinator.hood_controls_supported:
        async_add_entities([SaferaLight(coordinator, entry)])


class SaferaLight(SaferaHoodEntity, LightEntity):
    """Hood light with brightness and color-temperature controls."""

    entity_description = LIGHT_DESCRIPTION

    def __init__(self, coordinator: SaferaCoordinator, entry: ConfigEntry) -> None:
        """Initialize the light entity."""
        super().__init__(coordinator, entry, LIGHT_DESCRIPTION.key)
        self._steps = coordinator.data["hood_settings"]["light_step_count"]
        self._last_step: int | None = None

    @property
    def color_mode(self) -> ColorMode:
        """Report the hood's brightness and color-temperature mode."""
        return ColorMode.COLOR_TEMP

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        """Expose the hood's adjustable color-temperature mode."""
        return {ColorMode.COLOR_TEMP}

    @property
    def is_on(self) -> bool | None:
        """Return whether the hood light is on."""
        report = self.hood_report
        if report is None:
            return None
        return report["light_step"] > 0

    @property
    def brightness(self) -> int | None:
        """Return the hood's current raw brightness value."""
        report = self.hood_report
        if report is None or report["light_step"] <= 0:
            return None
        return max(1, report["light_brightness"])

    @property
    def color_temp_kelvin(self) -> int | None:
        """Return the reported hood light color temperature."""
        report = self.hood_report
        if report is None:
            return None
        return light_color_temperature_from_raw(report["light_color"])

    @property
    def min_color_temp_kelvin(self) -> int:
        """Return the lowest color temperature supported by the hood."""
        return LIGHT_COLOR_TEMP_MIN_KELVIN

    @property
    def max_color_temp_kelvin(self) -> int:
        """Return the highest color temperature supported by the hood."""
        return LIGHT_COLOR_TEMP_MAX_KELVIN

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose hood-native step and brightness values for diagnostics."""
        report = self.hood_report
        if report is None:
            return None
        return {
            "step": report["light_step"],
            "step_count": self._steps,
            "hood_brightness": report["light_brightness"],
        }

    @callback
    def async_write_ha_state(self) -> None:
        """Remember the last nonzero step for a subsequent turn-on."""
        report = self.hood_report
        if report is not None and report["light_step"] > 0:
            self._last_step = report["light_step"]
        super().async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on and apply any requested brightness or color temperature."""
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        if brightness is not None and brightness <= 0:
            await self.async_turn_off()
            return

        color_temp_kelvin = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        if brightness is None and color_temp_kelvin is None:
            step = self._last_step or self._steps or 1
            if self._steps > 0:
                step = min(max(step, 1), self._steps)
            await self.send_command(SaferaCommand.SET_HOOD_LIGHT_PRESET, step)
            return

        if not self.is_on:
            step = self._last_step or self._steps or 1
            if self._steps > 0:
                step = min(max(step, 1), self._steps)
            await self.send_command(SaferaCommand.SET_HOOD_LIGHT_PRESET, step)

        if color_temp_kelvin is not None:
            await self.send_command(
                SaferaCommand.SET_HOOD_LIGHT_TEMPERATURE,
                light_color_temperature_to_raw(color_temp_kelvin),
            )
        if brightness is not None:
            await self.send_command(
                SaferaCommand.SET_HOOD_LIGHT_BRIGHTNESS,
                min(max(brightness, 1), 255),
            )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the hood light."""
        await self.send_command(SaferaCommand.SET_HOOD_LIGHT_PRESET, 0)
