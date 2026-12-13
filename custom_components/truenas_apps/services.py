"""The ``truenas_apps.get_logs`` action: the latest log lines of an app's containers, returned as response data.

Logs are fetched only when asked for, never polled: they can be large, they change all the time (which would fill
the recorder database if they were a sensor state), and they may contain things that shouldn't sit in Home
Assistant's history. TrueNAS only offers logs as a live stream (``app.container_log_follow``), so for each container
we subscribe asking for the last N lines, collect them until they stop arriving, and unsubscribe.
"""

import asyncio
import json
import re
from typing import Any, cast
import unicodedata

from aiohttp import ClientError
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util.json import JsonObjectType, JsonValueType
import probatio as pb

from .api import TrueNASError, clean_text, connect
from .const import DOMAIN, LOG_IDLE, LOG_LINE_LIMIT, LOG_WAIT, MAX_LOG_LINES, POLL_TIMEOUT
from .coordinator import Record, TrueNASConfigEntry

GET_LOGS = "get_logs"
SCHEMA = pb.Schema(
    {
        pb.Required("device_id"): str,
        pb.Optional("lines", default=100): int,
        pb.Optional("container"): str,
    }
)
# Colour codes and other terminal escapes that many apps write into their logs
_ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
# TrueNAS only has logs of apps in these states (it refuses stopped apps)
_HAS_LOGS = ("RUNNING", "DEPLOYING", "CRASHED")


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the action, once when Home Assistant loads the integration (it finds the TrueNAS by device).

    Registering it here rather than per config entry means automations that use it validate even while no TrueNAS
    is loaded; the action then says so.
    """
    hass.services.async_register(DOMAIN, GET_LOGS, get_logs, schema=SCHEMA, supports_response=SupportsResponse.ONLY)


def _error(cls: type[HomeAssistantError], key: str, **placeholders: str) -> HomeAssistantError:
    """An error whose text is the ``exceptions.<key>`` message in translations/en.json."""
    return cls(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders or None)


async def get_logs(call: ServiceCall) -> ServiceResponse:
    """Return the last ``lines`` log lines of each container of the app the chosen device stands for."""
    hass = call.hass
    lines = call.data.get("lines", 100)
    if not 1 <= lines <= MAX_LOG_LINES:
        raise _error(ServiceValidationError, "lines_out_of_range", max=str(MAX_LOG_LINES))
    entry, app = _find_app(hass, call.data["device_id"])
    try:
        async with asyncio.timeout(POLL_TIMEOUT), connect(hass, entry.data) as rpc:
            found = await rpc("app.query", [[["name", "=", app]]])
            record = found[0] if isinstance(found, list) and found and isinstance(found[0], dict) else None
            if record is None:
                raise _error(ServiceValidationError, "no_such_app", app=app)
            if record.get("state") not in _HAS_LOGS:
                raise _error(ServiceValidationError, "app_not_running", app=app)
            containers = _containers(record)
            wanted = call.data.get("container")
            if wanted:
                containers = [c for c in containers if wanted in (c["service"], c["id"])]
                if not containers:
                    raise _error(ServiceValidationError, "no_such_container", app=app, container=wanted)
            for container in containers:
                event = "app.container_log_follow:" + json.dumps(
                    {"app_name": app, "container_id": container["id"], "tail_lines": lines}
                )
                events = await rpc.events(event, limit=lines, wait=LOG_WAIT, idle=LOG_IDLE)
                container["lines"] = [line for e in events if (line := _line(e)) is not None]
    except PermissionError as err:
        raise _error(HomeAssistantError, "auth_failed") from err
    except (TrueNASError, ClientError, TimeoutError) as err:
        raise _error(
            HomeAssistantError, "logs_failed", app=app, error=clean_text(str(err) or type(err).__name__)
        ) from err
    # Each container is a dict of JSON values; the cast only tells the type checker so.
    return {"app": app, "containers": cast(list[JsonValueType], containers)}


def _find_app(hass: HomeAssistant, device_id: str) -> tuple[TrueNASConfigEntry, str]:
    """The loaded config entry and app name behind one of our app devices.

    Since Home Assistant 2026.11 a device belongs to exactly one config entry (``config_entry_id``).
    """
    device = dr.async_get(hass).async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device is not None else None
    if (
        device is not None
        and entry is not None
        and entry.domain == DOMAIN
        and getattr(entry, "runtime_data", None) is not None
    ):
        prefix = f"{entry.entry_id}_"
        for domain, ident in device.identifiers:
            if domain == DOMAIN and ident.startswith(prefix):
                return entry, ident.removeprefix(prefix)
    raise _error(ServiceValidationError, "not_an_app")


def _containers(record: Record) -> list[JsonObjectType]:
    """The app's containers as [{service, id, state}], from ``active_workloads.container_details``."""
    workloads = record.get("active_workloads")
    details = workloads.get("container_details") if isinstance(workloads, dict) else None
    result: list[JsonObjectType] = []
    for c in details if isinstance(details, list) else []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            result.append(
                {"service": str(c.get("service_name") or c["id"][:12]), "id": c["id"], "state": c.get("state")}
            )
    return result


def _line(event: Any) -> JsonObjectType | None:
    """One log event as {time, message}: escapes and control characters removed, very long lines cut."""
    if not isinstance(event, dict) or not isinstance(event.get("data"), str):
        return None
    # Unlike clean_text(), keep the spacing: indentation matters in logs (stack traces, tables).
    text = _ESCAPES.sub("", event["data"]).expandtabs(4)
    message = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") else c for c in text).rstrip()
    if len(message) > LOG_LINE_LIMIT:
        message = message[: LOG_LINE_LIMIT - 1] + "…"
    timestamp = event.get("timestamp")
    return {"time": timestamp if isinstance(timestamp, str) else None, "message": message}
