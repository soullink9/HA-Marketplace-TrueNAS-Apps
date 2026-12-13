"""Polling: failures and recovery, malformed and hostile replies, odd websocket frames, and the API layer."""

import logging
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps import api, coordinator

from .fake_truenas import Server, new_app
from .helpers import poll


async def test_outage_and_recovery(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, caplog: pytest.LogCaptureFixture
) -> None:
    truenas.up = False
    await poll(hass, 5)
    assert hass.states.get("switch.plex").state == STATE_UNAVAILABLE
    assert hass.states.get("sensor.truenas_tank_usage").state == STATE_UNAVAILABLE
    # logged once when it goes down, not once per poll
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1 and "Couldn't read TrueNAS" in errors[0].getMessage()
    truenas.up = True
    await poll(hass)
    assert hass.states.get("switch.plex").state == "on"
    assert "recovered" in caplog.text


async def test_revoked_key_stops_polling_and_asks_for_a_new_one(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.key = "NEW"
    await poll(hass)
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]
    logins = truenas.counts["login_fail"]
    await poll(hass, 5)
    assert truenas.counts["login_fail"] == logins, "kept logging in with a rejected key"


@pytest.mark.parametrize("knob", ["p_notify", "p_badjson", "p_close", "p_error", "p_conn_fail"])
async def test_flaky_connection_is_survived(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, knob: str
) -> None:
    setattr(truenas, knob, 0.2)
    await poll(hass, 30)
    setattr(truenas, knob, 0.0)
    await poll(hass)
    assert hass.states.get("switch.plex").state == "on"
    assert truenas.open == 0 and truenas.subscriptions == 0


async def test_hung_truenas_is_capped(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.hang_connect = True
    with patch.object(coordinator, "POLL_TIMEOUT", 0.05):
        await poll(hass)
    assert hass.states.get("switch.plex").state == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    "drift",
    [
        lambda m, r: None if m == "app.query" else r,
        lambda m, r: {"apps": r} if m == "pool.query" else r,
    ],
)
async def test_reply_without_lists_fails_the_poll(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, drift
) -> None:
    truenas.drift = drift
    await poll(hass)
    assert hass.states.get("switch.plex").state == STATE_UNAVAILABLE


def drop(method, key):
    return lambda m, r: [{k: v for k, v in a.items() if k != key} for a in r] if m == method else r


def replace(method, **values):
    return lambda m, r: [dict(a, **values) for a in r] if m == method else r


@pytest.mark.parametrize(
    "drift",
    [
        drop("app.query", "state"),
        replace("app.query", version=None),
        replace("app.query", version=7, latest_version=[1]),
        replace("app.query", metadata=None),
        replace("app.query", metadata={"icon": 5}),
        replace("app.query", upgrade_available=True, latest_version=None),
        replace("pool.query", size=0),
        drop("pool.query", "allocated"),
        lambda m, r: {"code": "ERROR", "status": None} if m == "update.status" else r,
        lambda m, r: {"status": {"new_version": "soon"}} if m == "update.status" else r,
        lambda m, r: "yes" if m == "update.status" else r,
        lambda m, r: None if m == "webui.main.dashboard.sys_info" else r,
        lambda m, r: 3 if m in ("system.version_short", "truenas.is_ix_hardware", "system.host_id") else r,
        lambda m, r: "not-an-id" if m == "system.host_id" else r,
    ],
)
async def test_api_drift_never_breaks_anything(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, drift, caplog: pytest.LogCaptureFixture
) -> None:
    truenas.drift = drift
    await poll(hass, 2)
    assert hass.states.get("sensor.plex_status").state != STATE_UNAVAILABLE
    assert "Traceback" not in caplog.text and "Error" not in caplog.text


async def test_malformed_records_are_skipped(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["bad name/../x"] = new_app("bad name/../x")
    truenas.apps["noname"] = new_app("x") | {"name": 42}
    truenas.drift = lambda m, r: [*r, "not a record", None] if m == "app.query" else r
    await poll(hass)
    data = loaded.runtime_data.data
    assert set(data.apps) == {"plex", "sonarr", "radarr"}
    assert hass.states.get("switch.plex").state == "on"


async def test_optional_methods_log_real_faults_once(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=api.__name__)
    truenas.broken = {"update.status"}
    await poll(hass, 3)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING and r.name == api.__name__]
    assert len(warnings) == 1 and "update.status" in warnings[0].getMessage()
    assert hass.states.get("update.truenas").state == STATE_UNAVAILABLE
    truenas.broken = set()
    await poll(hass)
    assert "update.status works again" in caplog.text
    caplog.clear()
    truenas.deny = {"update.status"}
    await poll(hass, 3)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], "a permission refusal was logged"


def test_error_reply_shapes() -> None:
    error = api.TrueNASError.from_reply({"message": "Method call error", "data": {"reason": "Nope", "error": 13}})
    assert str(error) == "Nope" and error.errname == "EACCES"
    error = api.TrueNASError.from_reply("garbage")
    assert str(error) == "RPC error" and error.errname is None
    error = api.TrueNASError.from_reply({"message": "Oops", "data": {"errname": 5}})
    assert str(error) == "Oops" and error.errname is None


def test_clean_text() -> None:
    assert api.clean_text("a\tb\n\x00c") == "a b c"
    assert api.clean_text("x" * 600) == "x" * 499 + "…"


async def test_connection_frames() -> None:
    """Replies are matched by id, notifications for other collections are ignored, a closed socket is an error."""

    class Socket:
        def __init__(self, frames):
            self.frames = frames
            self.sent = []

        async def send_json(self, msg):
            self.sent.append(msg)

        async def receive_json(self, timeout=None):
            frame = self.frames.pop(0)
            if isinstance(frame, Exception):
                raise frame
            return frame

    socket = Socket(
        [
            {"jsonrpc": "2.0", "method": "collection_update", "params": {"collection": "other", "msg": "added"}},
            {"jsonrpc": "2.0", "method": "collection_update", "params": "junk"},
            "junk",
            {"jsonrpc": "2.0", "id": 99, "result": "someone else's"},
            {"jsonrpc": "2.0", "id": 1, "result": "mine"},
            TypeError("closed"),
        ]
    )
    call = api.Connection(socket)
    assert await call("system.version_short") == "mine"
    with pytest.raises(api.ClientError):
        await call("system.version_short")
