"""Config flow for Safera BLE."""

from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback

from .const import CONF_ALLOW_PAIRING, CONF_DEVICE_NAME, DOMAIN, SERVICE_UUID


class SaferaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a Safera BLE config flow."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Create the options flow."""
        return SaferaOptionsFlow()

    def __init__(self) -> None:
        """Initialize the flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle Bluetooth discovery."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        if SERVICE_UUID not in {
            service_uuid.lower() for service_uuid in discovery_info.service_uuids
        }:
            return self.async_abort(reason="not_supported")

        self._discovery_info = discovery_info
        name = discovery_info.name or f"Safera {discovery_info.address}"
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm a discovered device."""
        if self._discovery_info is None:
            return self.async_abort(reason="not_supported")

        name = self._discovery_info.name or f"Safera {self._discovery_info.address}"
        if user_input is not None:
            return self.async_create_entry(
                title=name,
                data={
                    CONF_ADDRESS: self._discovery_info.address,
                    CONF_DEVICE_NAME: name,
                },
            )

        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={"name": name},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose from discovered Safera devices."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            name = self._discovered_devices[address]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=name,
                data={CONF_ADDRESS: address, CONF_DEVICE_NAME: name},
            )

        await bluetooth.async_request_active_scan(self.hass)
        configured_addresses = self._async_current_ids(include_ignore=False)
        for discovery_info in bluetooth.async_discovered_service_info(self.hass, True):
            address = discovery_info.address
            if address in configured_addresses or address in self._discovered_devices:
                continue
            if SERVICE_UUID not in {
                service_uuid.lower() for service_uuid in discovery_info.service_uuids
            }:
                continue
            self._discovered_devices[address] = (
                discovery_info.name or f"Safera {address}"
            )

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        self._discovered_devices
                    )
                }
            ),
        )


class SaferaOptionsFlow(OptionsFlowWithReload):
    """Configure optional Safera BLE pairing."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up optional BLE pairing."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_ALLOW_PAIRING,
                        default=self.config_entry.options.get(
                            CONF_ALLOW_PAIRING, False
                        ),
                    ): bool
                }
            ),
        )
