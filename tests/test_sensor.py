"""Sensors: each app's status and usage, pool usage, and TrueNAS's own CPU, memory and network."""

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_truenas import Server
from .helpers import poll


def state(hass: HomeAssistant, entity_id: str) -> str:
    """An entity's state (fails clearly if the entity doesn't exist)."""
    found = hass.states.get(entity_id)
    assert found is not None, f"{entity_id} doesn't exist"
    return found.state


async def test_app_sensors(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    status = hass.states.get("sensor.plex_status")
    assert status.state == "running"
    assert status.attributes["device_class"] == "enum"
    assert status.attributes["options"] == ["running", "deploying", "stopping", "stopped", "crashed"]
    assert state(hass, "sensor.plex_cpu_usage") == "12.5"
    memory = hass.states.get("sensor.plex_memory_usage")
    assert memory.state == "256.0" and memory.attributes["unit_of_measurement"] == "MiB"


async def test_app_network_sensors_are_off_by_default(
    hass: HomeAssistant, loaded: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    entity_id = "sensor.plex_network_received"
    assert hass.states.get(entity_id) is None
    assert entity_registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    for name in ("received", "sent"):
        entity_registry.async_update_entity(f"sensor.plex_network_{name}", disabled_by=None)
    await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    # 2048 + 100 bytes/s received, 1024 + 50 sent, shown in KiB/s
    assert float(state(hass, "sensor.plex_network_received")) == pytest.approx(2.1, abs=0.01)
    assert float(state(hass, "sensor.plex_network_sent")) == pytest.approx(1.05, abs=0.01)


async def test_stopped_app_reads_zero(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["plex"]["state"] = "STOPPED"
    await poll(hass)
    assert state(hass, "sensor.plex_status") == "stopped"
    assert state(hass, "sensor.plex_cpu_usage") == "0.0"


@pytest.mark.parametrize("value", ["SOMETHING_NEW", 5, None])
async def test_unexpected_app_state_is_unknown(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, value: object
) -> None:
    truenas.apps["plex"]["state"] = value
    await poll(hass)
    assert state(hass, "sensor.plex_status") == STATE_UNKNOWN


async def test_system_sensors(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    assert state(hass, "sensor.truenas_tank_usage") == "40.0"
    assert state(hass, "sensor.truenas_cpu_usage") == "23.4"
    assert state(hass, "sensor.truenas_memory_usage") == "25.0"
    assert float(state(hass, "sensor.truenas_memory_used")) == pytest.approx(8.0)
    assert float(state(hass, "sensor.truenas_zfs_cache")) == pytest.approx(12.0)
    assert float(state(hass, "sensor.truenas_enp1s0_received")) == pytest.approx(5000 / 1024, abs=0.01)
    assert state(hass, "sensor.truenas_enp2s0_sent") == "0.0"


@pytest.mark.parametrize("mode", ["silent", "error", "garbage"])
async def test_missing_usage_samples(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, mode: str) -> None:
    truenas.stats_mode = mode
    await poll(hass)
    for entity_id in ("sensor.plex_cpu_usage", "sensor.truenas_cpu_usage", "sensor.truenas_zfs_cache"):
        assert state(hass, entity_id) == STATE_UNAVAILABLE, entity_id
    assert state(hass, "sensor.truenas_enp1s0_received") == STATE_UNAVAILABLE
    assert state(hass, "sensor.plex_status") == "running", "usage trouble must not affect the apps"
    truenas.stats_mode = "ok"
    await poll(hass)
    assert state(hass, "sensor.plex_cpu_usage") == "12.5"
    assert state(hass, "sensor.truenas_enp1s0_received") != STATE_UNAVAILABLE


async def test_key_without_reporting_role(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.deny = {"core.subscribe"}
    await poll(hass)
    assert state(hass, "sensor.truenas_cpu_usage") == STATE_UNAVAILABLE
    assert state(hass, "sensor.plex_status") == "running"


async def test_bad_numbers_read_as_unknown(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.pools["tank"]["size"] = float("nan")
    real = truenas._events

    def events(name):
        frames = real(name)
        fields = frames[0]["params"]["fields"]
        if name == "app.stats":
            fields[0].update(cpu_usage=True, memory="lots", networks="none")
        else:
            fields["cpu"] = {"cpu": "busy"}
            fields["memory"] = {"physical_memory_total": 0}
            fields["interfaces"]["enp1s0"]["received_bytes_rate"] = float("inf")
        return frames

    truenas._events = events
    await poll(hass)
    for entity_id in (
        "sensor.truenas_tank_usage",
        "sensor.plex_cpu_usage",
        "sensor.plex_memory_usage",
        "sensor.truenas_cpu_usage",
        "sensor.truenas_memory_usage",
        "sensor.truenas_memory_used",
        "sensor.truenas_enp1s0_received",
    ):
        assert state(hass, entity_id) == STATE_UNKNOWN, entity_id


async def test_app_network_with_odd_networks(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, entity_registry: er.EntityRegistry
) -> None:
    entity_registry.async_update_entity("sensor.plex_network_received", disabled_by=None)
    await hass.config_entries.async_reload(loaded.entry_id)
    await hass.async_block_till_done()
    real = truenas._events

    def events(name):
        frames = real(name)
        if name == "app.stats":
            plex = frames[0]["params"]["fields"][0]
            plex["networks"] = [{"rx_bytes": 10}, "junk", {"rx_bytes": None}]
            frames[0]["params"]["fields"][1]["networks"] = None
        return frames

    truenas._events = events
    await poll(hass)
    assert float(state(hass, "sensor.plex_network_received")) == pytest.approx(10 / 1024, abs=0.01)
    truenas.apps["plex"]["state"] = "STOPPED"  # the fake then reports no networks; make that "none" instead
    truenas._events = lambda name: [
        dict(f, params=dict(f["params"], fields=[dict(r, networks=None) for r in f["params"]["fields"]]))
        if name == "app.stats"
        else f
        for f in real(name)
    ]
    await poll(hass)
    assert state(hass, "sensor.plex_network_received") == STATE_UNKNOWN


async def test_interface_list_must_be_a_dict(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    real = truenas._events

    def events(name):
        frames = real(name)
        if name == "reporting.realtime":
            frames[0]["params"]["fields"]["interfaces"] = ["enp1s0"]
        return frames

    truenas._events = events
    await poll(hass)
    assert state(hass, "sensor.truenas_enp1s0_received") == STATE_UNAVAILABLE
    assert state(hass, "sensor.truenas_cpu_usage") == "23.4"
