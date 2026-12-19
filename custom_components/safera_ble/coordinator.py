"""BLE connection and report updates for Safera devices."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any

from bleak import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DCV_SENSOR_REPORT_UUID, DOMAIN, SENSOR_REPORT_UUID
from .protocol import (
    DEVICE_COMMAND_UUID,
    READ_SETTINGS_UUID,
    SaferaCommand,
    SaferaProtocolError,
    build_device_command,
    parse_dcv_sensor_report,
    parse_hood_settings,
    parse_sensor_report,
)

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(seconds=30)
DISCONNECT_TIMEOUT = 10
REPAIR_DELAY = 60 * 60
HEALTH_DATA = "connection_health"


class ConnectionHealth:
    """Track a continuous outage across entry setup attempts and reloads."""

    def __init__(self, hass: HomeAssistant, entry_id: str, name: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.name = name
        self.issue_id = f"pairing_{entry_id}"
        self.failure: dict[str, str | int | float | None] | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._outage_started: float | None = None

    @callback
    def record_failure(self, stage: str, error: str, pairing_required: bool) -> None:
        """Remember the latest failure and schedule a delayed repair."""
        self.failure = {
            "entry_id": self.entry_id,
            "stage": stage,
            "error": error,
            "pairing_required": pairing_required,
        }
        now = self.hass.loop.time()
        if self._outage_started is None:
            self._outage_started = now
            # Remove an immediate issue left by an older integration version.
            ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
            self._timer = self.hass.loop.call_later(REPAIR_DELAY, self._create_issue)
        elif now - self._outage_started >= REPAIR_DELAY:
            if self._timer is not None:
                self._timer.cancel()
            self._create_issue()

    @callback
    def _create_issue(self) -> None:
        self._timer = None
        entry = self.hass.config_entries.async_get_entry(self.entry_id)
        if self.failure is None or entry is None or entry.disabled_by is not None:
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self.issue_id,
            is_fixable=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key="pairing",
            translation_placeholders={"name": self.name},
            data=self.failure,
        )

    @callback
    def clear(self) -> None:
        """Reset the outage only after a successful report or entry removal."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._outage_started = None
        self.failure = None
        ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)


class SaferaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Manage a Safera BLE connection and its report notifications."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        name: str,
        allow_pairing: bool,
        entry_id: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"Safera {name}",
            update_interval=UPDATE_INTERVAL,
        )
        self.address = address
        self.device_name = name
        self._allow_pairing = allow_pairing
        health_data = hass.data.setdefault(DOMAIN, {}).setdefault(HEALTH_DATA, {})
        if entry_id not in health_data:
            health_data[entry_id] = ConnectionHealth(hass, entry_id, name)
        self.health: ConnectionHealth = health_data[entry_id]
        self._connection_stage = "connection"
        self._pair_attempted = False
        self._ready = False
        self._operation_lock = asyncio.Lock()
        self._client: BleakClientWithServiceCache | None = None
        self._dcv_supported = False
        self._hood_settings_loaded = False
        self._hood_settings = {"motor_speed_count": 0, "light_step_count": 0}
        self._last_logged_motor_state: tuple[Any, ...] | None = None

    @property
    def hood_controls_supported(self) -> bool:
        """Return whether reports/configuration identify this as a hood device."""
        data = self.data or {}
        report = data.get("sensor_report", {})
        settings = data.get("hood_settings", {})
        return bool(
            report.get("hood_data")
            or settings.get("motor_speed_count")
            or settings.get("light_step_count")
        )

    @property
    def connected(self) -> bool:
        """Return whether the current BLE client is connected."""
        return self._client is not None and self._client.is_connected

    async def _async_update_data(self) -> dict[str, Any]:
        """Read current reports and establish notifications if needed."""
        async with self._operation_lock:
            try:
                if self._client is None or not self._client.is_connected:
                    await self._async_connect()

                client = self._client
                if client is None:
                    raise UpdateFailed("Safera BLE connection was not established")

                self._connection_stage = "reading"
                sensor_data = await client.read_gatt_char(SENSOR_REPORT_UUID)
                result: dict[str, Any] = {
                    "sensor_report": parse_sensor_report(bytes(sensor_data)),
                    "dcv_report": None,
                }
                self._log_motor_telemetry(result["sensor_report"])
                if not self._hood_settings_loaded:
                    await self._async_read_hood_settings(client)
                    _LOGGER.debug(
                        "%s report length=%d; hood telemetry=%s; motor steps=%d; "
                        "light steps=%d",
                        self.device_name,
                        len(sensor_data),
                        result["sensor_report"]["hood_data"],
                        self._hood_settings["motor_speed_count"],
                        self._hood_settings["light_step_count"],
                    )
                result["hood_settings"] = dict(self._hood_settings)
                if self._dcv_supported:
                    dcv_data = await client.read_gatt_char(DCV_SENSOR_REPORT_UUID)
                    result["dcv_report"] = parse_dcv_sensor_report(bytes(dcv_data))
                self._ready = True
                self.health.clear()
                return result
            except (BleakError, SaferaProtocolError, asyncio.TimeoutError, OSError) as err:
                self._async_record_connection_failure(err)
                await self._async_disconnect()
                raise UpdateFailed(
                    f"Unable to communicate with Safera device {self.address}: {err}"
                ) from err
            except UpdateFailed as err:
                self._async_record_connection_failure(err)
                raise

    @callback
    def _async_record_connection_failure(self, err: Exception) -> None:
        """Create or update a recovery issue for a failed connection or read."""
        message = str(err)
        authorization_error = any(
            text in message.lower()
            for text in ("insufficient authorization", "insufficient authentication")
        )
        pairing_required = self._connection_stage == "pairing" or authorization_error
        if authorization_error:
            self._pair_attempted = False
        self.health.record_failure(self._connection_stage, message, pairing_required)

    async def async_send_command(
        self, command: SaferaCommand, parameter: int = 0
    ) -> None:
        """Write one supported hood command and refresh the reported state."""
        async with self._operation_lock:
            try:
                if self._client is None or not self._client.is_connected:
                    await self._async_connect()

                client = self._client
                if client is None:
                    raise SaferaProtocolError("Safera BLE connection was not established")
                if client.services.get_characteristic(DEVICE_COMMAND_UUID) is None:
                    raise SaferaProtocolError("The device command characteristic is missing")

                _LOGGER.debug(
                    "Writing hood command %s (0x%04x, parameter=%d) to %s",
                    command.name,
                    command.value,
                    parameter,
                    self.device_name,
                )
                await client.write_gatt_char(
                    DEVICE_COMMAND_UUID,
                    build_device_command(command, parameter),
                    response=True,
                )
                _LOGGER.debug(
                    "Hood command %s write completed for %s",
                    command.name,
                    self.device_name,
                )
            except (
                BleakError,
                SaferaProtocolError,
                asyncio.TimeoutError,
                OSError,
                UpdateFailed,
            ) as err:
                self._async_record_connection_failure(err)
                await self._async_disconnect()
                raise HomeAssistantError(
                    f"Unable to send {command.name} to {self.device_name}: {err}"
                ) from err

        await self.async_request_refresh()

    async def _async_read_hood_settings(
        self, client: BleakClientWithServiceCache
    ) -> None:
        """Read optional fan and light step counts."""
        self._hood_settings_loaded = True
        if client.services.get_characteristic(READ_SETTINGS_UUID) is None:
            _LOGGER.warning(
                "Hood settings are unavailable for %s; speed and brightness "
                "adjustments will be limited",
                self.device_name,
            )
            return

        try:
            settings_data = await client.read_gatt_char(READ_SETTINGS_UUID)
            self._hood_settings = parse_hood_settings(bytes(settings_data))
        except (BleakError, SaferaProtocolError) as err:
            if not client.is_connected or "timeout" in str(err).lower():
                self._hood_settings_loaded = False
                raise
            _LOGGER.warning(
                "Could not read hood step counts for %s; speed and brightness "
                "adjustments will be limited: %s",
                self.device_name,
                err,
            )
        except (asyncio.TimeoutError, OSError):
            self._hood_settings_loaded = False
            raise

    async def _async_connect(self) -> None:
        """Connect through Home Assistant's Bluetooth manager."""
        self._connection_stage = "discovery"
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, self.address, connectable=True
        )
        if ble_device is None:
            raise UpdateFailed(
                f"Safera device {self.address} is not currently available via Bluetooth"
            )

        self._connection_stage = "connection"
        _LOGGER.debug("Connecting to Safera device %s", self.device_name)
        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            f"Safera {self.device_name}",
            self._handle_disconnect,
            ble_device_callback=lambda: bluetooth.async_ble_device_from_address(
                self.hass, self.address, connectable=True
            ),
        )
        self._client = client
        try:
            if self._allow_pairing and not self._pair_attempted:
                self._connection_stage = "pairing"
                try:
                    await client.pair()
                except NotImplementedError as err:
                    raise SaferaProtocolError(
                        "The ESPHome Bluetooth proxy firmware does not support pairing"
                    ) from err
                self._pair_attempted = True

            self._connection_stage = "reading"
            if client.services.get_characteristic(SENSOR_REPORT_UUID) is None:
                raise SaferaProtocolError("The sensor report characteristic is missing")

            _LOGGER.debug("Setting up sensor notifications for %s", self.device_name)
            try:
                await client.start_notify(
                    SENSOR_REPORT_UUID, self._handle_sensor_notification
                )
            except BleakError as err:
                if not client.is_connected or "timeout" in str(err).lower():
                    raise
                _LOGGER.warning(
                    "Sensor notifications are unavailable for %s; using periodic reads",
                    self.device_name,
                )
                _LOGGER.debug(
                    "Could not enable Safera sensor notifications",
                    exc_info=True,
                )
            if (
                client.services.get_characteristic(DCV_SENSOR_REPORT_UUID)
                is not None
            ):
                self._dcv_supported = True
                try:
                    await client.start_notify(
                        DCV_SENSOR_REPORT_UUID, self._handle_dcv_notification
                    )
                except BleakError as err:
                    if not client.is_connected or "timeout" in str(err).lower():
                        raise
                    _LOGGER.warning(
                        "DCV notifications are unavailable for %s; using periodic reads",
                        self.device_name,
                    )
                    _LOGGER.debug(
                        "Could not enable Safera DCV notifications",
                        exc_info=True,
                    )
            else:
                self._dcv_supported = False
            if not client.is_connected:
                raise BleakError("Disconnected during Safera BLE setup")
        except (
            BleakError,
            SaferaProtocolError,
            asyncio.TimeoutError,
            OSError,
            asyncio.CancelledError,
        ):
            await self._async_disconnect()
            raise

    @callback
    def _handle_disconnect(self, client: BleakClientWithServiceCache) -> None:
        """Forget a disconnected client so the next refresh reconnects."""
        if self._client is client:
            self._client = None
            self._ready = False
            self._dcv_supported = False
            _LOGGER.warning("BLE connection to %s was lost", self.device_name)

    @callback
    def _handle_sensor_notification(self, _sender: Any, data: bytearray) -> None:
        """Update coordinator data from a sensor report notification."""
        try:
            sensor_report = parse_sensor_report(bytes(data))
        except SaferaProtocolError:
            _LOGGER.warning("Received an invalid sensor report from %s", self.device_name)
            return

        self._log_motor_telemetry(sensor_report)
        if self._ready and self.connected:
            self.health.clear()
        self.async_set_updated_data(
            {
                **(self.data or {}),
                "sensor_report": sensor_report,
            }
        )

    def _log_motor_telemetry(self, sensor_report: dict[str, Any]) -> None:
        """Log motor telemetry only when the reported state changes."""
        if not sensor_report.get("hood_data"):
            return

        motor_state = tuple(
            sensor_report.get(key)
            for key in ("motor_step", "motor1_speed", "motor2_speed", "motor_auto")
        )
        if motor_state == self._last_logged_motor_state:
            return

        self._last_logged_motor_state = motor_state
        _LOGGER.debug(
            "%s motor telemetry changed: step=%s, motor1_speed=%s, "
            "motor2_speed=%s, automatic=%s",
            self.device_name,
            *motor_state,
        )

    @callback
    def _handle_dcv_notification(self, _sender: Any, data: bytearray) -> None:
        """Update coordinator data from an optional DCV report."""
        try:
            dcv_report = parse_dcv_sensor_report(bytes(data))
        except SaferaProtocolError:
            _LOGGER.warning("Received an invalid DCV report from %s", self.device_name)
            return

        self.async_set_updated_data(
            {
                **(self.data or {}),
                "dcv_report": dcv_report,
            }
        )

    async def async_shutdown(self) -> None:
        """Stop scheduled refreshes and close the connection."""
        await super().async_shutdown()
        async with self._operation_lock:
            await self._async_disconnect()

    async def _async_disconnect(self) -> None:
        """Close the connection without making additional GATT requests."""
        client = self._client
        self._client = None
        self._ready = False
        self._dcv_supported = False

        if client is None:
            return

        if client.is_connected:
            try:
                await asyncio.wait_for(client.disconnect(), DISCONNECT_TIMEOUT)
            except (BleakError, asyncio.TimeoutError, OSError) as err:
                _LOGGER.warning("Could not disconnect from %s: %s", self.device_name, err)
