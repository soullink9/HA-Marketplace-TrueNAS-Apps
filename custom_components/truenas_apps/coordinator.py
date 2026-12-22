"""The coordinator: polls TrueNAS once a minute and runs app actions in the background."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Any

from aiohttp import ClientError
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Connection, TrueNASError, clean_text, connect, optional
from .const import (
    APP_NAME,
    DOMAIN,
    HOST_ID,
    JOB_CHECK_INTERVAL,
    JOB_TIMEOUT,
    POLL_INTERVAL,
    POLL_TIMEOUT,
    STATS_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

# One record as TrueNAS sends it (an app.query or pool.query row, an app.stats entry, ...). TrueNAS controls these,
# so every reader checks the type of each value it uses.
type Record = dict[str, Any]

# The config entry carries its coordinator in ``entry.runtime_data``.
type TrueNASConfigEntry = ConfigEntry[TrueNASCoordinator]


@dataclass(frozen=True, slots=True)
class TrueNASData:
    """The result of one poll, which every entity reads from. Built fresh each poll, never changed afterwards."""

    apps: dict[str, Record]
    """{app name: app.query record}"""
    pools: dict[str, Record]
    """{pool name: pool.query record}"""
    version: str | None
    """The short TrueNAS version, e.g. "25.10.7" (None if TrueNAS sent something else)."""
    update: Record | None
    """The update.status result, or None if the API key may not read it."""
    info: Record | None
    """Dashboard system info (hostname, codename, license), or None."""
    ix: bool | None
    """True on iXsystems hardware, or None if unknown."""
    app_stats: dict[str, Record] | None
    """{app name: app.stats record (cpu_usage, memory, networks)}, or None if unreadable."""
    system_stats: Record | None
    """One reporting.realtime event (cpu, memory, interfaces), or None if unreadable."""
    interfaces: dict[str, Record]
    """{interface name: its record in system_stats}, empty when there are no system stats."""
    host_id: str | None
    """TrueNAS's permanent machine ID (system.host_id), or None if the API key may not read it."""


class TrueNASCoordinator(DataUpdateCoordinator[TrueNASData]):
    """Polls TrueNAS and holds the latest ``TrueNASData``; also runs app actions in the background."""

    config_entry: TrueNASConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TrueNASConfigEntry) -> None:
        """Set up polling. ``busy`` lists apps with an action still running, ``progress`` how far an upgrade is."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=timedelta(seconds=POLL_INTERVAL)
        )
        self.busy: set[str] = set()
        self.progress: dict[str, int] = {}  # {app name: percent}, only once TrueNAS has reported one

    async def _async_update_data(self) -> TrueNASData:
        """Fetch everything in one short connection (called by Home Assistant every minute)."""
        try:
            async with asyncio.timeout(POLL_TIMEOUT), connect(self.hass, self.config_entry.data) as call:
                # These three are required: if they fail, the poll fails.
                apps = await call("app.query")
                pools = await call("pool.query")
                version = await call("system.version_short")
                # These are nice-to-have: a limited API key just loses the matching entities.
                update = await optional("update.status", call("update.status"))
                info = await optional("webui.main.dashboard.sys_info", call("webui.main.dashboard.sys_info"))
                ix = await optional("truenas.is_ix_hardware", call("truenas.is_ix_hardware"))
                host_id = await optional("system.host_id", call("system.host_id"))
                # Live usage figures only come as events, so take one sample of each (see first_event()).
                app_stats = await optional("app.stats", first_event(call, "app.stats", list))
                system_stats = await optional("reporting.realtime", first_event(call, "reporting.realtime", dict))
        except PermissionError as err:  # bad or revoked key: stop polling and ask the user for a new one
            raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="auth_failed") from err
        except (ClientError, TimeoutError, RuntimeError) as err:  # unreachable, slow or erroring: retry next poll
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="poll_failed",
                translation_placeholders={"error": clean_text(str(err) or type(err).__name__)},
            ) from err
        if not isinstance(apps, list) or not isinstance(pools, list):
            # Without these two lists there is nothing to show; anything else just loses the bad parts.
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="bad_reply")
        stats = system_stats if isinstance(system_stats, dict) else None
        return TrueNASData(
            apps=by_name(apps),
            pools=by_name(pools),
            version=version if isinstance(version, str) else None,
            update=update if isinstance(update, dict) else None,
            info=info if isinstance(info, dict) else None,
            ix=ix if isinstance(ix, bool) else None,
            app_stats=by_app(app_stats),
            system_stats=stats,
            interfaces=interfaces(stats),
            # The ID is a SHA-256 hex digest; anything else is ignored rather than stored as the entry's unique ID.
            host_id=host_id if isinstance(host_id, str) and HOST_ID.fullmatch(host_id) else None,
        )

    @callback
    def app_action(self, app: str, *methods: str) -> None:
        """Start ``app.<method>`` jobs one after another in the background (one action per app at a time)."""
        if app in self.busy:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="action_running", translation_placeholders={"app": app}
            )
        self.busy.add(app)
        self.async_update_listeners()  # entities show "in progress" straight away
        self.config_entry.async_create_background_task(self.hass, self._run(app, methods), f"{DOMAIN}_{app}")

    async def _run(self, app: str, methods: tuple[str, ...]) -> None:
        """Run each job and keep the connection open until TrueNAS reports it finished."""
        error = None
        try:
            async with asyncio.timeout(JOB_TIMEOUT), connect(self.hass, self.config_entry.data) as call:
                for method in methods:
                    # app.upgrade takes an options dict ({} = latest version, default settings).
                    job = await call(f"app.{method}", [app, {}] if method == "upgrade" else [app])
                    if not isinstance(job, int) or isinstance(job, bool):
                        raise RuntimeError(f"TrueNAS returned {job!r} instead of a job id")
                    await self.async_refresh()  # show the in-progress state
                    while True:
                        records = await call("core.get_jobs", [[["id", "=", job]]])
                        if not records:  # a job record that was already pruned counts as finished
                            state, job_error = "SUCCESS", None
                            break
                        # Only the record of the job we started counts, never some other job's.
                        mine = [j for j in records if isinstance(j, dict) and j.get("id") == job]
                        if len(mine) != 1:
                            raise RuntimeError(f"TrueNAS didn't return job {job} when asked for it")
                        state, job_error = str(mine[0].get("state")), mine[0].get("error")
                        if state not in ("WAITING", "RUNNING"):
                            break
                        if method == "upgrade":
                            self._set_progress(app, mine[0].get("progress"))
                        await asyncio.sleep(JOB_CHECK_INTERVAL)
                    if state != "SUCCESS":
                        raise RuntimeError(f"{state} {job_error}")
        except (ClientError, TimeoutError, RuntimeError, PermissionError) as err:
            # TrueNAS writes the error text (and the app name), so strip control characters and cap its length.
            error = clean_text(f"app.{'+'.join(methods)} on {app} failed: {err or type(err).__name__}")
            _LOGGER.error(error)
        finally:
            self.busy.discard(app)  # always release the app, whatever happened
            self.progress.pop(app, None)
        # Background work can't raise to the user, so report through a notification instead.
        notification_id = f"{DOMAIN}_{app}"
        if error:
            persistent_notification.async_create(
                self.hass, error, title="TrueNAS Apps", notification_id=notification_id
            )
        else:
            persistent_notification.async_dismiss(self.hass, notification_id)
        await self.async_refresh()

    @callback
    def _set_progress(self, app: str, progress: Any) -> None:
        """Note how far an upgrade is, from the job's ``progress`` record, and tell the entities when it moved."""
        percent = progress.get("percent") if isinstance(progress, dict) else None
        if not isinstance(percent, int) or isinstance(percent, bool) or not 0 <= percent <= 100:
            return
        if self.progress.get(app) != percent:
            self.progress[app] = percent
            self.async_update_listeners()


async def first_event(call: Connection, event: str, shape: type[Any]) -> Any:
    """Subscribe to ``event``, wait for its first sample, and unsubscribe.

    TrueNAS only offers live usage as event sources: ``app.stats`` measures over 2 seconds before its first event and
    ``reporting.realtime`` answers straight away. So each poll holds one sample, not an average over the minute.
    Raises TrueNASError when nothing usable arrives in time, so ``optional()`` logs it once.
    """
    events = await call.events(event, limit=1, wait=STATS_TIMEOUT)
    if not events or not isinstance(events[0], shape):
        raise TrueNASError(f"no {event} sample within {STATS_TIMEOUT} s")
    return events[0]


def by_name(records: list[Any]) -> dict[str, Record]:
    """Index ``app.query`` or ``pool.query`` records by name, skipping any record that isn't one.

    The name becomes part of device identifiers and unique IDs and goes back to TrueNAS in requests, so a name of a
    shape TrueNAS never gives (see ``APP_NAME``) is skipped rather than trusted. One bad record never fails the poll.
    """
    found: dict[str, Record] = {}
    for record in records:
        name = record.get("name") if isinstance(record, dict) else None
        if isinstance(name, str) and APP_NAME.fullmatch(name):
            found[name] = record
    return found


def by_app(stats: Any) -> dict[str, Record] | None:
    """Index ``app.stats`` records by app name, skipping anything malformed (None when there was no sample)."""
    if not isinstance(stats, list):
        return None
    return {s["app_name"]: s for s in stats if isinstance(s, dict) and isinstance(s.get("app_name"), str)}


def interfaces(system_stats: Record | None) -> dict[str, Record]:
    """The network interfaces in a ``reporting.realtime`` sample, by name (empty when there's no sample)."""
    found = (system_stats or {}).get("interfaces")
    if not isinstance(found, dict):
        return {}
    return {name: rec for name, rec in found.items() if isinstance(rec, dict)}
