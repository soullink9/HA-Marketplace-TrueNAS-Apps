"""The get_logs action: the latest log lines of an app's containers, as response data."""

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps.const import DOMAIN

from .fake_truenas import Server


def device_id(hass: HomeAssistant, entry: MockConfigEntry, app: str | None) -> str:
    """The device of ``app`` (or of the TrueNAS itself for None)."""
    ident = entry.entry_id if app is None else f"{entry.entry_id}_{app}"
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, ident), entry.entry_id).id


async def get_logs(hass: HomeAssistant, **data: object) -> dict:
    """Run the action and return its response."""
    return await hass.services.async_call(DOMAIN, "get_logs", data, blocking=True, return_response=True)


async def test_get_logs(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.logs[-1] = "\x1b[31mred\x1b[0m\ttabbed\x00" + "x" * 3000 + "\n"
    result = await get_logs(hass, device_id=device_id(hass, loaded, "plex"), lines=3)
    assert result["app"] == "plex"
    main, db = result["containers"]
    assert (main["service"], main["id"], db["service"]) == ("plex", "plex-main-id", "db")
    assert [line["message"][:26] for line in main["lines"]] == [
        "plex-main-id line 248",
        "plex-main-id line 249",
        "plex-main-id red    tabbed",
    ]
    last = main["lines"][-1]["message"]
    assert len(last) == 2000 and last.endswith("…") and last.isprintable()
    assert main["lines"][0]["time"] == "2026-11-28 12:00:00+00:00"
    assert truenas.subscriptions == 0, "a log stream was left subscribed"


async def test_get_logs_of_one_container(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    result = await get_logs(hass, device_id=device_id(hass, loaded, "plex"), container="db")
    assert [c["service"] for c in result["containers"]] == ["db"]
    assert len(result["containers"][0]["lines"]) == 100


@pytest.mark.parametrize(
    ("prepare", "data", "error", "message"),
    [
        (None, {"lines": 0}, ServiceValidationError, "between 1 and 1000"),
        (None, {"lines": 1001}, ServiceValidationError, "between 1 and 1000"),
        (None, {"container": "nope"}, ServiceValidationError, 'no container "nope"'),
        (lambda s: s.apps["plex"].update(state="STOPPED"), {}, ServiceValidationError, "isn't running"),
        (lambda s: s.apps.pop("plex"), {}, ServiceValidationError, "no app named plex"),
        (lambda s: setattr(s, "key", "NEW"), {}, HomeAssistantError, "rejected the API key"),
        (lambda s: setattr(s, "up", False), {}, HomeAssistantError, "Couldn't get the logs of plex"),
        (lambda s: s.broken.add("core.subscribe"), {}, HomeAssistantError, "Internal error"),
    ],
)
async def test_get_logs_errors(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, prepare, data, error, message
) -> None:
    if prepare:
        prepare(truenas)
    with pytest.raises(error, match=message):
        await get_logs(hass, device_id=device_id(hass, loaded, "plex"), **data)


async def test_crashing_app_stream_ends_early(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    """A log stream that TrueNAS ends with an error mid-way fails the action with that error."""
    truenas.apps["plex"]["state"] = "CRASHED"
    real = truenas._events

    def events(name):
        frames = real(name)[:2]
        frames.append(
            {
                "jsonrpc": "2.0",
                "method": "notify_unsubscribed",
                "params": {"collection": name, "error": {"errname": "ENOENT", "reason": "container is gone"}},
            }
        )
        return frames

    truenas._events = events
    with pytest.raises(HomeAssistantError, match="container is gone"):
        await get_logs(hass, device_id=device_id(hass, loaded, "plex"))


async def test_stream_that_ends_cleanly(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    real = truenas._events

    def events(name):
        frames = real(name)[:2]
        frames.append({"jsonrpc": "2.0", "method": "notify_unsubscribed", "params": {"collection": name}})
        return frames

    truenas._events = events
    result = await get_logs(hass, device_id=device_id(hass, loaded, "plex"), container="plex")
    assert len(result["containers"][0]["lines"]) == 2


async def test_odd_container_records_are_skipped(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["plex"]["active_workloads"] = {
        "container_details": [{"id": "abcdef0123456789"}, {"service_name": "x"}, "junk"]
    }
    real = truenas._events

    def events(name):
        frames = real(name)[:1]
        frames.append(
            {
                "jsonrpc": "2.0",
                "method": "collection_update",
                "params": {"msg": "added", "collection": name, "fields": {"data": 5}},
            }
        )
        return frames

    truenas._events = events
    result = await get_logs(hass, device_id=device_id(hass, loaded, "plex"))
    (container,) = result["containers"]
    assert container["service"] == "abcdef012345" and len(container["lines"]) == 1


async def test_get_logs_needs_an_app_device(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    with pytest.raises(ServiceValidationError, match="Choose the device of a TrueNAS app"):
        await get_logs(hass, device_id=device_id(hass, loaded, None))
    with pytest.raises(ServiceValidationError, match="Choose the device of a TrueNAS app"):
        await get_logs(hass, device_id="no-such-device")


async def test_get_logs_needs_a_loaded_entry(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    plex = device_id(hass, loaded, "plex")
    await hass.config_entries.async_unload(loaded.entry_id)
    with pytest.raises(ServiceValidationError, match="Choose the device of a TrueNAS app"):
        await get_logs(hass, device_id=plex)
