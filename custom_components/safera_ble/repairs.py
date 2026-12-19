"""Guided recovery for Safera BLE connection errors."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from .const import CONF_ALLOW_PAIRING, CONF_DEVICE_NAME, DOMAIN


class SaferaPairingRepairFlow(RepairsFlow):
    """Guide the user through another connection attempt."""

    def __init__(self, entry_id: str) -> None:
        """Store the entry being repaired."""
        self._entry_id = entry_id

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Show the current connection status."""
        return await self._async_show_status()

    async def _async_show_status(self, fallback: str = "connection") -> FlowResult:
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_removed")

        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        stage = issue.data.get("stage", fallback) if issue and issue.data else fallback
        error = issue.data.get("error", "") if issue and issue.data else ""
        pairing_required = (
            issue.data.get("pairing_required", True) if issue and issue.data else False
        )
        if not isinstance(error, str):
            error = ""
        if bluetooth.async_ble_device_from_address(
            self.hass, entry.data["address"], connectable=True
        ) is None:
            stage = "not_found"
        elif pairing_required and not entry.options.get(CONF_ALLOW_PAIRING, False):
            stage = "enable_pairing"
        elif stage not in ("connection", "pairing", "reading"):
            stage = "connection"
        return self.async_show_form(
            step_id=stage,
            data_schema=vol.Schema({}),
            description_placeholders={
                "name": entry.data[CONF_DEVICE_NAME],
                "error": error,
            },
        )

    async def _async_retry(self, user_input: dict[str, Any] | None) -> FlowResult:
        if user_input is None:
            return await self._async_show_status()
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return self.async_abort(reason="entry_removed")
        if bluetooth.async_ble_device_from_address(
            self.hass, entry.data["address"], connectable=True
        ) is None:
            return await self._async_show_status()
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        if (
            issue
            and issue.data
            and issue.data.get("pairing_required", True)
            and not entry.options.get(CONF_ALLOW_PAIRING, False)
        ):
            return await self._async_show_status()
        if await self.hass.config_entries.async_reload(entry.entry_id):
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
    """Create the pairing recovery flow."""
    if data is None or not isinstance(data.get("entry_id"), str):
        raise HomeAssistantError("Pairing repair is missing its config entry ID")
    return SaferaPairingRepairFlow(data["entry_id"])
