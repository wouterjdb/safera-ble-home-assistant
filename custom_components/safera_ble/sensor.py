"""Sensor entities for Safera BLE devices."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import LIGHT_LUX, PERCENTAGE, UnitOfPower, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SaferaCoordinator


@dataclass(frozen=True, kw_only=True)
class SaferaSensorDescription(SensorEntityDescription):
    """Describe a Safera sensor."""

    key: str


SENSOR_DESCRIPTIONS: tuple[SaferaSensorDescription, ...] = (
    SaferaSensorDescription(
        key="ambient_temperature",
        name="Ambient temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="surface_temperature",
        name="Surface temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="humidity",
        name="Humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="ambient_light",
        name="Ambient light",
        device_class=SensorDeviceClass.ILLUMINANCE,
        native_unit_of_measurement=LIGHT_LUX,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="air_quality_index",
        name="Air quality index",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="particle_index",
        name="Particle index",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="voc_uba",
        name="VOC index",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="co2_ppm",
        name="CO₂",
        device_class=SensorDeviceClass.CO2,
        native_unit_of_measurement="ppm",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="tvoc_ppb",
        name="TVOC",
        native_unit_of_measurement="ppb",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="heat_index",
        name="Pan heat estimate",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="battery_level",
        name="Battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="device_state",
        name="Device state",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaferaSensorDescription(
        key="alarm_status",
        name="Alarm status code",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaferaSensorDescription(
        key="sensor_errors",
        name="Sensor errors",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaferaSensorDescription(
        key="pcu_errors",
        name="PCU errors",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    SaferaSensorDescription(
        key="power_consumption",
        name="Cooktop power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="pcu_lqi",
        name="PCU link quality",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="pcu_ed",
        name="PCU energy detect",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
    ),
)

DCV_SENSOR_DESCRIPTIONS: tuple[SaferaSensorDescription, ...] = (
    SaferaSensorDescription(
        key="vent_final",
        name="Ventilation final control",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="vent_auto",
        name="Automatic ventilation control",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="motor1_speed",
        name="Ventilation motor 1 speed",
        state_class=SensorStateClass.MEASUREMENT,
    ),
    SaferaSensorDescription(
        key="stove_alarm",
        name="Stove guard alarm",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Safera sensors."""
    coordinator = entry.runtime_data
    entities: list[SaferaSensor] = [
        SaferaSensor(coordinator, entry, description)
        for description in SENSOR_DESCRIPTIONS
    ]

    dcv_report = coordinator.data.get("dcv_report")
    if dcv_report:
        for dcv_entry in dcv_report["entries"]:
            for description in DCV_SENSOR_DESCRIPTIONS:
                entities.append(
                    SaferaDcvSensor(
                        coordinator,
                        entry,
                        description,
                        dcv_entry["index"],
                    )
                )

    async_add_entities(entities)


class SaferaSensor(CoordinatorEntity[SaferaCoordinator], SensorEntity):
    """A sensor from the main Safera report."""

    entity_description: SaferaSensorDescription

    def __init__(
        self,
        coordinator: SaferaCoordinator,
        entry: ConfigEntry,
        description: SaferaSensorDescription,
    ) -> None:
        """Initialize a sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_has_entity_name = True
        self._attr_unique_id = f"{entry.data['address']}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["address"])},
            name=entry.title,
            manufacturer="Safera",
            model="Stove Guard / Cooker Hood",
        )

    @property
    def native_value(self) -> StateType:
        """Return the decoded sensor value."""
        report = (self.coordinator.data or {}).get("sensor_report", {})
        value = report.get(self.entity_description.key)
        if isinstance(value, list):
            return ", ".join(value) or "None"
        return value


class SaferaDcvSensor(CoordinatorEntity[SaferaCoordinator], SensorEntity):
    """A read-only sensor for a ventilation node."""

    entity_description: SaferaSensorDescription

    def __init__(
        self,
        coordinator: SaferaCoordinator,
        entry: ConfigEntry,
        description: SaferaSensorDescription,
        node_index: int,
    ) -> None:
        """Initialize a ventilation sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._node_index = node_index
        self._attr_has_entity_name = True
        self._attr_unique_id = (
            f"{entry.data['address']}_dcv_{node_index}_{description.key}"
        )
        self._attr_name = f"Node {node_index} {description.name}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["address"])},
            name=entry.title,
            manufacturer="Safera",
            model="Stove Guard / Cooker Hood",
        )

    @property
    def native_value(self) -> StateType:
        """Return the decoded ventilation value."""
        report = (self.coordinator.data or {}).get("dcv_report")
        if report is None:
            return None

        for entry in report["entries"]:
            if entry["index"] == self._node_index:
                return entry.get(self.entity_description.key)
        return None
