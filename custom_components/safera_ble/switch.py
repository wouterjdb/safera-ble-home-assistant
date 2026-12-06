"""Automatic hood mode switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SaferaCoordinator
from .entity import SaferaHoodEntity
from .protocol import SaferaCommand

PARALLEL_UPDATES = 1

AUTO_MODES = (
    (
        SwitchEntityDescription(
            key="fan_auto",
            name="Fan auto control enabled",
        ),
        SaferaCommand.SET_HOOD_MOTOR_AUTO_MODE,
        "motor_auto",
    ),
    (
        SwitchEntityDescription(
            key="light_auto",
            name="Light auto control enabled",
        ),
        SaferaCommand.SET_HOOD_LIGHT_AUTO_MODE,
        "light_auto",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up automatic hood mode switches."""
    coordinator: SaferaCoordinator = entry.runtime_data
    if coordinator.hood_controls_supported:
        async_add_entities(
            [
                SaferaAutoSwitch(
                    coordinator,
                    entry,
                    description,
                    command,
                    state_key,
                )
                for description, command, state_key in AUTO_MODES
            ]
        )


class SaferaAutoSwitch(SaferaHoodEntity, SwitchEntity):
    """Enable or disable the hood's own automatic control."""

    entity_description: SwitchEntityDescription

    def __init__(
        self,
        coordinator: SaferaCoordinator,
        entry: ConfigEntry,
        description: SwitchEntityDescription,
        command: SaferaCommand,
        state_key: str,
    ) -> None:
        """Initialize an automatic mode switch."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description
        self._command = command
        self._state_key = state_key

    @property
    def is_on(self) -> bool | None:
        """Return the automatic mode from the latest hood report."""
        report = self.hood_report
        if report is None:
            return None
        return report[self._state_key]

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable automatic mode."""
        await self.send_command(self._command, 1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable automatic mode."""
        await self.send_command(self._command, 0)
