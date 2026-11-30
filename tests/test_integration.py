"""Integration tests: the real integration code against a fake TrueNAS on a virtual clock.

Run: ``python3 tests/test_integration.py [days]`` (see CONTRIBUTING.md). Exits non-zero if any check fails.
"""

import asyncio
import collections
import gc
import importlib
import inspect
import logging
import os
import sys
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [
    os.path.join(HERE, "stubs"),
    os.path.dirname(HERE),
    HERE,
]  # stand-ins first, then the repo
sys.dont_write_bytecode = True
logging.disable(logging.CRITICAL)

from fake_truenas import Server, Session, clock, new_app  # noqa: E402
from homeassistant.config_entries import ConfigEntry  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
from homeassistant.helpers.device_registry import DeviceEntry  # noqa: E402
from translations import entity_icon, entity_name, exception_message, platform_of  # noqa: E402

PKG = "custom_components.truenas_apps"
integration = importlib.import_module(PKG)
coordinator_mod = importlib.import_module(f"{PKG}.coordinator")
platforms = [importlib.import_module(f"{PKG}.{n}") for n in ("sensor", "switch", "button", "update")]
config_flow = importlib.import_module(f"{PKG}.config_flow")
api = importlib.import_module(f"{PKG}.api")
services = importlib.import_module(f"{PKG}.services")

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 30
POLLS_PER_DAY = 1440  # one poll a minute
PROPERTIES = (
    "native_value",
    "is_on",
    "installed_version",
    "latest_version",
    "entity_picture",
    "extra_state_attributes",
    "release_url",
    "in_progress",
    "has_update",
)


def reset(seed=1):
    """Fresh clock and fake server."""
    clock.now, clock.limit = 0.0, float("inf")
    return Server(seed)


async def setup(server):
    """Build coordinator + entities like Home Assistant would. Returns (hass, entry, coordinator, entities)."""
    hass = HomeAssistant()
    hass.session = Session(server)
    entry = ConfigEntry(data={"host": "nas", "api_key": server.key, "verify_ssl": False})
    coord = coordinator_mod.TrueNASCoordinator(hass, entry)
    entry.runtime_data = coord
    await coord.async_config_entry_first_refresh()
    entities = []
    for platform in platforms:
        await platform.async_setup_entry(hass, entry, entities.extend)
    for e in entities:
        e.hass = hass
    return hass, entry, coord, entities


def read_all(entities, errors):
    """Read every property of every available entity, counting any that raise."""
    for e in entities:
        try:
            if not e.available:
                continue
        except Exception as ex:
            errors[f"{type(e).__name__}.available:{type(ex).__name__}"] += 1
            continue
        for prop in PROPERTIES:
            if hasattr(type(e), prop):
                try:
                    getattr(e, prop)
                except Exception as ex:
                    errors[f"{type(e).__name__}.{prop}:{type(ex).__name__}"] += 1


async def poll(coord, entities, errors, count=1, hook=None):
    """Advance one minute per poll, refresh, and read all entities."""
    for _ in range(count):
        if coord.auth_failed:
            return
        clock.now += 60
        await coord.async_refresh()
        if coord.data is not None:
            read_all(entities, errors)
        if hook:
            hook()


def entity(entities, cls, app, name=None):
    """Find an entity by class name, app and (for buttons) display name."""
    for e in entities:
        if type(e).__name__ == cls and getattr(e, "_app", None) == app and (name is None or entity_name(e) == name):
            return e
    raise LookupError((cls, app, name))


async def finish(entry, coord, entities):
    """Wait for background jobs, then poll once so entities see the result."""
    await asyncio.gather(*entry.bg, return_exceptions=True)
    await poll(coord, entities, collections.Counter(), 1)


# --------------------------------------------------------------------------------------------------
# Each test returns nothing and asserts. They run in order; a failure is reported and the run continues.
# --------------------------------------------------------------------------------------------------


async def test_healthy_long_run():
    """Months of normal polling: no errors, no leaked sockets/tasks/listeners, memory stays flat."""
    srv = reset()
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    listeners_at_start = len(coord.listeners)
    tracemalloc.start()
    await poll(coord, ents, errors, POLLS_PER_DAY * 2)
    gc.collect()
    base = tracemalloc.get_traced_memory()[0]
    await poll(coord, ents, errors, POLLS_PER_DAY * (DAYS - 2))
    gc.collect()
    growth_kb = (tracemalloc.get_traced_memory()[0] - base) / 1024
    tracemalloc.stop()
    assert not coord.failed and not coord.unexpected, (dict(coord.failed), dict(coord.unexpected))
    assert not errors, dict(errors)
    assert srv.open == 0 and srv.max_open == 1, (srv.open, srv.max_open)
    assert srv.subscriptions == 0, "a usage subscription was left open"
    assert srv.counts["core.subscribe"] == srv.counts["core.unsubscribe"] == 2 * srv.counts["login_ok"]
    assert len(coord.listeners) == listeners_at_start, "listeners piled up"
    assert len(asyncio.all_tasks()) == 1, "background tasks leaked"
    assert srv.counts["login_ok"] >= POLLS_PER_DAY * DAYS  # one short connection per poll
    assert growth_kb < 512, f"memory grew {growth_kb:.0f} KB"


async def test_entities_and_values():
    """Every expected entity exists, with the right values."""
    srv = reset()
    srv.new_version = "25.10.8"
    srv.apps["plex"].update(upgrade_available=True, latest_version="2.0.0", state="STOPPED")
    _, _, coord, ents = await setup(srv)
    await poll(coord, ents, collections.Counter())
    names = collections.Counter(type(e).__name__ for e in ents)
    assert names == {
        "AppStatus": 3,
        "AppCpu": 3,
        "AppMemory": 3,
        "AppNetwork": 6,
        "AppSwitch": 3,
        "AppButton": 6,
        "AppUpdate": 3,
        "PoolUsage": 1,
        "SystemCpu": 1,
        "SystemMemoryUsage": 1,
        "SystemMemoryUsed": 1,
        "ZfsCache": 1,
        "InterfaceRate": 4,
        "SystemUpdate": 1,
    }, names
    assert len({e._attr_unique_id for e in ents}) == len(ents)
    assert entity(ents, "AppStatus", "plex").native_value == "stopped"
    assert entity(ents, "AppSwitch", "plex").is_on is False and entity(ents, "AppSwitch", "sonarr").is_on is True
    upd = entity(ents, "AppUpdate", "plex")
    assert (upd.installed_version, upd.latest_version) == ("1.0.0", "2.0.0")
    assert entity(ents, "AppUpdate", "sonarr").latest_version == "1.0.0"
    assert upd.has_update is True and entity(ents, "AppUpdate", "sonarr").has_update is False
    assert upd.entity_picture.endswith("plex.png")
    pool = [e for e in ents if type(e).__name__ == "PoolUsage"][0]
    assert pool.native_value == 40.0
    system = [e for e in ents if type(e).__name__ == "SystemUpdate"][0]
    assert (system.installed_version, system.latest_version) == ("25.10.7", "25.10.8") and system.has_update is True
    # set-up and unload finish with None (Home Assistant 2026.11); unload raises if a platform won't unload
    hass = coord.hass
    assert await integration.async_unload_entry(hass, coord.config_entry) is None
    assert system.extra_state_attributes == {
        "hostname": "thevault",
        "platform": "Generic",
        "edition": "Community",
        "version_name": "Goldeye",
    }


def by_name(entities, cls, name):
    """Find a TrueNAS-device sensor by class and display name."""
    return next(e for e in entities if type(e).__name__ == cls and entity_name(e) == name)


async def test_usage_sensors():
    """CPU, memory and network per app and for the whole system, from one sample of each event source per poll."""
    srv = reset()
    srv.apps["plex"]["state"] = "STOPPED"
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors)
    assert entity(ents, "AppCpu", "sonarr").native_value == 12.5
    assert entity(ents, "AppMemory", "sonarr").native_value == 256 * 2**20
    assert entity(ents, "AppNetwork", "sonarr", "Network received").native_value == 2148  # summed over networks
    assert entity(ents, "AppNetwork", "sonarr", "Network sent").native_value == 1074
    # a stopped app uses nothing (TrueNAS reports zeros), and is still available
    assert entity(ents, "AppCpu", "plex").native_value == 0 and entity(ents, "AppCpu", "plex").available
    assert entity(ents, "AppNetwork", "plex", "Network received").native_value == 0
    assert by_name(ents, "SystemCpu", "CPU usage").native_value == 23.4
    assert by_name(ents, "SystemMemoryUsage", "Memory usage").native_value == 25.0
    assert by_name(ents, "SystemMemoryUsed", "Memory used").native_value == 8 * 2**30
    assert by_name(ents, "ZfsCache", "ZFS cache").native_value == 12 * 2**30
    assert by_name(ents, "InterfaceRate", "enp1s0 received").native_value == 5000.0
    assert by_name(ents, "InterfaceRate", "enp1s0 sent").native_value == 2500.0
    assert by_name(ents, "InterfaceRate", "enp2s0 sent").native_value == 0
    assert len({e._attr_unique_id for e in ents}) == len(ents)
    # a new app gets its usage sensors after the next poll
    srv.apps["lidarr"] = new_app("lidarr")
    await poll(coord, ents, errors, 2)
    assert entity(ents, "AppMemory", "lidarr").native_value == 256 * 2**20
    assert srv.subscriptions == 0 and not errors and not coord.unexpected


async def test_usage_samples_that_fail():
    """No sample, a failing event source, nonsense or a refused subscription: only the usage sensors go unavailable."""
    usage = ("AppCpu", "AppMemory", "AppNetwork", "SystemCpu", "SystemMemoryUsage", "SystemMemoryUsed", "ZfsCache")
    for mode in ("silent", "error", "garbage", "denied"):
        srv = reset(15)
        _, _, coord, ents = await setup(srv)
        errors = collections.Counter()
        if mode == "denied":
            srv.deny = {"core.subscribe"}
        else:
            srv.stats_mode = mode
        before = clock.now
        await poll(coord, ents, errors, 3)
        assert coord.last_update_success and not coord.unexpected and not errors, (mode, dict(coord.unexpected))
        assert entity(ents, "AppStatus", "plex").available, mode
        stale = [type(e).__name__ for e in ents if type(e).__name__ in usage and e.available]
        assert not stale, (mode, stale)
        interfaces = [e for e in ents if type(e).__name__ == "InterfaceRate"]
        assert all(not e.available for e in interfaces), mode
        assert srv.subscriptions == 0 and srv.open == 0, mode
        # a silent source costs each poll at most STATS_TIMEOUT per sample, well inside the poll's limit
        assert clock.now - before <= 3 * (60 + 2 * 20), (mode, clock.now - before)
        srv.stats_mode, srv.deny = "ok", set()
        await poll(coord, ents, errors)
        assert entity(ents, "AppCpu", "plex").available and interfaces[0].available, mode


async def test_get_logs_action():
    """get_logs returns each container's last lines, cleans them, and refuses what it can't do with a clear error."""
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

    srv = reset(16)
    srv.logs[-1] = "\x1b[32mINFO\x1b[0m\tready\x07\n"
    hass, entry, coord, ents = await setup(srv)
    assert integration.CONFIG_SCHEMA == ("config_entry_only", "truenas_apps")  # UI set-up only
    assert await integration.async_setup(hass, {}) is True  # registered once, when the integration loads
    assert len(hass.services.registered) == 1
    await integration.async_setup_entry(hass, entry)  # setting up an entry doesn't register it again
    assert len(hass.services.registered) == 1
    hass.config_entries.entries["E1"] = entry
    hass.devices = {
        "plex": DeviceEntry({("truenas_apps", "E1_plex")}, "E1"),
        "truenas": DeviceEntry({("truenas_apps", "E1")}, "E1"),
    }

    async def get(**data):
        return await hass.services.async_call(hass, "truenas_apps", "get_logs", data)

    result = await get(device_id="plex", lines=5)
    assert result["app"] == "plex" and [c["service"] for c in result["containers"]] == ["plex", "db"]
    lines = result["containers"][0]["lines"]
    assert len(lines) == 5 and lines[0]["message"] == "plex-main-id line 246", lines
    assert lines[-1] == {"time": "2026-11-28 12:00:00+00:00", "message": "plex-main-id INFO   ready"}, lines[-1]
    assert len((await get(device_id="plex"))["containers"][1]["lines"]) == 100  # the default
    assert len((await get(device_id="plex", lines=1000))["containers"][0]["lines"]) == 250  # all there is
    only_db = await get(device_id="plex", container="db", lines=2)
    assert [c["id"] for c in only_db["containers"]] == ["plex-db-id"]

    async def refused(error, **data):
        try:
            await get(**data)
        except error as ex:
            return str(ex)
        raise AssertionError(f"{data} was not refused")

    assert "between 1 and 1000" in await refused(ServiceValidationError, device_id="plex", lines=0)
    assert "TrueNAS app" in await refused(ServiceValidationError, device_id="truenas")
    assert "TrueNAS app" in await refused(ServiceValidationError, device_id="nope")
    assert "no container" in await refused(ServiceValidationError, device_id="plex", container="redis")
    srv.apps["plex"]["state"] = "STOPPED"
    assert "isn't running" in await refused(ServiceValidationError, device_id="plex")
    srv.apps["plex"]["state"] = "CRASHED"  # TrueNAS keeps a crashed app's logs: that's when they matter most
    assert (await get(device_id="plex", lines=1))["containers"][0]["lines"]
    srv.up = False
    assert "Couldn't get the logs of plex" in await refused(HomeAssistantError, device_id="plex")
    assert srv.subscriptions == 0 and srv.open == 0


async def test_system_update_never_installs():
    """The TrueNAS update entity refuses to install and starts no job."""
    srv = reset()
    _, _, coord, ents = await setup(srv)
    system = [e for e in ents if type(e).__name__ == "SystemUpdate"][0]
    try:
        await system.async_install(None, False)
    except Exception as ex:
        assert type(ex).__name__ == "HomeAssistantError"
    else:
        raise AssertionError("install was allowed")
    assert srv.counts["jobs_started"] == 0


async def test_flaky_network():
    """2% connect failures, 1% mid-reply closes, 0.2% RPC errors: all handled, nothing leaks."""
    srv = reset(2)
    srv.p_conn_fail, srv.p_close, srv.p_error = 0.02, 0.01, 0.002
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors, POLLS_PER_DAY * min(DAYS, 30))
    assert not coord.unexpected, dict(coord.unexpected)
    assert coord.failed, "expected some handled failures"
    assert srv.open == 0 and not errors, (srv.open, dict(errors))


async def test_revoked_key_asks_for_reauth_and_stops():
    """A rejected key triggers re-authentication and stops hammering TrueNAS."""
    srv = reset(3)
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors, POLLS_PER_DAY)
    srv.key = "ROTATED"
    before = srv.counts["connect"]
    await poll(coord, ents, errors, POLLS_PER_DAY * 5)
    assert coord.auth_failed
    assert srv.counts["connect"] - before == 1, "kept retrying with a rejected key"
    assert srv.counts["login_fail"] == 1


async def test_apps_and_pools_come_and_go():
    """Removed things become unavailable, can be deleted, and come back; live devices can't be deleted."""
    srv = reset(4)
    hass, entry, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors, 5)
    start = len(ents)
    del srv.apps["radarr"]
    await poll(coord, ents, errors, 3)
    gone = [e for e in ents if getattr(e, "_app", None) == "radarr"]
    assert gone and all(not e.available for e in gone)
    ident = lambda suffix: DeviceEntry({("truenas_apps", f"E1{suffix}")})  # noqa: E731
    remove = integration.async_remove_config_entry_device
    assert await remove(hass, entry, ident("_radarr")) is True
    assert hass.config_entries.reloads == ["E1"]
    assert await remove(hass, entry, ident("_plex")) is False
    assert await remove(hass, entry, ident("")) is False
    srv.apps["radarr"] = new_app("radarr", version="2.0")
    await poll(coord, ents, errors, 3)
    assert all(e.available for e in gone)
    srv.pools["fast"] = {"name": "fast", "size": 10**12, "allocated": 10**11, "free": 9 * 10**11}
    await poll(coord, ents, errors, 2)
    assert len(ents) == start + 1, "new pool should get one sensor"
    del srv.pools["tank"]
    await poll(coord, ents, errors, 2)
    assert not [e for e in ents if getattr(e, "_pool", None) == "tank"][0].available

    class Unloaded:
        entry_id = "E1"

    assert await remove(hass, Unloaded(), ident("_radarr")) is False
    assert not errors and not coord.unexpected


async def test_restart_pressed_repeatedly():
    """Pressing Restart three times runs once; the extra presses are refused with a message."""
    srv = reset(5)
    _, entry, coord, ents = await setup(srv)
    button = entity(ents, "AppButton", "plex", "Restart")
    refused = 0
    for _ in range(3):
        try:
            await button.async_press()
        except Exception:
            refused += 1
    await finish(entry, coord, ents)
    assert refused == 2 and len(entry.bg) == 1
    assert (srv.counts["app.stop"], srv.counts["app.start"]) == (1, 1)
    assert srv.apps["plex"]["state"] == "RUNNING" and coord.busy == set()


async def test_stuck_job_gives_up():
    """A job that never finishes is abandoned after JOB_TIMEOUT and the app is released."""
    srv = reset(6)
    srv.job_mode = "stuck"
    _, entry, coord, ents = await setup(srv)
    clock.limit = 86400
    old = coordinator_mod.JOB_TIMEOUT
    coordinator_mod.JOB_TIMEOUT = 0.3  # virtual-clock seconds
    try:
        coord.app_action("plex", "start")
        await asyncio.wait_for(asyncio.gather(*entry.bg, return_exceptions=True), 30)
    finally:
        coordinator_mod.JOB_TIMEOUT = old
    assert coord.busy == set() and srv.open == 0
    assert "plex" in " ".join(coord.hass.notifications.values()), "no notification for the abandoned job"


async def test_pruned_job_counts_as_done():
    """If TrueNAS already forgot the job when we look, treat it as finished instead of crashing."""
    srv = reset(7)
    srv.job_mode = "pruned"
    _, entry, coord, ents = await setup(srv)
    coord.app_action("plex", "stop")
    await asyncio.gather(*entry.bg, return_exceptions=True)
    assert not entry.bg_errors and coord.busy == set()


async def test_restart_of_stopped_app_only_starts():
    """Restart on a stopped app skips the stop (which TrueNAS would reject)."""
    srv = reset(8)
    srv.job_mode = "fail_if_stopped"
    srv.apps["plex"]["state"] = "STOPPED"
    _, entry, coord, ents = await setup(srv)
    await entity(ents, "AppButton", "plex", "Restart").async_press()
    await asyncio.gather(*entry.bg, return_exceptions=True)
    assert srv.counts["app.stop"] == 0 and srv.counts["app.start"] == 1
    assert not entry.bg_errors


async def test_api_drift():
    """Missing or null fields after a TrueNAS upgrade never raise out of the coordinator or an entity."""

    def drop(method, key):
        return lambda m, r: [{k: v for k, v in a.items() if k != key} for a in r] if m == method else r

    def replace(method, **kw):
        return lambda m, r: [dict(a, **kw) for a in r] if m == method else r

    cases = {
        "app missing state": drop("app.query", "state"),
        "app version null": replace("app.query", version=None),
        "app metadata null": replace("app.query", metadata=None),
        "update flagged but no latest_version": replace("app.query", upgrade_available=True, latest_version=None),
        "pool size 0": replace("pool.query", size=0),
        "pool missing allocated": drop("pool.query", "allocated"),
        "update.status error": lambda m, r: {"code": "ERROR", "status": None} if m == "update.status" else r,
        "sys_info null": lambda m, r: None if m == "webui.main.dashboard.sys_info" else r,
        "sys_info missing hostname": lambda m, r: (
            {k: v for k, v in r.items() if k != "hostname"} if m == "webui.main.dashboard.sys_info" else r
        ),
    }
    for name, fn in cases.items():
        srv = reset(9)
        _, _, coord, ents = await setup(srv)
        errors = collections.Counter()
        srv.drift = fn
        await poll(coord, ents, errors, 3)
        assert not coord.unexpected and not errors, (name, dict(coord.unexpected), dict(errors))


async def test_restricted_api_key():
    """A key that can't read the optional methods still works; only those entities go unavailable."""
    srv = reset(9)
    srv.deny = {"update.status", "webui.main.dashboard.sys_info", "truenas.is_ix_hardware"}
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors, 3)
    system = [e for e in ents if type(e).__name__ == "SystemUpdate"][0]
    assert not system.available and system.extra_state_attributes == {}
    assert entity(ents, "AppStatus", "plex").available and not errors and not coord.unexpected


async def test_odd_frames():
    """Push notifications, bad JSON and dropped sockets mid-reply are survived."""
    for knob in ("p_notify", "p_badjson", "p_close"):
        srv = reset(10)
        setattr(srv, knob, 0.01)
        _, _, coord, ents = await setup(srv)
        await poll(coord, ents, collections.Counter(), POLLS_PER_DAY * 3)
        assert not coord.unexpected, (knob, dict(coord.unexpected))
        assert srv.open == 0


async def test_outage_and_recovery():
    """A six-hour outage marks everything unavailable; the first poll after it recovers."""
    srv = reset(11)
    _, _, coord, ents = await setup(srv)
    errors = collections.Counter()
    await poll(coord, ents, errors, 100)
    srv.up = False
    await poll(coord, ents, errors, 360)
    assert not coord.last_update_success and not entity(ents, "AppStatus", "plex").available
    srv.up = True
    await poll(coord, ents, errors, 1)
    assert coord.last_update_success and entity(ents, "AppStatus", "plex").available
    assert not coord.unexpected and srv.open == 0


async def test_connect_hang_is_capped():
    """A TrueNAS that accepts connections but never answers can't block a poll beyond POLL_TIMEOUT."""
    srv = reset(12)
    _, _, coord, _ = await setup(srv)
    srv.hang_connect = srv.hang_forever = True
    old = coordinator_mod.POLL_TIMEOUT
    coordinator_mod.POLL_TIMEOUT = 0.05
    start = time.time()
    try:
        await coord.async_refresh()
    finally:
        coordinator_mod.POLL_TIMEOUT = old
    assert time.time() - start < 5 and not coord.last_update_success and not coord.unexpected


async def test_install_button():
    """Install runs once, shows progress, reports failures, and is refused while busy."""

    def arm(s):
        s.apps["plex"].update(version="1.0.0", latest_version="2.0.0", upgrade_available=True, state="RUNNING")

    # happy path, with a double press
    srv = reset(20)
    arm(srv)
    hass, entry, coord, ents = await setup(srv)
    upd = entity(ents, "AppUpdate", "plex")
    await upd.async_install(None, False)
    assert upd.in_progress
    try:
        await upd.async_install(None, False)
    except Exception as ex:
        assert type(ex).__name__ == "HomeAssistantError"
    else:
        raise AssertionError("second press was accepted")
    await finish(entry, coord, ents)
    assert srv.counts["app.upgrade"] == 1
    assert srv.apps["plex"]["version"] == "2.0.0" and not upd.in_progress and not hass.notifications

    # the job fails on TrueNAS: the user gets a persistent notification
    srv = reset(21)
    arm(srv)
    srv.job_mode = "fail"
    hass, entry, coord, ents = await setup(srv)
    await entity(ents, "AppUpdate", "plex").async_install(None, False)
    await finish(entry, coord, ents)
    assert "plex" in " ".join(hass.notifications.values())

    # pressed while a restart runs: refused
    srv = reset(22)
    arm(srv)
    hass, entry, coord, ents = await setup(srv)
    coord.app_action("plex", "stop", "start")
    try:
        await entity(ents, "AppUpdate", "plex").async_install(None, False)
    except Exception as ex:
        assert type(ex).__name__ == "HomeAssistantError"
    else:
        raise AssertionError("install overlapped a restart")
    await finish(entry, coord, ents)

    # 60 presses on a flaky setup: every press ends in an upgrade or a visible notification, never silence
    srv = reset(24)
    srv.p_conn_fail, srv.p_close, srv.p_job_fail = 0.10, 0.03, 0.10
    hass, entry, coord, ents = await setup(srv)
    upd = entity(ents, "AppUpdate", "plex")
    for _ in range(60):
        srv.up = True
        arm(srv)
        hass.notifications.clear()
        entry.bg.clear()
        try:
            await upd.async_install(None, False)
        except Exception:
            pass  # refused before it started: Home Assistant shows the error itself
        await asyncio.gather(*entry.bg, return_exceptions=True)
        clock.now += 60
        srv.settle()
        if srv.apps["plex"]["version"] != "2.0.0" and entry.bg:
            assert hass.notifications, "an install failed silently"


async def test_optional_only_hides_permission_errors():
    """A refused optional method stays quiet; any other error is logged as a warning once, not passed off as one."""
    srv = reset(13)
    srv.broken = {"update.status"}
    _, _, coord, ents = await setup(srv)
    api._failing.clear()
    logger = logging.getLogger(api.__name__)
    records = []
    handler = logging.Handler()
    handler.emit = records.append
    logging.disable(logging.NOTSET)
    logger.addHandler(handler)
    try:
        await poll(coord, ents, collections.Counter(), 3)
        warnings = [r for r in records if r.levelno == logging.WARNING]
        assert len(warnings) == 1 and "update.status" in warnings[0].getMessage(), [r.getMessage() for r in records]
        assert coord.last_update_success and entity(ents, "AppStatus", "plex").available
        system = [e for e in ents if type(e).__name__ == "SystemUpdate"][0]
        assert not system.available
        srv.broken = set()
        await poll(coord, ents, collections.Counter(), 1)
        assert system.available and "update.status" not in api._failing
        records.clear()
        srv.deny = {"update.status"}
        await poll(coord, ents, collections.Counter(), 3)
        assert not [r for r in records if r.levelno >= logging.WARNING], "a permission refusal was logged"
    finally:
        logger.removeHandler(handler)
        logging.disable(logging.CRITICAL)


async def test_job_record_must_match():
    """A core.get_jobs answer about some other job is an error, never taken as our job finishing."""
    srv = reset(14)
    srv.job_mode = "wrong_job"
    hass, entry, coord, ents = await setup(srv)
    coord.app_action("plex", "stop")
    await asyncio.gather(*entry.bg, return_exceptions=True)
    assert not entry.bg_errors and coord.busy == set()
    assert "didn't return job" in " ".join(hass.notifications.values()), hass.notifications


async def test_notification_text_is_cleaned():
    """Control characters in TrueNAS's error text don't reach the notification, and long text is capped."""
    srv = reset(15)
    srv.job_mode = "fail"
    hass, entry, coord, ents = await setup(srv)
    srv.handle_orig = srv.handle

    def handle(ws, msg):
        reply = srv.handle_orig(ws, msg)
        if msg["method"] == "core.get_jobs" and reply.get("result"):
            reply["result"][0]["error"] = "bad\x1b[31m\r\nthing\u202e" + "x" * 2000
        return reply

    srv.handle = handle
    coord.app_action("plex", "start")
    await asyncio.gather(*entry.bg, return_exceptions=True)
    (text,) = hass.notifications.values()
    assert text.isprintable() and "bad [31m thing" in text and len(text) <= 500, text
    assert api.clean_text("a\tb\n\x00c") == "a b c"


def test_host_validation():
    """Only a hostname or IP with an optional valid port gets through, in the form the URL needs."""
    good = {
        "truenas": "truenas",
        " nas.local ": "nas.local",
        "nas.example.com:8443": "nas.example.com:8443",
        "192.168.1.10": "192.168.1.10",
        "192.168.1.10:443": "192.168.1.10:443",
        "fd00::10": "[fd00::10]",
        "[fd00::10]": "[fd00::10]",
        "[fd00::10]:8443": "[fd00::10]:8443",
        "my-nas-01.lan": "my-nas-01.lan",
    }
    for value, want in good.items():
        assert config_flow.valid_host(value) == want, (value, config_flow.valid_host(value))
    bad = [
        "",
        "...",
        "nas..local",
        ".nas",
        "nas.",
        "-nas",
        "nas-",
        "na_s",
        "a" * 64,
        ("a." * 127) + "a",
        ":0",
        ":443",
        "nas:",
        "nas:0",
        "nas:99999",
        "nas:+80",
        "nas:٣",
        "nas:80:80",
        "[]",
        "[nas]",
        "[fd00::10",
        "[fd00::10]x",
        "[fd00::10]:",
        "fe80::1%eth0",
        "[fe80::1%eth0]",
        "999.1.1.1",
        "1.2.3",
        "https://nas",
        "nas/api",
        "user@nas",
        "nas?x",
        "nas#x",
        "nas local",
        "nas\nx",
        "::1::2",
    ]
    for value in bad:
        assert config_flow.valid_host(value) is None, (value, config_flow.valid_host(value))


async def test_config_flow():
    """Verification is on by default, a certificate failure says how to opt out, and the key is never pre-filled."""
    srv = reset(16)
    srv.self_signed = True
    hass = HomeAssistant()
    hass.session = Session(srv)
    flow = config_flow.TrueNASConfigFlow()
    flow.hass = hass
    for schema in (config_flow.SCHEMA, config_flow.RECONFIGURE_SCHEMA):
        defaults = {str(k): k.default for k in schema.schema}
        assert defaults["verify_ssl"] is True, "certificate verification must be on by default"
    assert type(next(k for k in config_flow.RECONFIGURE_SCHEMA.schema if k == "api_key")).__name__ == "Optional"
    form = await flow.async_step_user(None)
    assert form["type"] == "form" and form["suggested"] is None

    # verification on against a self-signed TrueNAS: a certificate error, not "cannot connect"
    typed = {"host": "nas", "api_key": srv.key, "verify_ssl": True}
    form = await flow.async_step_user(typed)
    assert form["errors"] == {"base": "cert_failed"}, form
    assert "api_key" not in form["suggested"], "the typed key was sent back to the form"
    # bad host: refused before any connection
    before = srv.counts["connect"]
    form = await flow.async_step_user(dict(typed, host="nas/evil"))
    assert form["errors"] == {"host": "invalid_host"} and srv.counts["connect"] == before
    # opting out works, and the host is stored normalised
    done = await flow.async_step_user({"host": " fd00::10 ", "api_key": srv.key, "verify_ssl": False})
    assert done["type"] == "create_entry" and done["data"]["host"] == "[fd00::10]", done
    assert srv.last_url == "wss://[fd00::10]/api/current"

    # reconfigure: the saved key isn't pre-filled, and a blank key keeps it
    entry = ConfigEntry(data=done["data"])
    flow.entry = entry
    form = await flow.async_step_reconfigure(None)
    assert form["suggested"] == {"host": "[fd00::10]", "verify_ssl": False}, form
    result = await flow.async_step_reconfigure({"host": "nas.local", "verify_ssl": False})
    assert result["type"] == "abort" and entry.data == {"host": "nas.local", "api_key": srv.key, "verify_ssl": False}
    # reauth: a wrong key is refused and not echoed back
    form = await flow.async_step_reauth_confirm({"host": "nas.local", "api_key": "WRONG", "verify_ssl": False})
    assert form["errors"] == {"base": "invalid_auth"} and "api_key" not in form["suggested"]


async def test_names_icons_and_translations():
    """Every entity's name and icon come from translations, the English names never change, and no text has a URL."""
    import json
    import re

    srv = reset()
    _, _, _, ents = await setup(srv)
    # Renaming one of these renames every user's entities, so changing this list is a breaking change.
    expected = {
        "AppStatus": {"Status"},
        "AppCpu": {"CPU usage"},
        "AppMemory": {"Memory usage"},
        "AppNetwork": {"Network received", "Network sent"},
        "AppSwitch": {None},
        "AppButton": {"Restart", "Force recreate"},
        "AppUpdate": {None},
        "PoolUsage": {"tank usage"},
        "SystemCpu": {"CPU usage"},
        "SystemMemoryUsage": {"Memory usage"},
        "SystemMemoryUsed": {"Memory used"},
        "ZfsCache": {"ZFS cache"},
        "InterfaceRate": {"enp1s0 received", "enp1s0 sent", "enp2s0 received", "enp2s0 sent"},
        "SystemUpdate": {None},
    }
    found = collections.defaultdict(set)
    for e in ents:
        found[type(e).__name__].add(entity_name(e))
        assert entity_icon(e).startswith("mdi:"), (type(e).__name__, platform_of(e))
    assert dict(found) == expected, dict(found)

    root = os.path.dirname(HERE)
    integration_dir = os.path.join(root, "custom_components", "truenas_apps")
    with open(os.path.join(integration_dir, "translations", "en.json")) as file:
        en = json.load(file)

    def strings(node, path=""):
        """Every text in the translations, with where it is."""
        if isinstance(node, dict):
            for key, value in node.items():
                yield from strings(value, f"{path}.{key}")
        else:
            yield path, node

    for where, text in strings(en):
        assert not re.search(r"https?://|www\.", text), f"hassfest refuses URLs in translations: {where}"
    for step, form in en["config"]["step"].items():
        assert set(form["data"]) == set(form["data_description"]), f"{step}: every field needs a data_description"
    # Every translation_key the code raises an error with has its message.
    from pathlib import Path

    code = "".join(path.read_text() for path in Path(integration_dir).glob("*.py"))
    used = set(re.findall(r'translation_key="(\w+)"', code)) | set(re.findall(r'_error\(\w+, "(\w+)"', code))
    assert used and used <= set(en["exceptions"]), used - set(en["exceptions"])
    assert exception_message("action_running", {"app": "plex"}) == "plex: another action is still running."


async def test_diagnostics():
    """The diagnostics download holds the last poll's data, with every key in TO_REDACT taken out."""
    diagnostics = importlib.import_module(f"{PKG}.diagnostics")
    srv = reset()
    srv.apps["plex"].update(notes="admin password: hunter2", portals={"Web UI": "http://10.0.0.5:32400/"})
    hass, entry, coord, _ = await setup(srv)
    result = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
    assert result["data"]["apps"]["plex"]["state"] == "RUNNING" and result["last_poll_succeeded"] is True
    text = repr(result)
    for secret in (srv.key, "hunter2", "10.0.0.5", "thevault"):
        assert secret not in text, f"{secret} survived redaction"

    def keys(node):
        """Every (key, value) pair at any depth."""
        if isinstance(node, dict):
            for key, value in node.items():
                yield key, value
                yield from keys(value)
        elif isinstance(node, list):
            for item in node:
                yield from keys(item)

    for key, value in keys(result):
        if key in diagnostics.TO_REDACT:
            assert value == "**REDACTED**", key


async def test_malformed_records_are_skipped():
    """A broken app or pool record, an odd name or a NaN never fails the poll; only that record is left out."""
    srv = reset()
    hass, entry, coord, ents = await setup(srv)
    errors = collections.Counter()
    srv.apps["bad name/../x"] = new_app("bad name/../x")
    srv.apps["noname"] = new_app("x") | {"name": 42}  # a name that is not text
    srv.pools["tank"]["size"] = float("nan")
    await poll(coord, ents, errors)
    assert coord.last_update_success and not coord.unexpected, dict(coord.unexpected)
    assert set(coord.data["apps"]) == {"plex", "sonarr", "radarr"}, set(coord.data["apps"])
    assert [e for e in ents if type(e).__name__ == "PoolUsage"][0].native_value is None
    srv.apps["plex"]["state"] = 5  # a state that isn't text reads as unknown
    await poll(coord, ents, errors)
    assert entity(ents, "AppStatus", "plex").native_value is None and not errors, dict(errors)


async def test_device_and_entity_id_hook():
    """The TrueNAS device links to its web UI, and a renamed entity ID is handled in place (Home Assistant 2026.11)."""
    srv = reset()
    _, _, _, ents = await setup(srv)
    system = [e for e in ents if type(e).__name__ == "SystemUpdate"][0]
    assert system._attr_device_info.configuration_url == "https://nas"
    status = entity(ents, "AppStatus", "plex")
    status.async_entity_id_changed("sensor.old_name")
    assert status.entity_id_changes == 1, "async_entity_id_changed must call super()"


async def main():
    # inspect, not asyncio: asyncio.iscoroutinefunction is deprecated in Python 3.14, and the warning it raises is
    # recorded in this module's globals (__warningregistry__) while they're being read. A copy of the globals keeps
    # any such change from breaking the loop.
    tests = [(n, f) for n, f in list(globals().items()) if n.startswith("test_") and inspect.isfunction(f)]
    failed = []
    for name, fn in tests:
        started = time.time()
        try:
            if inspect.iscoroutine(result := fn()):
                await result
            print(f"PASS {name} ({time.time() - started:.1f}s)")
        except AssertionError as ex:
            failed.append(name)
            print(f"FAIL {name}: {ex!r}")
        except Exception as ex:
            failed.append(name)
            print(f"ERROR {name}: {type(ex).__name__}: {ex}")
    print(f"\n{len(tests) - len(failed)}/{len(tests)} passed ({DAYS} simulated days)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
