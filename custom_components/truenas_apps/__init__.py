"""TrueNAS Apps: Docker apps from TrueNAS in Home Assistant (status, updates and controls).

File map: ``api.py`` talks to TrueNAS, ``coordinator.py`` polls it and runs actions,
``entity.py`` has the shared entity bases, and ``sensor.py``/``binary_sensor.py``/``switch.py``/``button.py``/
``update.py`` are the entity platforms, ``services.py`` the get_logs action. ``config_flow.py`` is the setup form,
``diagnostics.py`` the diagnostics download. ``const.py`` holds the shared constants; ``translations/en.json`` and
``icons.json`` the names, texts and icons. ``quality_scale.yaml`` records how each Home Assistant quality scale rule
is met.
"""

import logging

from homeassistant.const import CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS
from .coordinator import TrueNASConfigEntry, TrueNASCoordinator
from .entity import app_url
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

# Set up in the UI only; Home Assistant requires saying so when an integration has async_setup.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the get_logs action once, when Home Assistant loads the integration."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Create the coordinator, do the first poll, then load the entity platforms."""
    _update_ssl_issue(hass, entry)
    coordinator = TrueNASCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()  # raises (and retries later) if TrueNAS is down
    entry.runtime_data = coordinator
    _adopt_unique_id(hass, entry)
    entry.async_on_unload(coordinator.async_add_listener(lambda: _remove_stale(hass, entry)))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(coordinator.async_add_listener(lambda: _update_app_links(hass, entry)))


async def async_unload_entry(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Unload the platforms (the coordinator goes away with the entry). Raises if a platform won't unload."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """The entry was deleted: take its repair issue with it."""
    ir.async_delete_issue(hass, DOMAIN, _ssl_issue_id(entry))


async def async_remove_config_entry_device(hass: HomeAssistant, entry: TrueNASConfigEntry, device: DeviceEntry) -> bool:
    """Let the user delete an app's device from the UI, but only once the app is gone from TrueNAS.

    Devices of removed apps are normally deleted by ``_remove_stale`` after the next poll; this covers the case where
    the user is quicker, or the entry isn't loaded.
    """
    coordinator: TrueNASCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None or coordinator.data is None:  # not loaded, so we can't tell what still exists
        return False
    live = {entry.entry_id} | {f"{entry.entry_id}_{app}" for app in coordinator.data.apps}
    if any(ident in live for domain, ident in device.identifiers if domain == DOMAIN):
        return False  # the TrueNAS device itself, or an app that still exists
    # Reload afterwards so an app that is reinstalled later gets fresh entities.
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


def _ssl_issue_id(entry: TrueNASConfigEntry) -> str:
    """The repair issue that says certificate verification is off for this entry."""
    return f"verify_ssl_off_{entry.entry_id}"


@callback
def _update_ssl_issue(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Show a repair (and log a warning) while SSL verification is off; clear it once it's on.

    Turning verification off is the user's choice, but it lets a device on the network pose as TrueNAS and capture
    the API key, so it stays visible under Settings → Repairs until it's fixed (or the user ignores it there).
    Reconfigure reloads the entry, so changing the setting updates the repair straight away.
    """
    if entry.data[CONF_VERIFY_SSL]:
        ir.async_delete_issue(hass, DOMAIN, _ssl_issue_id(entry))
        return
    _LOGGER.warning(
        "SSL certificate verification is off for TrueNAS %s: the connection is encrypted, but a device on the "
        "network could pose as TrueNAS and capture the API key. Install a trusted certificate on TrueNAS and turn "
        "verification on (Reconfigure) to remove this warning",
        entry.data[CONF_HOST],
    )
    ir.async_create_issue(
        hass,
        DOMAIN,
        _ssl_issue_id(entry),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="verify_ssl_off",
        translation_placeholders={"host": entry.data[CONF_HOST]},
    )


@callback
def _adopt_unique_id(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Give an entry set up without a unique ID (before 2026.12.13, or with a key that couldn't read it) TrueNAS's.

    The ID comes from ``system.host_id``, read on every poll. It's only taken when no other entry already has it, so
    two entries for the same TrueNAS (possible before) keep working; Home Assistant then just can't tell them apart.
    """
    host_id = entry.runtime_data.data.host_id
    if entry.unique_id is not None or host_id is None:
        return
    if any(other.unique_id == host_id for other in hass.config_entries.async_entries(DOMAIN)):
        return
    hass.config_entries.async_update_entry(entry, unique_id=host_id)


@callback
def _remove_stale(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """After a successful poll, delete the devices of apps and the entities of pools that TrueNAS no longer has.

    Deleting a device or entity also removes it from Home Assistant; if the app or pool comes back, the next poll
    adds it again (see ``entity.add_per_item``). Nothing is deleted while polls fail, since the data is then old.
    """
    coordinator = entry.runtime_data
    if not coordinator.last_update_success:
        return
    data = coordinator.data
    devices = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        for domain, ident in device.identifiers:
            app = ident.removeprefix(f"{entry.entry_id}_")
            if domain == DOMAIN and ident != entry.entry_id and app not in data.apps:
                _LOGGER.debug("App %s is gone from TrueNAS: removing its device", app)
                devices.async_update_device(device.id, remove_config_entry_id=entry.entry_id)
                break
    entities = er.async_get(hass)
    pool_prefix = f"{entry.entry_id}_pool_"
    for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
        if entity.unique_id.startswith(pool_prefix) and entity.unique_id.removeprefix(pool_prefix) not in data.pools:
            _LOGGER.debug(
                "Pool %s is gone from TrueNAS: removing %s",
                entity.unique_id.removeprefix(pool_prefix),
                entity.entity_id,
            )
            entities.async_remove(entity.entity_id)


@callback
def _update_app_links(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Point each app device's "Visit" link at the app's own web page, and keep it right when TrueNAS changes it.

    The entities' ``DeviceInfo`` has the link too, but Home Assistant only reads that when an entity is added, so
    without this a changed port would keep the old link until a restart.
    """
    coordinator = entry.runtime_data
    if not coordinator.last_update_success:
        return
    devices = dr.async_get(hass)
    for name, app in coordinator.data.apps.items():
        device = devices.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_{name}"), entry.entry_id)
        url = app_url(app.get("portals"), entry.data[CONF_HOST])
        if device is not None and device.configuration_url != url:
            devices.async_update_device(device.id, configuration_url=url)
