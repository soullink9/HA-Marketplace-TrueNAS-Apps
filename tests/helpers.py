"""Small helpers the tests share."""

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.truenas_apps.const import POLL_INTERVAL


async def poll(hass: HomeAssistant, times: int = 1) -> None:
    """Let a minute pass ``times`` times, so the coordinator polls TrueNAS once each, and wait for the results."""
    for _ in range(times):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=POLL_INTERVAL + 1))
        await hass.async_block_till_done(wait_background_tasks=True)
