"""Names, icons and texts: every entity's name and icon resolve, English names never change, no URLs in texts."""

import json
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
import yaml

from custom_components.truenas_apps.const import DOMAIN
from custom_components.truenas_apps.sensor import APP_STATES

INTEGRATION = Path(__file__).parents[1] / "custom_components" / DOMAIN
EN = json.loads((INTEGRATION / "translations" / "en.json").read_text())
ICONS = json.loads((INTEGRATION / "icons.json").read_text())

# Renaming one of these renames every user's entities, so changing this table is a breaking change.
NAMES = {
    "sensor.plex_status": "plex Status",
    "sensor.plex_cpu_usage": "plex CPU usage",
    "sensor.plex_memory_usage": "plex Memory usage",
    "switch.plex": "plex",
    "button.plex_restart": "plex Restart",
    "button.plex_force_recreate": "plex Force recreate",
    "update.plex": "plex",
    "binary_sensor.truenas_tank_health": "TrueNAS tank health",
    "sensor.truenas_tank_usage": "TrueNAS tank usage",
    "sensor.truenas_cpu_usage": "TrueNAS CPU usage",
    "sensor.truenas_memory_usage": "TrueNAS Memory usage",
    "sensor.truenas_memory_used": "TrueNAS Memory used",
    "sensor.truenas_zfs_cache": "TrueNAS ZFS cache",
    "sensor.truenas_enp1s0_received": "TrueNAS enp1s0 received",
    "sensor.truenas_enp1s0_sent": "TrueNAS enp1s0 sent",
    "update.truenas": "TrueNAS",
}


def strings(node, path=""):
    """Every text in a translations file, with where it is."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from strings(value, f"{path}.{key}")
    else:
        yield path, node


async def test_entity_names_and_icons(
    hass: HomeAssistant, loaded: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    for entity_id, name in NAMES.items():
        assert hass.states.get(entity_id).attributes["friendly_name"] == name, entity_id
    entries = er.async_entries_for_config_entry(entity_registry, loaded.entry_id)
    assert len(entries) == 3 * 9 + 2 + 4 + 4 + 1  # per app, per pool, system sensors, interfaces, system update
    for entry in entries:
        key = entry.translation_key
        assert key, f"{entry.entity_id} has no translation key"
        assert ICONS["entity"][entry.domain][key]["default"].startswith("mdi:"), entry.entity_id
        if entry.has_entity_name and entry.original_name is not None:
            assert "name" in EN["entity"][entry.domain][key], entry.entity_id


def test_status_states_are_translated() -> None:
    assert set(EN["entity"]["sensor"]["status"]["state"]) == set(APP_STATES)


def test_no_urls_and_every_field_described() -> None:
    for where, text in strings(EN):
        assert not re.search(r"https?://|www\.", text), f"hassfest refuses URLs in translations: {where}"
    for step, form in EN["config"]["step"].items():
        assert set(form["data"]) == set(form["data_description"]), f"{step}: every field needs a data_description"


def test_every_error_and_issue_the_code_raises_has_text() -> None:
    code = "".join(path.read_text() for path in INTEGRATION.glob("*.py"))
    keys = set(re.findall(r'translation_key="(\w+)"', code)) | set(re.findall(r'_error\(\w+, "(\w+)"', code))
    assert keys - {"verify_ssl_off"} <= set(EN["exceptions"])
    assert "verify_ssl_off" in EN["issues"]
    for reason in set(re.findall(r'reason="(\w+)"', code)):
        assert reason in EN["config"]["abort"], reason
    for error in set(re.findall(r'errors\[[^]]+\] = "(\w+)"', code)):
        assert error in EN["config"]["error"], error


def test_action_fields_match_services_yaml() -> None:
    services = yaml.safe_load((INTEGRATION / "services.yaml").read_text())
    for name, service in services.items():
        assert set(service["fields"]) == set(EN["services"][name]["fields"])
        assert ICONS["services"][name]["service"].startswith("mdi:")
