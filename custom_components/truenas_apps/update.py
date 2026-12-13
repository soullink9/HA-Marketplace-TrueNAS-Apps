"""Update entities: one per app, plus one for TrueNAS itself.

Home Assistant lists these under Settings > Updates, so pending updates are easy to spot.
"""

from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import Record, TrueNASConfigEntry, TrueNASCoordinator
from .entity import AppEntity, SystemEntity, add_per_item

# Every entity reads the coordinator's data, so Home Assistant needn't limit how many update at once.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: TrueNASConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add an update entity per app and one for the TrueNAS system."""
    add_per_item(entry, async_add_entities, AppUpdate)
    async_add_entities([SystemUpdate(entry.runtime_data)])


def text(value: Any) -> str | None:
    """A non-empty string TrueNAS sent, or None for anything else (a number, a list, "")."""
    return value if isinstance(value, str) and value else None


class AppUpdate(AppEntity, UpdateEntity):
    """An app's update. The Install button upgrades the app through TrueNAS."""

    _attr_name = None  # named after the device (the app)
    _attr_translation_key = "app"  # for its icon, shown when the app has no picture of its own
    # PROGRESS: Home Assistant only reads ``in_progress`` from entities that declare it, and this one reports any
    # running action for the app (no percentage: TrueNAS's job progress isn't polled).
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    def __init__(self, coordinator: TrueNASCoordinator, app: str) -> None:
        """Create the update entity for ``app``."""
        super().__init__(coordinator, app, "update")
        self._attr_title = app

    @property
    def entity_picture(self) -> str | None:
        """The app's own icon from TrueNAS (None if it has none)."""
        metadata = self.app.get("metadata")
        icon = metadata.get("icon") if isinstance(metadata, dict) else None
        return icon if isinstance(icon, str) else None

    @property
    def installed_version(self) -> str | None:
        """The version running now."""
        return text(self.app.get("version"))

    @property
    def latest_version(self) -> str | None:
        """The newest version; equal to the installed one when there is no update.

        When TrueNAS flags an update but names no version, a placeholder keeps the two different, since Home Assistant
        only asks ``has_update`` when they differ.
        """
        app = self.app
        if not app.get("upgrade_available"):
            return text(app.get("version"))
        return text(app.get("latest_version")) or text(app.get("latest_app_version")) or "update available"

    @property
    def has_update(self) -> bool:
        """TrueNAS says whether the app has an update, so its answer wins over comparing version strings."""
        return bool(self.app.get("upgrade_available"))

    @property
    def in_progress(self) -> bool:
        """True while any action (including this upgrade) is running for the app."""
        return self._app in self.coordinator.busy

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Upgrade the app. Runs in the background until TrueNAS finishes the job."""
        self.coordinator.app_action(self._app, "upgrade")


class SystemUpdate(SystemEntity, UpdateEntity):
    """The TrueNAS operating system. Shows when an update exists but never installs one."""

    _attr_name = None  # named after the device ("TrueNAS")
    _attr_translation_key = "system"  # for its icon
    _attr_title = "TrueNAS"
    _attr_supported_features = UpdateEntityFeature.INSTALL  # kept only so the button can explain itself

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        """Create the system update entity."""
        super().__init__(coordinator, "system_update")

    @property
    def _new(self) -> Record:
        """The 'new_version' part of update.status (empty when up to date)."""
        status = (self.coordinator.data.update or {}).get("status")
        new = status.get("new_version") if isinstance(status, dict) else None
        return new if isinstance(new, dict) else {}

    @property
    def available(self) -> bool:
        """Unavailable if the API key may not read update.status."""
        return super().available and self.coordinator.data.update is not None

    @property
    def installed_version(self) -> str | None:
        """The running TrueNAS version, e.g. 25.10.7."""
        return self.coordinator.data.version

    @property
    def latest_version(self) -> str | None:
        """The newer version if there is one, otherwise the installed version."""
        return text(self._new.get("version")) or self.installed_version

    @property
    def has_update(self) -> bool:
        """TrueNAS names a new version only when there is one, so that's the answer (no version-string comparison)."""
        return text(self._new.get("version")) is not None

    @property
    def release_url(self) -> str | None:
        """Link to the release notes of the new version."""
        return text(self._new.get("release_notes_url"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """System details (same as TrueNAS's System Information card) for dashboards to read."""
        data = self.coordinator.data
        info = data.info
        if not info:  # the API key can't read system info
            return {}
        return {
            "hostname": info.get("hostname"),
            "platform": "TrueNAS hardware" if data.ix else "Generic",
            "edition": "Enterprise" if info.get("license") else "Community",
            "version_name": info.get("codename"),
        }

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        """Deliberately refuse: a system update should be run from TrueNAS after a backup."""
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="system_update_refused")
