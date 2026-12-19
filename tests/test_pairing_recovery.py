"""Tests for connection recovery without a Home Assistant installation."""

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "safera_ble"


class FakeBleakError(Exception):
    pass


class FakeUpdateFailed(Exception):
    pass


class FakeCoordinator:
    def __class_getitem__(cls, item):
        return cls

    def __init__(self, hass, logger, name, update_interval):
        self.hass = hass
        self.data = None
        self.last_update_success = True
        self.shutdown_called = False

    async def async_shutdown(self):
        self.shutdown_called = True

    async def async_refresh(self):
        try:
            self.data = await self._async_update_data()
        except FakeUpdateFailed:
            self.last_update_success = False
        else:
            self.last_update_success = True

    def async_set_updated_data(self, data):
        self.data = data


class FakeRepairsFlow:
    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.calls = []

    def time(self):
        return self.now

    def call_later(self, delay, callback):
        handle = SimpleNamespace(when=self.now + delay, callback=callback, cancelled=False)
        handle.cancel = lambda: setattr(handle, "cancelled", True)
        self.calls.append(handle)
        return handle

    def advance(self, seconds):
        self.now += seconds
        for handle in self.calls:
            if not handle.cancelled and handle.when <= self.now:
                handle.cancelled = True
                handle.callback()


class PairingRecoveryTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        names = (
            "safera_test", "bleak", "bleak_retry_connector", "voluptuous",
            "homeassistant", "homeassistant.components",
            "homeassistant.components.bluetooth", "homeassistant.components.repairs",
            "homeassistant.config_entries", "homeassistant.core",
            "homeassistant.data_entry_flow", "homeassistant.exceptions",
            "homeassistant.helpers", "homeassistant.helpers.issue_registry",
            "homeassistant.helpers.update_coordinator",
        )
        cls.modules = {name: types.ModuleType(name) for name in names}
        cls.modules["safera_test"].__path__ = [str(ROOT)]
        cls.modules["bleak"].BleakError = FakeBleakError
        cls.modules["bleak_retry_connector"].BleakClientWithServiceCache = object
        cls.modules["bleak_retry_connector"].establish_connection = AsyncMock()
        cls.modules["voluptuous"].Schema = lambda value: value
        cls.modules["homeassistant.components"].bluetooth = cls.modules[
            "homeassistant.components.bluetooth"
        ]
        cls.modules["homeassistant.components.repairs"].RepairsFlow = FakeRepairsFlow
        cls.modules["homeassistant.config_entries"].ConfigEntryState = SimpleNamespace(
            LOADED="loaded", SETUP_RETRY="setup_retry"
        )
        cls.modules["homeassistant.data_entry_flow"].FlowResult = dict
        cls.modules["homeassistant.core"].HomeAssistant = object
        cls.modules["homeassistant.core"].callback = lambda function: function
        cls.modules["homeassistant.exceptions"].HomeAssistantError = FakeUpdateFailed
        cls.modules["homeassistant.helpers"].issue_registry = cls.modules[
            "homeassistant.helpers.issue_registry"
        ]
        cls.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = (
            FakeCoordinator
        )
        cls.modules["homeassistant.helpers.update_coordinator"].UpdateFailed = FakeUpdateFailed
        cls.modules["homeassistant.helpers.issue_registry"].IssueSeverity = SimpleNamespace(
            ERROR="error"
        )
        cls.module_patch = patch.dict(sys.modules, cls.modules)
        cls.module_patch.start()
        cls.loaded_modules = []
        for name in ("const", "protocol", "coordinator", "repairs"):
            qualified = f"safera_test.{name}"
            spec = importlib.util.spec_from_file_location(qualified, ROOT / f"{name}.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules[qualified] = module
            cls.loaded_modules.append(qualified)
            spec.loader.exec_module(module)
            setattr(cls, name, module)

    @classmethod
    def tearDownClass(cls):
        for name in cls.loaded_modules:
            sys.modules.pop(name, None)
        cls.module_patch.stop()

    def setUp(self):
        self.issues = {}
        registry = self.modules["homeassistant.helpers.issue_registry"]
        registry.async_get = lambda hass: SimpleNamespace(
            async_get_issue=lambda domain, issue_id: self.issues.get(issue_id)
        )
        registry.async_create_issue = self._create_issue
        registry.async_delete_issue = lambda hass, domain, issue_id: self.issues.pop(
            issue_id, None
        )
        self.bluetooth = self.modules["homeassistant.components.bluetooth"]
        self.bluetooth.async_ble_device_from_address = MagicMock(return_value=object())
        self.bluetooth.async_scanner_count = MagicMock(return_value=1)
        self.bluetooth.async_request_active_scan = AsyncMock()
        self.entry = SimpleNamespace(
            entry_id="entry",
            data={"address": "test", "device_name": "Hood"},
            options={"allow_pairing": True},
            state="loaded",
            disabled_by=None,
        )
        self.entries = SimpleNamespace(
            async_get_entry=lambda entry_id: self.entry,
            async_reload=AsyncMock(return_value=False),
        )
        self.clock = FakeClock()
        self.hass = SimpleNamespace(config_entries=self.entries, data={}, loop=self.clock)
        self.coordinator.establish_connection = AsyncMock()

    def _create_issue(self, hass, domain, issue_id, **kwargs):
        self.issues[issue_id] = SimpleNamespace(**kwargs)

    def _coordinator(self, allow_pairing=False):
        return self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", allow_pairing, "entry"
        )

    def _flow(self):
        flow = self.repairs.SaferaPairingRepairFlow("entry")
        flow.hass = self.hass
        flow.issue_id = "pairing_entry"
        return flow

    def test_outage_waits_one_hour_and_survives_coordinator_recreation(self):
        first = self._coordinator()
        first._async_record_connection_failure(FakeBleakError("first"))
        self.clock.advance(1800)
        second = self._coordinator()
        second._connection_stage = "reading"
        second._async_record_connection_failure(FakeBleakError("latest"))
        self.assertIs(first.health, second.health)
        self.clock.advance(1799)
        self.assertFalse(self.issues)
        self.clock.advance(1)
        self.assertEqual(self.issues["pairing_entry"].data["error"], "latest")
        self.assertEqual(self.issues["pairing_entry"].data["stage"], "reading")

    def test_success_cancels_timer_and_starts_a_new_outage(self):
        coordinator = self._coordinator()
        coordinator._async_record_connection_failure(FakeBleakError("temporary"))
        self.clock.advance(3599)
        coordinator.health.clear()
        self.clock.advance(1)
        self.assertFalse(self.issues)
        coordinator._async_record_connection_failure(FakeBleakError("new"))
        self.clock.advance(3599)
        self.assertFalse(self.issues)
        self.clock.advance(1)
        self.assertEqual(self.issues["pairing_entry"].data["error"], "new")

    def test_disabled_entry_does_not_create_issue(self):
        coordinator = self._coordinator()
        coordinator._async_record_connection_failure(FakeBleakError("failure"))
        self.entry.disabled_by = "user"
        self.clock.advance(3600)
        self.assertFalse(self.issues)
        self.entry.disabled_by = None
        coordinator._async_record_connection_failure(FakeBleakError("still failing"))
        self.assertIn("pairing_entry", self.issues)

    def test_existing_immediate_issue_is_removed_until_delay_expires(self):
        self._create_issue(self.hass, "safera_ble", "pairing_entry", data={})
        coordinator = self._coordinator()
        coordinator._async_record_connection_failure(FakeBleakError("not reachable"))
        self.assertFalse(self.issues)
        self.clock.advance(3600)
        self.assertIn("pairing_entry", self.issues)

    async def test_timeout_discards_connection_and_next_refresh_recovers(self):
        coordinator = self._coordinator()
        services = SimpleNamespace(get_characteristic=lambda uuid: None)
        old = SimpleNamespace(
            is_connected=True,
            read_gatt_char=AsyncMock(side_effect=asyncio.TimeoutError("read timed out")),
            stop_notify=AsyncMock(),
            disconnect=AsyncMock(),
        )
        coordinator._client = old
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        old.disconnect.assert_awaited_once()
        old.stop_notify.assert_not_awaited()
        self.clock.advance(3600)
        self.assertIn("pairing_entry", self.issues)

        coordinator._client = SimpleNamespace(
            is_connected=True, services=services, read_gatt_char=AsyncMock(return_value=bytes(53))
        )
        await coordinator._async_update_data()
        self.assertNotIn("pairing_entry", self.issues)
        self.assertIsNone(coordinator.health.failure)

    async def test_notification_clears_outage_after_successful_setup(self):
        coordinator = self._coordinator()
        coordinator._ready = True
        coordinator._client = SimpleNamespace(is_connected=True)
        coordinator._async_record_connection_failure(FakeBleakError("temporary"))
        coordinator._handle_sensor_notification(None, bytearray(53))
        self.clock.advance(3600)
        self.assertFalse(self.issues)

    async def test_settings_timeout_is_retried_and_not_reported_as_success(self):
        coordinator = self._coordinator()
        client = SimpleNamespace(
            is_connected=True,
            services=SimpleNamespace(get_characteristic=lambda uuid: object()),
            read_gatt_char=AsyncMock(
                side_effect=[bytes(53), asyncio.TimeoutError("settings timed out")]
            ),
            disconnect=AsyncMock(),
        )
        coordinator._client = client
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        client.disconnect.assert_awaited_once()
        self.assertFalse(coordinator._hood_settings_loaded)
        self.assertEqual(coordinator.health.failure["error"], "settings timed out")

    async def test_disconnect_failure_does_not_mask_read_error(self):
        coordinator = self._coordinator()
        coordinator._client = SimpleNamespace(
            is_connected=True,
            read_gatt_char=AsyncMock(side_effect=asyncio.TimeoutError("read timed out")),
            disconnect=AsyncMock(side_effect=OSError("proxy disconnected")),
        )
        with self.assertRaisesRegex(FakeUpdateFailed, "read timed out"):
            await coordinator._async_update_data()
        self.assertIsNone(coordinator._client)

    async def test_pairing_failure_creates_delayed_pairing_issue(self):
        coordinator = self._coordinator(allow_pairing=True)
        client = SimpleNamespace(
            is_connected=True,
            pair=AsyncMock(side_effect=FakeBleakError("pairing rejected")),
            disconnect=AsyncMock(),
        )
        self.coordinator.establish_connection = AsyncMock(return_value=client)
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        client.disconnect.assert_awaited_once()
        self.assertFalse(self.issues)
        self.clock.advance(3600)
        self.assertEqual(self.issues["pairing_entry"].data["stage"], "pairing")
        self.assertTrue(self.issues["pairing_entry"].data["pairing_required"])

    async def test_shutdown_stops_coordinator_and_connection(self):
        coordinator = self._coordinator()
        client = SimpleNamespace(is_connected=True, disconnect=AsyncMock())
        coordinator._client = client
        await coordinator.async_shutdown()
        self.assertTrue(coordinator.shutdown_called)
        client.disconnect.assert_awaited_once()

    async def test_retry_scans_and_attempts_connection_even_when_device_not_found(self):
        coordinator = self._coordinator()
        self.entry.runtime_data = coordinator
        self.bluetooth.async_ble_device_from_address.return_value = None
        coordinator._async_record_connection_failure(FakeBleakError("previous"))
        self.clock.advance(3600)
        flow = self._flow()
        result = await flow.async_step_not_found({})
        self.bluetooth.async_request_active_scan.assert_awaited_once_with(self.hass)
        self.assertEqual(result["step_id"], "not_found")
        self.assertEqual(result["description_placeholders"]["scanner"], "✓")
        self.assertEqual(result["description_placeholders"]["seen"], "✗")
        self.assertEqual(result["description_placeholders"]["connection"], "–")
        self.assertIn("not currently available", result["description_placeholders"]["error"])

    async def test_connected_device_is_refreshed_without_scan_or_reload(self):
        coordinator = self._coordinator()
        self.entry.runtime_data = coordinator
        coordinator._client = SimpleNamespace(
            is_connected=True,
            services=SimpleNamespace(get_characteristic=lambda uuid: None),
            read_gatt_char=AsyncMock(return_value=bytes(53)),
        )
        self.bluetooth.async_ble_device_from_address.return_value = None
        coordinator._async_record_connection_failure(FakeBleakError("old error"))
        self.clock.advance(3600)
        result = await self._flow().async_step_not_found({})
        self.assertEqual(result["type"], "create_entry")
        self.bluetooth.async_request_active_scan.assert_not_awaited()
        self.entries.async_reload.assert_not_awaited()
        self.assertFalse(self.issues)

    async def test_setup_retry_requests_scan_and_reloads(self):
        self.entry.state = "setup_retry"
        self.bluetooth.async_ble_device_from_address.return_value = None
        flow = self._flow()
        await flow.async_step_not_found({})
        self.bluetooth.async_request_active_scan.assert_awaited_once()
        self.entries.async_reload.assert_awaited_once_with("entry")

    async def test_scan_failure_is_visible_and_retry_still_runs(self):
        coordinator = self._coordinator()
        self.entry.runtime_data = coordinator
        self.bluetooth.async_request_active_scan.side_effect = OSError("scanner offline")
        self.bluetooth.async_ble_device_from_address.return_value = None
        result = await self._flow().async_step_not_found({})
        self.assertIn("scanner offline", result["description_placeholders"]["scan_error"])
        self.assertIn("not currently available", result["description_placeholders"]["error"])

    async def test_authorization_and_read_stage_are_displayed(self):
        coordinator = self._coordinator()
        self.entry.runtime_data = coordinator
        coordinator._connection_stage = "reading"
        coordinator._async_record_connection_failure(FakeBleakError("Insufficient authentication"))
        self.clock.advance(3600)
        self.entry.options["allow_pairing"] = False
        result = await self._flow().async_step_init()
        self.assertEqual(result["step_id"], "enable_pairing")
        self.assertEqual(result["description_placeholders"]["connection"], "✓")
        self.assertEqual(result["description_placeholders"]["setup"], "✗")
        self.assertTrue(self.issues["pairing_entry"].data["pairing_required"])

    async def test_diagnostics_distinguish_seen_and_connectable(self):
        coordinator = self._coordinator()
        self.entry.runtime_data = coordinator
        coordinator._connection_stage = "discovery"
        coordinator._async_record_connection_failure(FakeBleakError("not reachable"))
        self.bluetooth.async_ble_device_from_address.side_effect = (
            lambda hass, address, connectable: None if connectable else object()
        )
        result = await self._flow().async_step_init()
        self.assertEqual(result["description_placeholders"]["seen"], "✓")
        self.assertEqual(result["description_placeholders"]["connectable"], "✗")
        self.assertEqual(result["step_id"], "not_found")


if __name__ == "__main__":
    unittest.main()
