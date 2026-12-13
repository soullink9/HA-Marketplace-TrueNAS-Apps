"""Sensors: each app's status and usage, pool usage, and the TrueNAS system's own CPU, memory and network."""

from collections.abc import Callable
import math
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfDataRate, UnitOfInformation
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import Record, TrueNASConfigEntry, TrueNASCoordinator
from .entity import AppEntity, SystemEntity, add_per_item

# The app states TrueNAS reports (app.query "state"), lower-cased; their display names are in translations.
APP_STATES = ["running", "deploying", "stopping", "stopped", "crashed"]

# Network directions: (key in TrueNAS's app.stats, key in its reporting.realtime). The names are in translations.
DIRECTIONS = {"rx": ("rx_bytes", "received_bytes_rate"), "tx": ("tx_bytes", "sent_bytes_rate")}

# Every entity reads the coordinator's data, so Home Assistant needn't limit how many update at once.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: TrueNASConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the per-app sensors, a usage sensor per pool and per network interface, and the system sensors."""
    for factory in (AppStatus, AppCpu, AppMemory):
        add_per_item(entry, async_add_entities, factory)
    for direction in DIRECTIONS:
        add_per_item(entry, async_add_entities, _per_direction(AppNetwork, direction))
        add_per_item(entry, async_add_entities, _per_direction(InterfaceRate, direction), "interfaces")
    add_per_item(entry, async_add_entities, PoolUsage, "pools")
    coordinator = entry.runtime_data
    system = (SystemCpu, SystemMemoryUsage, SystemMemoryUsed, ZfsCache)
    async_add_entities([sensor(coordinator) for sensor in system])


def _per_direction[T](
    cls: Callable[[TrueNASCoordinator, str, str], T], direction: str
) -> Callable[[TrueNASCoordinator, str], T]:
    """A factory for ``add_per_item`` that makes ``cls``'s sensor for one network direction ("rx" or "tx")."""
    return lambda coordinator, name: cls(coordinator, name, direction)


def number(value: Any) -> float | None:
    """A number TrueNAS sent, or None for anything else (a bool, NaN and infinity count as anything else)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


class AppStatus(AppEntity, SensorEntity):
    """The app's state: running, deploying, stopping, stopped or crashed (an enum, so automations can pick one)."""

    _attr_translation_key = "status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = APP_STATES

    def __init__(self, coordinator: TrueNASCoordinator, app: str) -> None:
        """Create the status sensor for ``app``."""
        super().__init__(coordinator, app, "status")

    @property
    def native_value(self) -> str | None:
        """TrueNAS reports e.g. "RUNNING"; Home Assistant states are lower case. A state not in the list is unknown."""
        state = self.app.get("state")
        value = state.lower() if isinstance(state, str) else None
        return value if value in APP_STATES else None


class AppUsage(AppEntity, SensorEntity):
    """Base for an app's usage figures, read from the ``app.stats`` sample of the last poll.

    A stopped app reads 0 (TrueNAS reports it so). Unavailable when the API key can't read the sample or TrueNAS
    sent none this poll.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def stats(self) -> Record:
        """This app's ``app.stats`` record (only read while available, so it exists)."""
        return (self.coordinator.data.app_stats or {})[self._app]

    @property
    def available(self) -> bool:
        """Available while the last poll got a sample that includes this app."""
        app_stats = self.coordinator.data.app_stats if super().available else None
        return app_stats is not None and self._app in app_stats


class AppCpu(AppUsage):
    """Percent of the whole system's CPU the app's containers use (100 % = every core busy), as TrueNAS shows it."""

    _attr_translation_key = "cpu"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator, app: str) -> None:
        """Create the CPU sensor for ``app``."""
        super().__init__(coordinator, app, "cpu")

    @property
    def native_value(self) -> float | None:
        """TrueNAS's figure, measured over 2 seconds."""
        return number(self.stats.get("cpu_usage"))


class AppMemory(AppUsage):
    """Memory the app's containers use, in total."""

    _attr_translation_key = "memory"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.MEBIBYTES
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: TrueNASCoordinator, app: str) -> None:
        """Create the memory sensor for ``app``."""
        super().__init__(coordinator, app, "memory")

    @property
    def native_value(self) -> float | None:
        """Bytes in use."""
        return number(self.stats.get("memory"))


class AppNetwork(AppUsage):
    """The app's network traffic in one direction, summed over its container networks.

    Off by default: two per app add up quickly, and most people never chart them. Enabling one costs nothing extra,
    since the poll reads the same sample either way.
    """

    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.BYTES_PER_SECOND
    _attr_suggested_unit_of_measurement = UnitOfDataRate.KIBIBYTES_PER_SECOND
    _attr_suggested_display_precision = 1
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: TrueNASCoordinator, app: str, direction: str) -> None:
        """Create the ``direction`` ("rx" or "tx", see ``DIRECTIONS``) traffic sensor for ``app``."""
        super().__init__(coordinator, app, f"network_{direction}")
        self._key, _ = DIRECTIONS[direction]
        self._attr_translation_key = f"network_{direction}"

    @property
    def native_value(self) -> float | None:
        """Bytes per second over 2 seconds, all of the app's networks together."""
        networks = self.stats.get("networks")
        if not isinstance(networks, list):
            return None
        rates = [number(n.get(self._key)) for n in networks if isinstance(n, dict)]
        return sum(r for r in rates if r is not None)


class PoolUsage(SystemEntity, SensorEntity):
    """Percent of a storage pool that is used."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator, pool: str) -> None:
        """Create the usage sensor for ``pool``."""
        super().__init__(coordinator, f"pool_{pool}")
        self._pool = pool
        self._attr_translation_key = "pool_usage"
        self._attr_translation_placeholders = {"pool": pool}

    @property
    def available(self) -> bool:
        """Unavailable while polling fails or after the pool was removed."""
        return super().available and self._pool in self.coordinator.data.pools

    @property
    def native_value(self) -> float | None:
        """Allocated space as a percentage of the pool size (None if TrueNAS gave no numbers)."""
        pool = self.coordinator.data.pools[self._pool]
        size, used = number(pool.get("size")), number(pool.get("allocated"))
        if not size or used is None:
            return None
        return round(used / size * 100, 1)


class SystemUsage(SystemEntity, SensorEntity):
    """Base for the TrueNAS system's own usage, read from the ``reporting.realtime`` sample of the last poll.

    Unavailable when the API key can't read reporting data (it needs the REPORTING_READ role) or no sample came.
    """

    _attr_state_class = SensorStateClass.MEASUREMENT

    def section(self, name: str) -> Record:
        """One part of the sample (``cpu``, ``memory``), or {} if TrueNAS left it out."""
        found = (self.coordinator.data.system_stats or {}).get(name)
        return found if isinstance(found, dict) else {}

    @property
    def available(self) -> bool:
        """Available while the last poll got a sample."""
        return super().available and self.coordinator.data.system_stats is not None


class SystemCpu(SystemUsage):
    """Percent of all CPU cores in use."""

    _attr_translation_key = "system_cpu"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        """Create the system CPU sensor."""
        super().__init__(coordinator, "cpu")

    @property
    def native_value(self) -> float | None:
        """The all-cores figure (``cpu.cpu.usage``); TrueNAS also lists each core as ``cpu0``, ``cpu1``..."""
        total = self.section("cpu").get("cpu")
        return number(total.get("usage")) if isinstance(total, dict) else None


class SystemMemory(SystemUsage):
    """Base for the memory sensors: used memory is total minus what Linux reports as available."""

    def used(self) -> tuple[float, float] | None:
        """(bytes used, bytes total), or None when TrueNAS gave no usable numbers."""
        memory = self.section("memory")
        total, available = number(memory.get("physical_memory_total")), number(memory.get("physical_memory_available"))
        if not total or available is None:
            return None
        return total - available, total


class SystemMemoryUsage(SystemMemory):
    """Percent of physical memory in use."""

    _attr_translation_key = "memory_usage"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        """Create the memory percentage sensor."""
        super().__init__(coordinator, "memory_usage")

    @property
    def native_value(self) -> float | None:
        """Used as a percentage of total."""
        used = self.used()
        return round(used[0] / used[1] * 100, 1) if used else None


class SystemMemoryUsed(SystemMemory):
    """Physical memory in use."""

    _attr_translation_key = "memory_used"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.GIBIBYTES
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        """Create the memory used sensor."""
        super().__init__(coordinator, "memory_used")

    @property
    def native_value(self) -> float | None:
        """Bytes in use."""
        used = self.used()
        return used[0] if used else None


class ZfsCache(SystemUsage):
    """Memory the ZFS cache (ARC) holds. ZFS gives it back when apps need memory, so it isn't counted as used here."""

    _attr_translation_key = "zfs_cache"
    _attr_device_class = SensorDeviceClass.DATA_SIZE
    _attr_native_unit_of_measurement = UnitOfInformation.BYTES
    _attr_suggested_unit_of_measurement = UnitOfInformation.GIBIBYTES
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        """Create the ZFS cache sensor."""
        super().__init__(coordinator, "zfs_cache")

    @property
    def native_value(self) -> float | None:
        """ARC size in bytes."""
        return number(self.section("memory").get("arc_size"))


class InterfaceRate(SystemEntity, SensorEntity):
    """Traffic on one TrueNAS network interface in one direction (one sensor per interface, so none is counted twice)."""

    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.BYTES_PER_SECOND
    _attr_suggested_unit_of_measurement = UnitOfDataRate.KIBIBYTES_PER_SECOND
    _attr_suggested_display_precision = 1
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: TrueNASCoordinator, interface: str, direction: str) -> None:
        """Create the ``direction`` ("rx" or "tx", see ``DIRECTIONS``) traffic sensor for ``interface``."""
        super().__init__(coordinator, f"interface_{interface}_{direction}")
        self._interface = interface
        _, self._key = DIRECTIONS[direction]
        self._attr_translation_key = f"interface_{direction}"
        self._attr_translation_placeholders = {"interface": interface}

    @property
    def available(self) -> bool:
        """Unavailable without a sample, or after the interface was removed."""
        return super().available and self._interface in self.coordinator.data.interfaces

    @property
    def native_value(self) -> float | None:
        """Bytes per second (0 while the link is down)."""
        return number(self.coordinator.data.interfaces[self._interface].get(self._key))
