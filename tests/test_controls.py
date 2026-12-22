"""Switches, buttons and update entities: the jobs they start on TrueNAS, progress, and failures."""

from typing import Any
from unittest.mock import patch

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.components.update import DOMAIN as UPDATE_DOMAIN, SERVICE_INSTALL
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.truenas_apps import coordinator
from custom_components.truenas_apps.api import clean_markdown

from .fake_truenas import Server
from .helpers import poll


async def call(hass: HomeAssistant, domain: str, service: str, entity_id: str) -> None:
    """Call an entity action and wait for the job it starts to finish."""
    await hass.services.async_call(domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


def notifications(hass: HomeAssistant) -> dict[str, str]:
    """Persistent notifications by ID: their message."""
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications

    return {key: value["message"] for key, value in _async_get_or_create_notifications(hass).items()}


async def test_switch_stops_and_starts(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_OFF, "switch.plex")
    assert truenas.apps["plex"]["state"] == "STOPPED" and hass.states.get("switch.plex").state == "off"
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_ON, "switch.plex")
    assert truenas.apps["plex"]["state"] == "RUNNING" and hass.states.get("switch.plex").state == "on"
    assert truenas.open == 0 and not notifications(hass)


async def test_deploying_counts_as_on(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["plex"]["state"] = "DEPLOYING"
    await poll(hass)
    assert hass.states.get("switch.plex").state == "on"


async def test_restart_button(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    await call(hass, BUTTON_DOMAIN, SERVICE_PRESS, "button.plex_restart")
    assert truenas.counts["app.stop"] == 1 and truenas.counts["app.start"] == 1
    assert truenas.apps["plex"]["state"] == "RUNNING"


async def test_restart_of_stopped_app_only_starts(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.apps["plex"]["state"] = "STOPPED"
    await poll(hass)
    await call(hass, BUTTON_DOMAIN, SERVICE_PRESS, "button.plex_restart")
    assert truenas.counts["app.stop"] == 0 and truenas.counts["app.start"] == 1


async def test_recreate_button_is_a_configuration_entity(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, entity_registry: er.EntityRegistry
) -> None:
    assert entity_registry.async_get("button.plex_force_recreate").entity_category is EntityCategory.CONFIG
    assert entity_registry.async_get("button.plex_restart").entity_category is None
    await call(hass, BUTTON_DOMAIN, SERVICE_PRESS, "button.plex_force_recreate")
    assert truenas.counts["app.redeploy"] == 1


async def test_one_action_per_app_at_a_time(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.job_mode = "stuck"
    with patch.object(coordinator, "JOB_TIMEOUT", 0.5):
        await hass.services.async_call(SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: "switch.plex"}, blocking=True)
        with pytest.raises(HomeAssistantError, match="another action is still running"):
            await hass.services.async_call(
                BUTTON_DOMAIN, SERVICE_PRESS, {ATTR_ENTITY_ID: "button.plex_restart"}, blocking=True
            )
        assert hass.states.get("update.plex").attributes["in_progress"] is True
        await hass.async_block_till_done(wait_background_tasks=True)
    # gave up waiting: the app is released and the user is told
    assert loaded.runtime_data.busy == set()
    assert "app.stop on plex failed" in notifications(hass)["truenas_apps_plex"]


@pytest.mark.parametrize(("mode", "text"), [("fail", "FAILED boom"), ("wrong_job", "didn't return job")])
async def test_failed_job_is_reported_then_cleared(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, mode: str, text: str
) -> None:
    truenas.job_mode = mode
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_OFF, "switch.plex")
    assert text in notifications(hass)["truenas_apps_plex"]
    truenas.job_mode = "ok"
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_ON, "switch.plex")
    assert "truenas_apps_plex" not in notifications(hass)


async def test_pruned_job_counts_as_done(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.job_mode = "pruned"
    truenas.job_checks = 1
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_OFF, "switch.plex")
    assert not notifications(hass)


async def test_job_id_must_be_a_number(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    real = truenas.handle

    def handle(ws, msg):
        reply = real(ws, msg)
        if msg["method"] == "app.stop":
            reply["result"] = True
        return reply

    truenas.handle = handle
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_OFF, "switch.plex")
    assert "instead of a job id" in notifications(hass)["truenas_apps_plex"]


async def test_notification_text_is_cleaned(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.job_mode = "fail"
    real = truenas.handle

    def handle(ws, msg):
        reply = real(ws, msg)
        if msg["method"] == "core.get_jobs" and reply.get("result"):
            reply["result"][0]["error"] = "bad\x1b[31m\r\nthing‮" + "x" * 2000
        return reply

    truenas.handle = handle
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_ON, "switch.plex")
    text = notifications(hass)["truenas_apps_plex"]
    assert text.isprintable() and "bad [31m thing" in text and len(text) <= 500


async def test_truenas_down_during_action(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.up = False
    await call(hass, SWITCH_DOMAIN, SERVICE_TURN_OFF, "switch.plex")
    assert "Cannot connect" in notifications(hass)["truenas_apps_plex"]


async def test_app_update(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    update = hass.states.get("update.plex")
    assert update.state == "off" and update.attributes["installed_version"] == "1.0.0"
    assert update.attributes["entity_picture"] == "https://example.invalid/plex.png"
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    await poll(hass)
    update = hass.states.get("update.plex")
    assert update.state == "on" and update.attributes["latest_version"] == "2.0.0"
    await call(hass, UPDATE_DOMAIN, SERVICE_INSTALL, "update.plex")
    assert truenas.counts["app.upgrade"] == 1
    update = hass.states.get("update.plex")
    assert update.state == "off" and update.attributes["installed_version"] == "2.0.0"


async def test_app_update_without_version_name(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["plex"].update(latest_version=None, upgrade_available=True, metadata=None)
    await poll(hass)
    update = hass.states.get("update.plex")
    assert update.state == "on" and update.attributes["latest_version"] == "update available"
    assert update.attributes.get("entity_picture") is None


def watch_percentages(hass: HomeAssistant) -> list[Any]:
    """The update_percentage values update.plex goes through from now on, without repeats."""
    seen: list[Any] = []

    @callback
    def changed(event: Any) -> None:
        value = event.data["new_state"].attributes["update_percentage"]
        if not seen or seen[-1] != value:
            seen.append(value)

    async_track_state_change_event(hass, "update.plex", changed)
    return seen


async def test_upgrade_shows_its_percentage(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    truenas.job_checks = 4
    truenas.job_percents = [10, 50, 50]
    await poll(hass)
    seen = watch_percentages(hass)
    await call(hass, UPDATE_DOMAIN, SERVICE_INSTALL, "update.plex")
    assert seen == [None, 10, 50, None]
    assert loaded.runtime_data.progress == {}


@pytest.mark.parametrize("percent", [None, True, "50", -1, 101])
async def test_odd_percentages_are_ignored(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, percent: object
) -> None:
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    truenas.job_percents = [percent]
    await poll(hass)
    seen = watch_percentages(hass)
    await call(hass, UPDATE_DOMAIN, SERVICE_INSTALL, "update.plex")
    assert seen == [None] and hass.states.get("update.plex").state == "off"


async def test_other_actions_show_no_percentage(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    seen = watch_percentages(hass)
    await call(hass, BUTTON_DOMAIN, SERVICE_PRESS, "button.plex_restart")
    assert seen == [None]


async def test_failed_upgrade_clears_the_percentage(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    truenas.job_mode = "fail"
    await poll(hass)
    seen = watch_percentages(hass)
    await call(hass, UPDATE_DOMAIN, SERVICE_INSTALL, "update.plex")
    assert seen == [None, 10, None]


async def release_notes(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> str | None:
    """What the update dialog asks Home Assistant for."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "update/release_notes", "entity_id": "update.plex"})
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]["release_notes"]


async def test_release_notes(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server, hass_ws_client: WebSocketGenerator
) -> None:
    assert await release_notes(hass, hass_ws_client) is None
    assert truenas.counts["app.upgrade_summary"] == 0, "nothing to ask while there's no update"
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    await poll(hass)
    assert truenas.counts["app.upgrade_summary"] == 0, "polls must not fetch changelogs"
    assert await release_notes(hass, hass_ws_client) == "## 2.0.0\n\n- Better"
    assert truenas.open == 0


@pytest.mark.parametrize("changelog", [None, "", "  \n", 5])
async def test_no_release_notes_from_truenas(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    truenas: Server,
    hass_ws_client: WebSocketGenerator,
    changelog: object,
) -> None:
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    truenas.changelog = changelog
    await poll(hass)
    assert await release_notes(hass, hass_ws_client) is None


@pytest.mark.parametrize(
    "trouble", [{"up": False}, {"key": "OTHER"}, {"broken": {"app.upgrade_summary"}}, {"deny": {"app.upgrade_summary"}}]
)
async def test_release_notes_failure_is_quiet(
    hass: HomeAssistant,
    loaded: MockConfigEntry,
    truenas: Server,
    hass_ws_client: WebSocketGenerator,
    trouble: dict[str, Any],
) -> None:
    truenas.apps["plex"].update(latest_version="2.0.0", upgrade_available=True)
    await poll(hass)
    for name, value in trouble.items():
        setattr(truenas, name, value)
    assert await release_notes(hass, hass_ws_client) is None


def test_changelog_is_made_safe() -> None:
    pixel = "![x](https://track.invalid/p.png) !![y][ref] <img src=https://track.invalid/p.png>"
    assert clean_markdown(pixel, 500) == (
        "[x](https://track.invalid/p.png) [y][ref] &lt;img src=https://track.invalid/p.png>"
    )
    assert clean_markdown("# A\r\n\tb\x1b‮ 1 < 2 <https://example.com>", 500) == "# A\n\tb   1 < 2 <https://example.com>"
    assert clean_markdown("x" * 30, 10) == "x" * 9 + "…"


async def test_system_update(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    system = hass.states.get("update.truenas")
    assert system.state == "off" and system.attributes["installed_version"] == "25.10.7"
    assert system.attributes["hostname"] == "thevault" and system.attributes["platform"] == "Generic"
    assert system.attributes["edition"] == "Community" and system.attributes["version_name"] == "Goldeye"
    truenas.new_version = "25.10.8"
    await poll(hass)
    system = hass.states.get("update.truenas")
    assert system.state == "on" and system.attributes["latest_version"] == "25.10.8"
    with pytest.raises(HomeAssistantError, match="System > Update"):
        await hass.services.async_call(
            UPDATE_DOMAIN, SERVICE_INSTALL, {ATTR_ENTITY_ID: "update.truenas"}, blocking=True
        )
    assert truenas.counts["update.run"] == 0


async def test_restricted_key_hides_only_optional_parts(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.deny = {"update.status", "webui.main.dashboard.sys_info", "truenas.is_ix_hardware"}
    await poll(hass)
    assert hass.states.get("update.truenas").state == "unavailable"
    assert hass.states.get("switch.plex").state == "on"


async def test_system_info_unreadable_gives_no_attributes(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.deny = {"webui.main.dashboard.sys_info"}
    await poll(hass)
    assert "hostname" not in hass.states.get("update.truenas").attributes
