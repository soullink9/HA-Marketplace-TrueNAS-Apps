"""Buttons: restart an app, or force-recreate it."""

from collections.abc import Callable

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TrueNASConfigEntry, TrueNASCoordinator
from .entity import AppEntity, add_per_item

# key (also the translation key for its name and icon):
#   (device class, entity category, the TrueNAS app.* methods to run, in order)
# Restart is an everyday control. Recreate (redeploy rebuilds the containers) is maintenance, so it's a
# configuration entity: Home Assistant keeps it off auto-generated dashboards and lists it under the device's
# Configuration section instead.
BUTTONS: dict[str, tuple[ButtonDeviceClass | None, EntityCategory | None, tuple[str, ...]]] = {
    "restart": (ButtonDeviceClass.RESTART, None, ("stop", "start")),
    "recreate": (None, EntityCategory.CONFIG, ("redeploy",)),
}

# Every entity reads the coordinator's data, so Home Assistant needn't limit how many update at once.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: TrueNASConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add every button in ``BUTTONS`` for every app."""
    for key in BUTTONS:
        add_per_item(entry, async_add_entities, _factory(key))


def _factory(key: str) -> Callable[[TrueNASCoordinator, str], AppButton]:
    """A factory for ``add_per_item`` that makes the ``key`` button of an app."""
    return lambda coordinator, app: AppButton(coordinator, app, key)


class AppButton(AppEntity, ButtonEntity):
    """One action button for one app."""

    def __init__(self, coordinator: TrueNASCoordinator, app: str, key: str) -> None:
        """Create the ``key`` button (see ``BUTTONS``) for ``app``."""
        super().__init__(coordinator, app, key)
        self._attr_translation_key = key
        self._attr_device_class, self._attr_entity_category, self._methods = BUTTONS[key]

    async def async_press(self) -> None:
        """Run the button's job(s) in the background."""
        methods = self._methods
        if methods[0] == "stop" and self.app.get("state") == "STOPPED":
            methods = methods[1:]  # "restarting" a stopped app is just a start
        self.coordinator.app_action(self._app, *methods)
