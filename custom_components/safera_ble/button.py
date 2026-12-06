"""Hood maintenance buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import SaferaCoordinator
from .entity import SaferaHoodEntity
from .protocol import SaferaCommand

PARALLEL_UPDATES = 1

FILTER_CHANGED_DESCRIPTION = ButtonEntityDescription(
    key="filter_changed",
    name="Mark filter as changed",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up hood maintenance buttons."""
    coordinator: SaferaCoordinator = entry.runtime_data
    if coordinator.hood_controls_supported:
        async_add_entities([SaferaFilterChangedButton(coordinator, entry)])


class SaferaFilterChangedButton(SaferaHoodEntity, ButtonEntity):
    """Reset the hood's filter-change indicator after maintenance."""

    entity_description = FILTER_CHANGED_DESCRIPTION

    def __init__(self, coordinator: SaferaCoordinator, entry: ConfigEntry) -> None:
        """Initialize the filter maintenance button."""
        super().__init__(coordinator, entry, FILTER_CHANGED_DESCRIPTION.key)

    async def async_press(self) -> None:
        """Tell the hood that its filter has been changed."""
        await self.send_command(SaferaCommand.SET_HOOD_FILTER_CHANGED, 0)
