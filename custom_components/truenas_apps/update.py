"""Update entities: one per app, plus one for TrueNAS itself.

Home Assistant lists these under Settings > Updates, so pending updates are easy to spot.
"""

import asyncio
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import clean_markdown, clean_text, connect
from .const import CALL_TIMEOUT, CHANGELOG_LIMIT, DOMAIN
from .coordinator import Record, TrueNASConfigEntry, TrueNASCoordinator
from .entity import AppEntity, SystemEntity, add_per_item

_LOGGER = logging.getLogger(__name__)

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
    # running action for the app (with a percentage while it's an upgrade).
    _attr_supported_features = (
        UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS | UpdateEntityFeature.RELEASE_NOTES
    )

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

    @property
    def update_percentage(self) -> int | None:
        """How far TrueNAS says the upgrade is (None for other actions, or before it has said)."""
        return self.coordinator.progress.get(self._app)

    async def async_release_notes(self) -> str | None:
        """The changelog of the waiting update, as Markdown, or None if there's no update or TrueNAS has no text.

        Fetched when someone opens the update's dialog, not on every poll: it can be long and rarely changes. The
        dialog works without it, so a failure is only logged for debugging.
        """
        if not self.has_update:
            return None
        try:
            async with (
                asyncio.timeout(CALL_TIMEOUT),
                connect(self.hass, self.coordinator.config_entry.data) as call,
            ):
                summary = await call("app.upgrade_summary", [self._app])
        except (ClientError, TimeoutError, RuntimeError, PermissionError) as err:
            _LOGGER.debug("No changelog for %s: %s", self._app, clean_text(str(err) or type(err).__name__))
            return None
        changelog = text(summary.get("changelog")) if isinstance(summary, dict) else None
        return clean_markdown(changelog, CHANGELOG_LIMIT) or None if changelog else None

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
