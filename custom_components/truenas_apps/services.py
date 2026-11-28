"""The ``truenas_apps.get_logs`` action: the latest log lines of an app's containers, returned as response data.

Logs are fetched only when asked for, never polled: they can be large, they change all the time (which would fill
the recorder database if they were a sensor state), and they may contain things that shouldn't sit in Home
Assistant's history. TrueNAS only offers logs as a live stream (``app.container_log_follow``), so for each container
we subscribe asking for the last N lines, collect them until they stop arriving, and unsubscribe.
"""

import asyncio
import json
import re
from typing import Any
import unicodedata

from aiohttp import ClientError
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
import probatio as pb

from .api import TrueNASError, clean_text, connect
from .const import DOMAIN, LOG_IDLE, LOG_LINE_LIMIT, LOG_WAIT, MAX_LOG_LINES, POLL_TIMEOUT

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
    """Register the action once, however many TrueNAS systems are set up (it finds the right one by device)."""
    if not hass.services.has_service(DOMAIN, GET_LOGS):
        hass.services.async_register(DOMAIN, GET_LOGS, get_logs, schema=SCHEMA, supports_response=SupportsResponse.ONLY)


async def get_logs(call: ServiceCall) -> ServiceResponse:
    """Return the last ``lines`` log lines of each container of the app the chosen device stands for."""
    hass = call.hass
    lines = call.data.get("lines", 100)
    if not 1 <= lines <= MAX_LOG_LINES:
        raise ServiceValidationError(f"lines must be between 1 and {MAX_LOG_LINES}")
    entry, app = _find_app(hass, call.data["device_id"])
    try:
        async with asyncio.timeout(POLL_TIMEOUT), connect(hass, entry.data) as rpc:
            found = await rpc("app.query", [[["name", "=", app]]])
            record = found[0] if isinstance(found, list) and found and isinstance(found[0], dict) else None
            if record is None:
                raise ServiceValidationError(f"TrueNAS has no app named {app}")
            if record.get("state") not in _HAS_LOGS:
                raise ServiceValidationError(f"{app} isn't running: TrueNAS only keeps logs of running apps")
            containers = _containers(record)
            wanted = call.data.get("container")
            if wanted:
                containers = [c for c in containers if wanted in (c["service"], c["id"])]
                if not containers:
                    raise ServiceValidationError(f"{app} has no container {wanted!r}")
            for container in containers:
                event = "app.container_log_follow:" + json.dumps(
                    {"app_name": app, "container_id": container["id"], "tail_lines": lines}
                )
                events = await rpc.events(event, limit=lines, wait=LOG_WAIT, idle=LOG_IDLE)
                container["lines"] = [line for e in events if (line := _line(e)) is not None]
    except PermissionError as err:
        raise HomeAssistantError("TrueNAS rejected the API key") from err
    except (TrueNASError, ClientError, TimeoutError) as err:
        raise HomeAssistantError(clean_text(f"Couldn't get the logs of {app}: {err or type(err).__name__}")) from err
    return {"app": app, "containers": containers}


def _find_app(hass: HomeAssistant, device_id: str) -> tuple[Any, str]:
    """The loaded config entry and app name behind one of our app devices."""
    device = dr.async_get(hass).async_get(device_id)
    if device is not None:
        for entry_id in device.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain != DOMAIN or getattr(entry, "runtime_data", None) is None:
                continue
            for domain, ident in device.identifiers:
                prefix = f"{entry.entry_id}_"
                if domain == DOMAIN and ident.startswith(prefix):
                    return entry, ident.removeprefix(prefix)
    raise ServiceValidationError("Choose the device of a TrueNAS app (the TrueNAS device itself has no logs)")


def _containers(record: dict) -> list[dict]:
    """The app's containers as [{service, id, state}], from ``active_workloads.container_details``."""
    workloads = record.get("active_workloads")
    details = workloads.get("container_details") if isinstance(workloads, dict) else None
    result = []
    for c in details if isinstance(details, list) else []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            result.append(
                {"service": str(c.get("service_name") or c["id"][:12]), "id": c["id"], "state": c.get("state")}
            )
    return result


def _line(event: Any) -> dict | None:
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
