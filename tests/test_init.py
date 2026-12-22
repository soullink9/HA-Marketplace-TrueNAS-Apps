"""Setting up and unloading, failures at setup, the SSL repair, the unique ID, and stale devices."""

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps.const import DOMAIN
from custom_components.truenas_apps.entity import app_url

from .conftest import DATA
from .fake_truenas import HOST_ID, Server, new_app
from .helpers import poll


async def test_setup_and_unload(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    assert loaded.state is ConfigEntryState.LOADED
    assert hass.states.get("switch.plex").state == "on"
    assert truenas.open == 0, "a connection was left open"
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("switch.plex").state == "unavailable"


async def test_truenas_down_at_setup_retries(hass: HomeAssistant, entry: MockConfigEntry, truenas: Server) -> None:
    truenas.up = False
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_rejected_key_at_setup_starts_reauth(
    hass: HomeAssistant, entry: MockConfigEntry, truenas: Server
) -> None:
    truenas.key = "OTHER"
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_ssl_off_raises_a_repair_until_turned_on(
    hass: HomeAssistant, truenas: Server, issue_registry: ir.IssueRegistry
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={**DATA, CONF_VERIFY_SSL: False}, unique_id=HOST_ID)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    issue = issue_registry.async_get_issue(DOMAIN, f"verify_ssl_off_{entry.entry_id}")
    assert issue is not None and issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"host": DATA[CONF_HOST]}
    hass.config_entries.async_update_entry(entry, data=dict(DATA))
    await hass.config_entries.async_reload(entry.entry_id)
    assert issue_registry.async_get_issue(DOMAIN, f"verify_ssl_off_{entry.entry_id}") is None


async def test_removing_the_entry_removes_its_repair(
    hass: HomeAssistant, truenas: Server, issue_registry: ir.IssueRegistry
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={**DATA, CONF_VERIFY_SSL: False}, unique_id=HOST_ID)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    assert issue_registry.async_get_issue(DOMAIN, f"verify_ssl_off_{entry.entry_id}") is None


async def test_older_entry_adopts_the_unique_id(hass: HomeAssistant, truenas: Server) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DATA), unique_id=None)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.unique_id == HOST_ID


async def test_duplicate_older_entries_dont_fight_over_the_id(hass: HomeAssistant, truenas: Server) -> None:
    first = MockConfigEntry(domain=DOMAIN, data=dict(DATA), unique_id=HOST_ID)
    second = MockConfigEntry(domain=DOMAIN, data={**DATA, CONF_HOST: "192.168.1.10"}, unique_id=None)
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert first.state is second.state is ConfigEntryState.LOADED
    assert second.unique_id is None


async def test_removed_app_loses_its_device_and_comes_back(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    truenas: Server,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
) -> None:
    ident = (DOMAIN, f"{loaded.entry_id}_plex")
    assert device_registry.async_get_device_by_identifier(ident, loaded.entry_id) is not None
    removed = truenas.apps.pop("plex")
    await poll(hass)
    assert device_registry.async_get_device_by_identifier(ident, loaded.entry_id) is None
    assert entity_registry.async_get_entity_id("switch", DOMAIN, f"{loaded.entry_id}_plex_switch") is None
    assert hass.states.get("switch.plex") is None
    truenas.apps["plex"] = removed
    await poll(hass)
    assert device_registry.async_get_device_by_identifier(ident, loaded.entry_id) is not None
    assert hass.states.get("switch.plex").state == "on"


async def test_nothing_is_removed_while_polls_fail(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, device_registry: dr.DeviceRegistry
) -> None:
    truenas.up = False
    await poll(hass)
    assert (
        device_registry.async_get_device_by_identifier((DOMAIN, f"{loaded.entry_id}_plex"), loaded.entry_id) is not None
    )
    assert hass.states.get("switch.plex").state == "unavailable"


async def test_new_app_and_pool_appear_without_reload(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.apps["jellyfin"] = new_app("jellyfin")
    truenas.pools["fast"] = {"name": "fast", "size": 100, "allocated": 25}
    await poll(hass)
    assert hass.states.get("switch.jellyfin").state == "on"
    assert hass.states.get("sensor.truenas_fast_usage").state == "25.0"


async def test_removed_pool_loses_its_sensor(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, entity_registry: er.EntityRegistry
) -> None:
    assert hass.states.get("sensor.truenas_tank_usage") is not None
    truenas.pools.clear()
    await poll(hass)
    assert entity_registry.async_get_entity_id("sensor", DOMAIN, f"{loaded.entry_id}_pool_tank") is None
    assert hass.states.get("sensor.truenas_tank_usage") is None


async def test_user_can_delete_only_devices_of_removed_apps(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, device_registry: dr.DeviceRegistry
) -> None:
    from custom_components.truenas_apps import async_remove_config_entry_device

    system = device_registry.async_get_device_by_identifier((DOMAIN, loaded.entry_id), loaded.entry_id)
    plex = device_registry.async_get_device_by_identifier((DOMAIN, f"{loaded.entry_id}_plex"), loaded.entry_id)
    assert not await async_remove_config_entry_device(hass, loaded, system)
    assert not await async_remove_config_entry_device(hass, loaded, plex)
    truenas.apps.pop("plex")
    loaded.runtime_data.data.apps.pop("plex")  # as if the user is quicker than the next poll's clean-up
    assert await async_remove_config_entry_device(hass, loaded, plex)
    await hass.async_block_till_done()


async def test_device_deletion_refused_while_not_loaded(
    hass: HomeAssistant, loaded: MockConfigEntry, device_registry: dr.DeviceRegistry
) -> None:
    from custom_components.truenas_apps import async_remove_config_entry_device

    plex = device_registry.async_get_device_by_identifier((DOMAIN, f"{loaded.entry_id}_plex"), loaded.entry_id)
    await hass.config_entries.async_unload(loaded.entry_id)
    assert not await async_remove_config_entry_device(hass, loaded, plex)


async def test_devices(hass: HomeAssistant, loaded: MockConfigEntry, device_registry: dr.DeviceRegistry) -> None:
    system = device_registry.async_get_device_by_identifier((DOMAIN, loaded.entry_id), loaded.entry_id)
    assert system.name == "TrueNAS" and system.manufacturer == "TrueNAS"
    assert system.configuration_url == "https://nas.example.com"
    plex = device_registry.async_get_device_by_identifier((DOMAIN, f"{loaded.entry_id}_plex"), loaded.entry_id)
    assert plex.name == "plex"


async def test_renamed_entity_id_is_kept_in_place(
    hass: HomeAssistant, loaded: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    entity_registry.async_update_entity("switch.plex", new_entity_id="switch.media_server")
    await hass.async_block_till_done()
    assert hass.states.get("switch.media_server").state == "on"
    assert hass.states.get("switch.plex") is None


async def test_app_device_links_to_the_app(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, device_registry: dr.DeviceRegistry
) -> None:
    def link(app: str) -> str | None:
        ident = (DOMAIN, f"{loaded.entry_id}_{app}")
        return device_registry.async_get_device_by_identifier(ident, loaded.entry_id).configuration_url

    assert link("plex") == "http://192.168.1.10:32400/web"
    truenas.apps["plex"]["portals"] = {"Web UI": "http://192.168.1.10:32401/web"}
    truenas.apps["sonarr"]["portals"] = {}
    truenas.apps["jellyfin"] = new_app("jellyfin")
    await poll(hass)
    assert link("plex") == "http://192.168.1.10:32401/web", "the link must follow TrueNAS without a restart"
    assert link("sonarr") is None
    assert link("jellyfin") == "http://192.168.1.10:32400/web"


@pytest.mark.parametrize(
    ("portals", "url"),
    [
        ({"Web UI": "https://10.0.0.5/"}, "https://10.0.0.5/"),
        ({"Admin": "http://10.0.0.5:81/", "Web UI": "http://10.0.0.5:80/x"}, "http://10.0.0.5/x"),
        ({"Admin": "http://10.0.0.5:81/", "Other": "http://10.0.0.5:82/"}, "http://10.0.0.5:81/"),
        ({"Web UI": "http://0.0.0.0:8096/"}, "http://nas.example.com:8096/"),
        ({"Web UI": "http://127.0.0.1:8096/"}, "http://nas.example.com:8096/"),
        ({"Web UI": "http://localhost:8096/"}, "http://nas.example.com:8096/"),
        ({"Web UI": "http://[::]:8096/"}, "http://nas.example.com:8096/"),
        ({"Web UI": "http://app.example.com/"}, "http://app.example.com/"),
        ({"Web UI": "javascript:alert(1)", "Admin": "http://10.0.0.5/"}, "http://10.0.0.5/"),
        ({"Web UI": "http://user:pass@10.0.0.5/"}, None),
        ({"Web UI": "http://10.0.0.5:notaport/"}, None),
        ({"Web UI": 5}, None),
        ({"Web UI": "/web"}, None),
        ({}, None),
        (None, None),
        (["http://10.0.0.5/"], None),
    ],
)
def test_app_url(portals: object, url: str | None) -> None:
    assert app_url(portals, "nas.example.com:8443") == url


def test_app_url_with_an_ipv6_truenas() -> None:
    assert app_url({"Web UI": "http://0.0.0.0:8096/"}, "[fd00::10]:8443") == "http://[fd00::10]:8096/"
