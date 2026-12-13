"""Base classes shared by the entity platforms."""

from collections.abc import Callable
from typing import Literal

from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Record, TrueNASConfigEntry, TrueNASCoordinator


class TrueNASEntity(CoordinatorEntity[TrueNASCoordinator]):
    """What every entity of the integration shares: names come from translations, by ``translation_key``."""

    _attr_has_entity_name = True

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Home Assistant 2026.11 hook for an entity ID the user renamed: the entity is moved, not re-added.

        Nothing here is keyed on the entity ID (everything goes by the coordinator and the unique ID), so there is
        nothing to re-key; defining it opts in now, before it becomes mandatory.
        """
        super().async_entity_id_changed(old_entity_id)


class SystemEntity(TrueNASEntity):
    """An entity on the main "TrueNAS" device (pool usage, the system's own usage, the system update)."""

    def __init__(self, coordinator: TrueNASCoordinator, suffix: str) -> None:
        """``suffix`` keeps the unique id different for each kind of entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{suffix}"
        # No sw_version: the device registry only takes it when the entity is added, so it would go stale after a
        # TrueNAS update until Home Assistant restarts. The system update entity shows the running version live.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="TrueNAS",
            manufacturer="TrueNAS",
            configuration_url=f"https://{entry.data[CONF_HOST]}",
        )


class AppEntity(TrueNASEntity):
    """An entity belonging to one app. Each app becomes its own Home Assistant device."""

    def __init__(self, coordinator: TrueNASCoordinator, app: str, suffix: str) -> None:
        """``app`` is the TrueNAS app name; ``suffix`` keeps unique ids apart per entity kind."""
        super().__init__(coordinator)
        self._app = app
        device_id = f"{coordinator.config_entry.entry_id}_{app}"
        self._attr_unique_id = f"{device_id}_{suffix}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_id)}, name=app, manufacturer="TrueNAS")

    @property
    def app(self) -> Record:
        """The latest app.query record for this app."""
        return self.coordinator.data.apps[self._app]

    @property
    def available(self) -> bool:
        """Unavailable while the poll is failing or after the app was removed from TrueNAS."""
        return super().available and self._app in self.coordinator.data.apps


def add_per_item(
    entry: TrueNASConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    factory: Callable[[TrueNASCoordinator, str], Entity],
    kind: Literal["apps", "pools", "interfaces"] = "apps",
) -> None:
    """Create ``factory(coordinator, name)`` for every app (or pool) now and for any that show up later.

    ``kind`` is the part of the coordinator data to follow: "apps", "pools" or "interfaces".
    """
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def _add_new() -> None:
        """Add entities for apps or pools that don't have them yet (called at set-up and after every poll)."""
        current = set(getattr(coordinator.data, kind))
        if kind != "interfaces" and coordinator.last_update_success:
            # An app or pool that is gone has its device or sensor deleted (__init__._remove_stale), so forget it:
            # if it comes back, it gets new entities. Interfaces are left alone, because they vanish whenever a
            # reporting sample is missing, and their sensors just show unavailable then.
            known.intersection_update(current)
        new = current - known
        known.update(new)
        async_add_entities([factory(coordinator, name) for name in sorted(new)])

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))  # re-check after every poll
