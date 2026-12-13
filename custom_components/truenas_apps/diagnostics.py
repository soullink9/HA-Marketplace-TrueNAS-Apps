"""The diagnostics download (Settings → Devices & services → TrueNAS Apps → ⋮ → Download diagnostics).

It holds the entry's settings and the last poll's data as TrueNAS sent it, which is what makes a bug report useful,
with everything private taken out first (``TO_REDACT``).
"""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY, CONF_HOST
from homeassistant.core import HomeAssistant

from .coordinator import TrueNASConfigEntry

# Keys whose values are replaced with "**REDACTED**" wherever they appear, however deeply nested:
# credentials and addresses from the entry, and the parts of TrueNAS's replies that identify a system or a person
# (host names, licence, serial and machine ID details, app notes, which often hold an app's default password, and the
# addresses and ports apps listen on).
TO_REDACT = {
    CONF_API_KEY,
    CONF_HOST,
    "hostname",
    "license",
    "serial",
    "system_serial",
    "guid",
    "host_id",
    "notes",
    "portals",
    "used_host_ips",
    "host_ip",
    "host_ips",
    "used_ports",
    "port_config",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: TrueNASConfigEntry) -> dict[str, Any]:
    """The entry's settings and the coordinator's last data, redacted."""
    coordinator = entry.runtime_data
    return {
        "entry": {
            "unique_id": "**REDACTED**" if entry.unique_id else None,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "last_poll_succeeded": coordinator.last_update_success,
        "busy_apps": sorted(coordinator.busy),
        "data": async_redact_data(asdict(coordinator.data), TO_REDACT) if coordinator.data else None,
    }
