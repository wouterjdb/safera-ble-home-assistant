"""Shared base for Safera hood control entities."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SaferaCoordinator
from .protocol import SaferaCommand


class SaferaHoodEntity(CoordinatorEntity[SaferaCoordinator]):
    """Entity backed by the hood telemetry extension."""

    def __init__(
        self, coordinator: SaferaCoordinator, entry: ConfigEntry, key: str
    ) -> None:
        """Initialize a hood entity."""
        super().__init__(coordinator)
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{entry.data['address']}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["address"])},
            name=entry.title,
            manufacturer="Safera",
            model="Stove Guard / Cooker Hood",
        )

    @property
    def hood_report(self) -> dict[str, Any] | None:
        """Return the hood extension when present in the latest report."""
        report = (self.coordinator.data or {}).get("sensor_report")
        if report is None or not report.get("hood_data"):
            return None
        return report

    @property
    def hood_settings(self) -> dict[str, int]:
        """Return configured fan and light step counts."""
        return (self.coordinator.data or {}).get(
            "hood_settings", {"motor_speed_count": 0, "light_step_count": 0}
        )

    @property
    def available(self) -> bool:
        """Only expose controls for a hood-capable device."""
        return super().available and self.coordinator.hood_controls_supported

    async def send_command(self, command: SaferaCommand, parameter: int = 0) -> None:
        """Send a supported command through the shared BLE coordinator."""
        await self.coordinator.async_send_command(command, parameter)
