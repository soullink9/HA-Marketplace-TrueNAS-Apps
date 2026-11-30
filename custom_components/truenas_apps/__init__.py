"""TrueNAS Apps: Docker apps from TrueNAS in Home Assistant (status, updates and controls).

File map: ``api.py`` talks to TrueNAS, ``coordinator.py`` polls it and runs actions,
``entity.py`` has the shared entity bases, and ``sensor.py``/``switch.py``/``button.py``/
``update.py`` are the entity platforms, ``services.py`` the get_logs action. ``config_flow.py`` is the setup form,
``diagnostics.py`` the diagnostics download. ``const.py`` holds the shared constants; ``translations/en.json`` and
``icons.json`` the names, texts and icons.
"""

import logging

from homeassistant.const import CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS
from .coordinator import TrueNASConfigEntry, TrueNASCoordinator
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
    if not entry.data[CONF_VERIFY_SSL]:
        _LOGGER.warning(
            "SSL certificate verification is off for TrueNAS %s: the connection is encrypted, but a device on the "
            "network could pose as TrueNAS and capture the API key. Install a trusted certificate on TrueNAS and turn "
            "verification on (Reconfigure) to remove this warning",
            entry.data[CONF_HOST],
        )
    entry.runtime_data = TrueNASCoordinator(hass, entry)
    await entry.runtime_data.async_config_entry_first_refresh()  # raises (and retries later) if TrueNAS is down
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
    """Unload the platforms (the coordinator goes away with the entry). Raises if a platform won't unload."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def async_remove_config_entry_device(hass: HomeAssistant, entry: TrueNASConfigEntry, device: DeviceEntry) -> bool:
    """Let the user delete an app's device from the UI, but only once the app is gone from TrueNAS."""
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None or coordinator.data is None:  # not loaded, so we can't tell what still exists
        return False
    live = {entry.entry_id} | {f"{entry.entry_id}_{app}" for app in coordinator.data["apps"]}
    if any(ident in live for domain, ident in device.identifiers if domain == DOMAIN):
        return False  # the TrueNAS device itself, or an app that still exists
    # Reload afterwards so an app that is reinstalled later gets fresh entities.
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True
