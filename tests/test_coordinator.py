"""Tests for the BLE connection setup lifecycle."""

import asyncio
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch


def load_coordinator():
    """Load the coordinator with minimal Home Assistant and BLE stand-ins."""
    package = types.ModuleType("safera_test")
    package.__path__ = [
        str(Path(__file__).resolve().parents[1] / "custom_components" / "safera_ble")
    ]

    class BleakError(Exception):
        pass

    class DataUpdateCoordinator:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, hass, *_args, **_kwargs):
            self.hass = hass
            self.data = None

    class UpdateFailed(Exception):
        pass

    modules = {
        "safera_test": package,
        "bleak": types.ModuleType("bleak"),
        "bleak_retry_connector": types.ModuleType("bleak_retry_connector"),
        "homeassistant": types.ModuleType("homeassistant"),
        "homeassistant.components": types.ModuleType("homeassistant.components"),
        "homeassistant.components.bluetooth": types.ModuleType(
            "homeassistant.components.bluetooth"
        ),
        "homeassistant.core": types.ModuleType("homeassistant.core"),
        "homeassistant.exceptions": types.ModuleType("homeassistant.exceptions"),
        "homeassistant.helpers": types.ModuleType("homeassistant.helpers"),
        "homeassistant.helpers.issue_registry": types.ModuleType(
            "homeassistant.helpers.issue_registry"
        ),
        "homeassistant.helpers.update_coordinator": types.ModuleType(
            "homeassistant.helpers.update_coordinator"
        ),
    }
    modules["bleak"].BleakError = BleakError
    modules["bleak_retry_connector"].BleakClientWithServiceCache = object
    modules["bleak_retry_connector"].establish_connection = AsyncMock()
    modules["homeassistant.components"].bluetooth = modules[
        "homeassistant.components.bluetooth"
    ]
    modules["homeassistant.components.bluetooth"].async_ble_device_from_address = (
        MagicMock(return_value=object())
    )
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.core"].callback = lambda function: function
    modules["homeassistant.exceptions"].HomeAssistantError = Exception
    modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = (
        DataUpdateCoordinator
    )
    modules["homeassistant.helpers.update_coordinator"].UpdateFailed = UpdateFailed
    with patch.dict(sys.modules, modules):
        return importlib.import_module("safera_test.coordinator")


coordinator_module = load_coordinator()


class SaferaConnectionTests(unittest.IsolatedAsyncioTestCase):
    """Exercise setup failures without a Bluetooth adapter."""

    def setUp(self):
        self.coordinator = coordinator_module.SaferaCoordinator(
            None, "address", "hood", True, "entry"
        )
        self.client = MagicMock()
        self.client.is_connected = True
        self.client.pair = AsyncMock()
        self.client.start_notify = AsyncMock()
        self.client.stop_notify = AsyncMock()
        self.client.disconnect = AsyncMock()
        self.client.services.get_characteristic.side_effect = (
            lambda uuid: object() if uuid == coordinator_module.SENSOR_REPORT_UUID else None
        )
        self.connection = patch.object(
            coordinator_module, "establish_connection", AsyncMock(return_value=self.client)
        )
        self.connection.start()
        self.addCleanup(self.connection.stop)

    async def test_disconnect_during_notification_setup_can_retry(self):
        async def disconnect_during_notify(*_args):
            self.client.is_connected = False
            self.coordinator._handle_disconnect(self.client)

        self.client.start_notify.side_effect = disconnect_during_notify
        with self.assertRaisesRegex(coordinator_module.BleakError, "Disconnected during"):
            await self.coordinator._async_connect()

        self.assertIsNone(self.coordinator._client)
        self.assertEqual(self.coordinator._notify_uuids, [])

        self.client.is_connected = True
        self.client.start_notify.side_effect = None
        await self.coordinator._async_connect()
        self.assertIs(self.coordinator._client, self.client)
        self.assertEqual(self.client.pair.await_count, 1)

    async def test_timeout_during_pairing_disconnects_and_can_retry(self):
        self.client.pair.side_effect = asyncio.TimeoutError
        with self.assertRaises(asyncio.TimeoutError):
            await self.coordinator._async_connect()

        self.client.disconnect.assert_awaited_once()
        self.assertIsNone(self.coordinator._client)
        self.assertFalse(self.coordinator._pair_attempted)

        self.client.pair.side_effect = None
        await self.coordinator._async_connect()
        self.assertEqual(self.client.pair.await_count, 2)

    async def test_cancelled_setup_disconnects(self):
        self.client.pair.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await self.coordinator._async_connect()

        self.client.disconnect.assert_awaited_once()
        self.assertIsNone(self.coordinator._client)

    async def test_notification_failure_falls_back_to_reads(self):
        self.client.start_notify.side_effect = coordinator_module.BleakError("unsupported")
        await self.coordinator._async_connect()
        self.assertIs(self.coordinator._client, self.client)
        self.assertEqual(self.coordinator._notify_uuids, [])

    async def test_notification_timeout_discards_connection(self):
        self.client.start_notify.side_effect = coordinator_module.BleakError(
            "Timeout waiting for BluetoothGATT response"
        )
        with self.assertRaisesRegex(coordinator_module.BleakError, "Timeout"):
            await self.coordinator._async_connect()
        self.client.disconnect.assert_awaited_once()
        self.assertIsNone(self.coordinator._client)


if __name__ == "__main__":
    unittest.main()
