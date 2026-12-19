"""Safera BLE integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir

from .coordinator import HEALTH_DATA, SaferaCoordinator
from .const import CONF_ALLOW_PAIRING, CONF_DEVICE_NAME, DOMAIN

PLATFORMS: tuple[Platform, ...] = (
    Platform.BUTTON,
    Platform.FAN,
    Platform.LIGHT,
    Platform.SENSOR,
    Platform.SWITCH,
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a Safera device from a config entry."""
    coordinator = SaferaCoordinator(
        hass,
        entry.data["address"],
        entry.data[CONF_DEVICE_NAME],
        entry.options.get(CONF_ALLOW_PAIRING, False),
        entry.entry_id,
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        await coordinator.async_shutdown()
        raise

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a Safera device."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False

    await entry.runtime_data.async_shutdown()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove any recovery issue when the integration is removed."""
    health = hass.data.get(DOMAIN, {}).get(HEALTH_DATA, {}).pop(entry.entry_id, None)
    if health is not None:
        health.clear()
    ir.async_delete_issue(hass, DOMAIN, f"pairing_{entry.entry_id}")
