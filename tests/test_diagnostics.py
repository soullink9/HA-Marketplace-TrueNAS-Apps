"""The diagnostics download: the last poll's data, with everything private taken out."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.truenas_apps.diagnostics import TO_REDACT

from .fake_truenas import HOST_ID, Server


def pairs(node):
    """Every (key, value) pair at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key, value
            yield from pairs(value)
    elif isinstance(node, list):
        for item in node:
            yield from pairs(item)


async def test_diagnostics_are_redacted(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: MockConfigEntry, truenas: Server
) -> None:
    truenas.apps["plex"].update(notes="admin password: hunter2", portals={"Web UI": "http://10.0.0.5:32400/"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert result["data"]["apps"]["plex"]["state"] == "RUNNING"
    assert result["last_poll_succeeded"] is True and result["busy_apps"] == []
    text = repr(result)
    for secret in ("KEY", "hunter2", "10.0.0.5", "thevault", "nas.example.com", HOST_ID):
        assert secret not in text, f"{secret} survived redaction"
    for key, value in pairs(result):
        if key in TO_REDACT:  # Home Assistant leaves empty values (None, "") as they are: nothing to hide
            assert value == "**REDACTED**" or not value, key
