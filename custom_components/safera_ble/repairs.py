"""Guided recovery for Safera BLE connection errors."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .const import CONF_ALLOW_PAIRING, CONF_DEVICE_NAME, DOMAIN
from .coordinator import HEALTH_DATA

_LOGGER = logging.getLogger(__name__)


class SaferaPairingRepairFlow(RepairsFlow):
    """Show diagnostics and retry the existing connection."""

    def __init__(self, entry_id: str) -> None:
        self._entry_id = entry_id
        self._scan_error = ""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_show_status()

    async def _async_show_status(self) -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_removed")

        coordinator = (
            getattr(entry, "runtime_data", None)
            if entry.state == ConfigEntryState.LOADED
            else None
        )
        connected = bool(coordinator and coordinator.connected)
        address = entry.data["address"]
        seen = connected or bluetooth.async_ble_device_from_address(
            self.hass, address, connectable=False
        ) is not None
        connectable = connected or bluetooth.async_ble_device_from_address(
            self.hass, address, connectable=True
        ) is not None
        scanners = bluetooth.async_scanner_count(self.hass, connectable=True)

        health = self.hass.data.get(DOMAIN, {}).get(HEALTH_DATA, {}).get(self._entry_id)
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        failure = health.failure if health and health.failure else (
            issue.data if issue and issue.data else {}
        )
        stage = failure.get("stage", "discovery")
        error = failure.get("error") or "-"
        pairing_required = failure.get("pairing_required", stage == "pairing")
        if pairing_required and not entry.options.get(CONF_ALLOW_PAIRING, False):
            step = "enable_pairing"
        elif not connectable:
            step = "not_found"
        elif stage in ("pairing", "reading"):
            step = stage
        else:
            step = "connection"

        connection_status = "✓" if stage in ("pairing", "reading") else (
            "✗" if stage == "connection" else "–"
        )
        setup_status = "✗" if stage in ("pairing", "reading") else "–"
        return self.async_show_form(
            step_id=step,
            data_schema=vol.Schema({}),
            description_placeholders={
                "name": entry.data[CONF_DEVICE_NAME],
                "scanner": "✓" if scanners else "✗",
                "seen": "✓" if seen else "✗",
                "connectable": "✓" if connectable else "✗",
                "connection": connection_status,
                "setup": setup_status,
                "error": str(error),
                "scan_error": self._scan_error,
            },
        )

    async def _async_retry(self, user_input: dict[str, Any] | None) -> FlowResult:
        if user_input is None:
            return await self._async_show_status()
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_removed")

        coordinator = (
            getattr(entry, "runtime_data", None)
            if entry.state == ConfigEntryState.LOADED
            else None
        )
        self._scan_error = ""
        if not coordinator or not coordinator.connected:
            try:
                await bluetooth.async_request_active_scan(self.hass)
            except (HomeAssistantError, OSError, asyncio.TimeoutError) as err:
                self._scan_error = f"Scan request failed: {err}"
                _LOGGER.warning("Could not request Bluetooth scan: %s", err)

        if coordinator is not None:
            await coordinator.async_refresh()
            if coordinator.last_update_success:
                return self.async_create_entry(data={})
        elif await self.hass.config_entries.async_reload(entry.entry_id):
            issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
            if issue is None:
                return self.async_create_entry(data={})
        return await self._async_show_status()

    async def async_step_enable_pairing(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_retry(user_input)

    async def async_step_not_found(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_retry(user_input)

    async def async_step_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_retry(user_input)

    async def async_step_pairing(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_retry(user_input)

    async def async_step_reading(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return await self._async_retry(user_input)


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the connection recovery flow."""
    entry_id = data.get("entry_id") if data else None
    if not isinstance(entry_id, str):
        raise HomeAssistantError("Connection repair is missing its config entry ID")
    return SaferaPairingRepairFlow(entry_id)
