"""Tests for pairing recovery without requiring a Home Assistant installation."""

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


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


class FakeRepairsFlow:
    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}

    def async_abort(self, **kwargs):
        return {"type": "abort", **kwargs}


class PairingRecoveryTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = {}
        for name in (
            "safera_test",
            "bleak",
            "bleak_retry_connector",
            "voluptuous",
            "homeassistant",
            "homeassistant.components",
            "homeassistant.components.bluetooth",
            "homeassistant.components.repairs",
            "homeassistant.core",
            "homeassistant.data_entry_flow",
            "homeassistant.exceptions",
            "homeassistant.helpers",
            "homeassistant.helpers.issue_registry",
            "homeassistant.helpers.update_coordinator",
        ):
            cls.modules[name] = types.ModuleType(name)
        cls.modules["safera_test"].__path__ = [str(ROOT)]
        cls.modules["bleak"].BleakError = FakeBleakError
        cls.modules["bleak_retry_connector"].BleakClientWithServiceCache = object
        cls.modules["bleak_retry_connector"].establish_connection = AsyncMock()
        cls.modules["voluptuous"].Schema = lambda value: value
        cls.modules["homeassistant.components"].bluetooth = cls.modules[
            "homeassistant.components.bluetooth"
        ]
        cls.modules["homeassistant.components.repairs"].RepairsFlow = FakeRepairsFlow
        cls.modules["homeassistant.data_entry_flow"].FlowResult = dict
        cls.modules["homeassistant.core"].HomeAssistant = object
        cls.modules["homeassistant.core"].callback = lambda function: function
        cls.modules["homeassistant.exceptions"].HomeAssistantError = Exception
        cls.modules["homeassistant.helpers"].issue_registry = cls.modules[
            "homeassistant.helpers.issue_registry"
        ]
        cls.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = (
            FakeCoordinator
        )
        cls.modules["homeassistant.helpers.update_coordinator"].UpdateFailed = (
            FakeUpdateFailed
        )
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
        self.bluetooth.async_ble_device_from_address = lambda *args, **kwargs: object()
        self.entry = SimpleNamespace(
            entry_id="entry",
            data={"address": "test", "device_name": "Hood"},
            options={"allow_pairing": True},
        )
        self.entries = SimpleNamespace(
            async_get_entry=lambda entry_id: self.entry,
            async_reload=AsyncMock(return_value=False),
        )
        self.hass = SimpleNamespace(config_entries=self.entries)

    def _create_issue(self, hass, domain, issue_id, **kwargs):
        self.issues[issue_id] = SimpleNamespace(**kwargs)

    def _flow(self):
        flow = self.repairs.SaferaPairingRepairFlow("entry")
        flow.hass = self.hass
        flow.issue_id = "pairing_entry"
        return flow

    async def test_authorization_failure_creates_issue_and_success_clears_it(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
        client = SimpleNamespace(
            is_connected=True,
            services=SimpleNamespace(get_characteristic=lambda uuid: None),
            read_gatt_char=AsyncMock(
                side_effect=FakeBleakError("Insufficient authorization (8)")
            ),
            disconnect=AsyncMock(),
        )
        coordinator._client = client
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        self.assertEqual(self.issues["pairing_entry"].data["stage"], "reading")
        self.assertTrue(self.issues["pairing_entry"].data["pairing_required"])
        client.disconnect.assert_awaited_once()

        client.read_gatt_char = AsyncMock(return_value=bytes(53))
        coordinator._client = client
        await coordinator._async_update_data()
        self.assertNotIn("pairing_entry", self.issues)

    async def test_connection_failure_creates_issue_without_requiring_pairing(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
        self.bluetooth.async_ble_device_from_address = lambda *args, **kwargs: None
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        issue = self.issues["pairing_entry"]
        self.assertEqual(issue.data["stage"], "connection")
        self.assertFalse(issue.data["pairing_required"])
        self.assertEqual((await self._flow().async_step_init())["step_id"], "not_found")

    async def test_timed_out_read_disconnects_and_next_refresh_reconnects(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
        services = SimpleNamespace(
            get_characteristic=lambda uuid: (
                object() if uuid == self.coordinator.SENSOR_REPORT_UUID else None
            )
        )
        old_client = SimpleNamespace(
            is_connected=True,
            services=services,
            read_gatt_char=AsyncMock(side_effect=asyncio.TimeoutError("read timed out")),
            stop_notify=AsyncMock(),
            disconnect=AsyncMock(),
        )
        coordinator._client = old_client
        coordinator._notify_uuids = [self.coordinator.SENSOR_REPORT_UUID]
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        old_client.disconnect.assert_awaited_once()
        old_client.stop_notify.assert_not_awaited()
        self.assertIsNone(coordinator._client)
        self.assertFalse(self.issues["pairing_entry"].data["pairing_required"])

        new_client = SimpleNamespace(
            is_connected=True,
            services=services,
            start_notify=AsyncMock(),
            read_gatt_char=AsyncMock(return_value=bytes(53)),
        )
        self.coordinator.establish_connection = AsyncMock(return_value=new_client)
        await coordinator._async_update_data()
        self.assertIs(coordinator._client, new_client)
        self.assertNotIn("pairing_entry", self.issues)

    async def test_generic_failure_retry_does_not_require_pairing(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
        coordinator._async_record_connection_failure(FakeBleakError("connection reset"))
        self.entry.options["allow_pairing"] = False
        flow = self._flow()
        self.assertEqual((await flow.async_step_init())["step_id"], "connection")
        await flow.async_step_connection({})
        self.entries.async_reload.assert_awaited_once_with("entry")

    async def test_settings_timeout_is_retried_on_next_connection(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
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
        self.assertIn("pairing_entry", self.issues)

    async def test_failed_disconnect_preserves_original_read_error(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", False, "entry"
        )
        client = SimpleNamespace(
            is_connected=True,
            read_gatt_char=AsyncMock(side_effect=asyncio.TimeoutError("read timed out")),
            disconnect=AsyncMock(side_effect=OSError("proxy disconnected")),
        )
        coordinator._client = client
        with self.assertRaisesRegex(FakeUpdateFailed, "read timed out"):
            await coordinator._async_update_data()
        self.assertIsNone(coordinator._client)
        self.assertEqual(self.issues["pairing_entry"].data["error"], "read timed out")

    async def test_pairing_failure_creates_issue(self):
        coordinator = self.coordinator.SaferaCoordinator(
            self.hass, "test", "Hood", True, "entry"
        )
        client = SimpleNamespace(
            is_connected=True,
            pair=AsyncMock(side_effect=FakeBleakError("pairing rejected")),
            disconnect=AsyncMock(),
        )
        self.coordinator.establish_connection = AsyncMock(return_value=client)
        with self.assertRaises(FakeUpdateFailed):
            await coordinator._async_update_data()
        client.disconnect.assert_awaited_once()
        self.assertEqual(self.issues["pairing_entry"].data["stage"], "pairing")

    async def test_flow_reports_missing_device_and_disabled_pairing(self):
        self._create_issue(
            self.hass, "safera_ble", "pairing_entry",
            data={"stage": "reading", "pairing_required": True},
        )
        flow = self._flow()
        self.entry.options["allow_pairing"] = False
        self.assertEqual((await flow.async_step_init())["step_id"], "enable_pairing")
        self.entry.options["allow_pairing"] = True
        self.bluetooth.async_ble_device_from_address = lambda *args, **kwargs: None
        self.assertEqual((await flow.async_step_enable_pairing({}))["step_id"], "not_found")
        self.entries.async_reload.assert_not_awaited()

    async def test_retry_reports_failure_and_only_completes_after_success(self):
        self._create_issue(
            self.hass, "safera_ble", "pairing_entry",
            data={"stage": "pairing", "error": "rejected"},
        )
        flow = self._flow()
        result = await flow.async_step_init()
        self.assertEqual(result["step_id"], "pairing")
        self.assertEqual(result["description_placeholders"]["error"], "rejected")

        async def failed_reload(entry_id):
            self.issues["pairing_entry"].data = {
                "stage": "reading",
                "error": "authorization denied",
            }
            return False

        self.entries.async_reload.side_effect = failed_reload
        result = await flow.async_step_pairing({})
        self.assertEqual(result["step_id"], "reading")
        self.assertEqual(result["description_placeholders"]["error"], "authorization denied")

        self.entries.async_reload.side_effect = None
        self.entries.async_reload.return_value = True
        self.assertEqual((await flow.async_step_reading({}))["step_id"], "reading")

        async def successful_reload(entry_id):
            self.issues.pop("pairing_entry")
            return True

        self.entries.async_reload.side_effect = successful_reload
        self.assertEqual((await flow.async_step_reading({}))["type"], "create_entry")


if __name__ == "__main__":
    unittest.main()
