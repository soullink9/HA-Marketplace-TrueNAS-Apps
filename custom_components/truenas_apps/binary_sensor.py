"""Binary sensors: whether each storage pool has a problem."""

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import clean_text
from .coordinator import TrueNASConfigEntry
from .entity import PoolEntity, add_per_item

# Every entity reads the coordinator's data, so Home Assistant needn't limit how many update at once.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: TrueNASConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add a health sensor per pool."""
    add_per_item(entry, async_add_entities, PoolHealth, "pools")


class PoolHealth(PoolEntity, BinarySensorEntity):
    """On (shown as "Problem") when TrueNAS says the pool isn't healthy: degraded, faulted, offline, disk errors..."""

    _attr_translation_key = "pool_health"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        """The opposite of TrueNAS's own ``healthy`` flag, or None (unknown) when it sent none.

        TrueNAS counts a pool with only minor notes (such as new ZFS features it could be upgraded to) as healthy.
        """
        healthy = self.pool.get("healthy")
        return not healthy if isinstance(healthy, bool) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """What's behind it, for notifications: ``status`` (e.g. "DEGRADED") and TrueNAS's explanation, if any."""
        return {
            key: clean_text(value) if isinstance(value := self.pool.get(source), str) else None
            for key, source in (("status", "status"), ("detail", "status_detail"))
        }
