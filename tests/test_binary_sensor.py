"""Binary sensors: each pool's health."""

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps.const import DOMAIN

from .fake_truenas import Server
from .helpers import poll

HEALTH = "binary_sensor.truenas_tank_health"


async def test_pool_health(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    health = hass.states.get(HEALTH)
    assert health.state == "off" and health.attributes["device_class"] == "problem"
    assert health.attributes["status"] == "ONLINE" and health.attributes["detail"] is None
    truenas.pools["tank"].update(status="DEGRADED", healthy=False, status_detail="One or more\ndevices are gone.")
    await poll(hass)
    health = hass.states.get(HEALTH)
    assert health.state == "on" and health.attributes["status"] == "DEGRADED"
    assert health.attributes["detail"] == "One or more devices are gone."


async def test_online_pool_with_errors_is_a_problem(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.pools["tank"].update(healthy=False)
    await poll(hass)
    assert hass.states.get(HEALTH).state == "on"


async def test_minor_warning_is_not_a_problem(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.pools["tank"].update(warning=True, status_detail="Some supported features are not enabled.")
    await poll(hass)
    assert hass.states.get(HEALTH).state == "off"


@pytest.mark.parametrize("value", [None, "yes", 1])
async def test_odd_health_is_unknown(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, value: object
) -> None:
    truenas.pools["tank"].update(healthy=value, status=5)
    await poll(hass)
    assert hass.states.get(HEALTH).state == STATE_UNKNOWN
    assert hass.states.get(HEALTH).attributes["status"] is None


async def test_unavailable_with_truenas_and_removed_with_the_pool(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, entity_registry: er.EntityRegistry
) -> None:
    truenas.up = False
    await poll(hass)
    assert hass.states.get(HEALTH).state == STATE_UNAVAILABLE
    truenas.up = True
    truenas.pools.clear()
    await poll(hass)
    assert hass.states.get(HEALTH) is None
    assert entity_registry.async_get_entity_id("binary_sensor", DOMAIN, f"{loaded.entry_id}_pool_tank") is None
