"""Switches, buttons and update entities: the jobs they start on TrueNAS, progress, and failures."""

from unittest.mock import patch

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN, SERVICE_PRESS
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.components.update import DOMAIN as UPDATE_DOMAIN, SERVICE_INSTALL
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps import coordinator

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
