"""The setup form: first-time setup, reconfigure, and re-authentication share one form."""

import asyncio
from collections.abc import Mapping
import ipaddress
import re
from typing import Any

from aiohttp import ClientConnectorCertificateError, ClientError
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import probatio as pb

from .api import connect, optional
from .const import DOMAIN, HOST_ID, POLL_TIMEOUT

_KEY = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
# Probatio is Home Assistant's validation library (it replaced voluptuous in 2026.9), so it needs no requirement.
# The host is checked properly by valid_host() when the form is submitted, so it can say what's wrong.
SCHEMA = pb.Schema(
    {
        pb.Required(CONF_HOST): pb.All(str, pb.Strip),
        pb.Required(CONF_API_KEY): _KEY,
        # On by default: with it off, anyone on the network path could pose as TrueNAS and capture the API key.
        # TrueNAS ships a self-signed certificate, so the form explains how to turn it off if that's what fails.
        pb.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)
# Reconfigure: a blank API key keeps the saved one, so the key is never sent back to the browser to pre-fill.
RECONFIGURE_SCHEMA = pb.Schema(
    {
        pb.Required(CONF_HOST): pb.All(str, pb.Strip),
        pb.Optional(CONF_API_KEY): _KEY,
        pb.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)

_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def valid_host(value: str) -> str | None:
    """Return the host in the form the websocket URL needs, or None if it isn't one.

    Accepts a DNS name, an IPv4 address or an IPv6 address (bare, or in brackets), each with an
    optional :port from 1 to 65535. Anything else (a scheme, path, "user@", "%zone", empty or
    over-long labels, a bad port) is refused, so the URL built from it can only point at that host.
    """
    value = value.strip()
    port = ""
    if value.startswith("["):  # [IPv6] or [IPv6]:port
        host, sep, rest = value[1:].partition("]")
        if not sep or (rest and not rest.startswith(":")):
            return None
        port = rest[1:] if rest else ""
        if rest == ":":
            return None
    elif value.count(":") > 1:  # bare IPv6, which can't carry a port without brackets
        host = value
    else:
        host, sep, port = value.partition(":")
        if sep and not port:
            return None
    if port and not (port.isascii() and port.isdigit() and 1 <= int(port) <= 65535):
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if "%" in host:  # an IPv6 zone ("fe80::1%eth0") can't go in a URL as typed
            return None
        host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    elif value.startswith("[") or value.count(":") > 1:
        return None  # brackets or several colons, but not an IPv6 address
    elif len(host) > 253 or not all(_LABEL.fullmatch(label) for label in host.split(".")):
        return None
    elif host.replace(".", "").isdigit():
        return None  # all digits but not a valid IPv4 address, e.g. 999.1.1.1
    return f"{host}:{port}" if port else host


async def check_login(hass: HomeAssistant, data: Mapping[str, Any]) -> str | None:
    """Log in and read the apps, as the integration will; return TrueNAS's machine ID, or None if it can't be read.

    Raises what ``api.connect`` raises when the host, the key or the certificate is wrong. Reading apps is the one
    right the integration can't work without; ``system.host_id`` needs a read-only admin role, so a key without it
    still sets up, just without a unique ID.
    """
    async with asyncio.timeout(POLL_TIMEOUT), connect(hass, data) as call:
        await call("app.query")
        host_id = await optional("system.host_id", call("system.host_id"))
    return host_id if isinstance(host_id, str) and HOST_ID.fullmatch(host_id) else None


class TrueNASConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for host, API key and SSL choice, and check that they work before saving."""

    # Bump one of these (and add a step to async_migrate_entry in __init__.py) whenever what is stored changes.
    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Nothing discovered yet."""
        self._discovered_host: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """First-time setup (Settings > Devices & services > Add integration, or a discovered TrueNAS)."""
        return await self._async_form("user", user_input)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """A TrueNAS announced its API on the network (``_truenas-api._tcp``, newer TrueNAS releases only).

        The announcement says where the API is, not which machine it is, so the user still enters an API key and the
        flow then finds the unique ID as usual. A TrueNAS that is already set up under this address is skipped.
        """
        address = discovery_info.ip_address
        host = f"[{address}]" if address.version == 6 else str(address)
        if discovery_info.port and discovery_info.port != 443:
            host = f"{host}:{discovery_info.port}"
        host = valid_host(host) or ""
        name = discovery_info.hostname.removesuffix(".")
        if not host:
            return self.async_abort(reason="cannot_connect")
        for known in (host, name, name.removesuffix(".local")):
            self._async_abort_entries_match({CONF_HOST: known})
        # One flow per address, however often TrueNAS repeats its announcement.
        for flow in self._async_in_progress(include_uninitialized=True):
            if flow["context"].get("title_placeholders", {}).get("host") == host:
                return self.async_abort(reason="already_in_progress")
        self.context["title_placeholders"] = {"name": name.removesuffix(".local"), "host": host}
        self._discovered_host = host
        return await self.async_step_user()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change host, API key or SSL verification of an existing entry."""
        return await self._async_form("reconfigure", user_input, self._get_reconfigure_entry())

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Home Assistant starts this when TrueNAS rejects the stored API key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the new key."""
        return await self._async_form("reauth_confirm", user_input, self._get_reauth_entry())

    async def _async_form(
        self, step_id: str, user_input: dict[str, Any] | None, entry: ConfigEntry | None = None
    ) -> ConfigFlowResult:
        """Show the form; when submitted, test the login and then create or update the entry."""
        errors: dict[str, str] = {}
        schema = RECONFIGURE_SCHEMA if step_id == "reconfigure" else SCHEMA
        if user_input:
            host = valid_host(user_input[CONF_HOST])
            # Reconfigure with the key left blank: keep the saved one.
            api_key = user_input.get(CONF_API_KEY) or (entry.data[CONF_API_KEY] if entry else "")
            if host is None:
                errors[CONF_HOST] = "invalid_host"
            elif not api_key:
                errors[CONF_API_KEY] = "invalid_auth"
            else:
                data = {CONF_HOST: host, CONF_API_KEY: api_key, CONF_VERIFY_SSL: user_input[CONF_VERIFY_SSL]}
                if entry is None:  # new setup: refuse a TrueNAS that is already added
                    self._async_abort_entries_match({CONF_HOST: host})
                try:
                    host_id = await check_login(self.hass, data)
                except PermissionError:
                    errors["base"] = "invalid_auth"
                except ClientConnectorCertificateError:  # verification on, and TrueNAS's certificate isn't trusted
                    errors["base"] = "cert_failed"
                except ClientError, TimeoutError, RuntimeError:
                    errors["base"] = "cannot_connect"
                else:
                    return await self._async_finish(entry, data, host_id)
        # Pre-fill with what was just typed, or the saved settings when editing, or the address of a discovered
        # TrueNAS, but never the API key.
        shown = {k: v for k, v in (user_input or (entry.data if entry else {})).items() if k != CONF_API_KEY}
        if not shown and self._discovered_host:
            shown = {CONF_HOST: self._discovered_host}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, shown or None),
            errors=errors,
        )

    async def _async_finish(
        self, entry: ConfigEntry | None, data: dict[str, Any], host_id: str | None
    ) -> ConfigFlowResult:
        """Save a tested login: a new entry, or the changed one (making sure it's still the same TrueNAS)."""
        if entry is None:
            if host_id is not None:
                await self.async_set_unique_id(host_id)
                self._abort_if_unique_id_configured()
            return self.async_create_entry(title=data[CONF_HOST], data=data)
        if host_id is not None and entry.unique_id is not None:
            # Reconfigure and re-authentication may change the address or key, never which TrueNAS this is.
            await self.async_set_unique_id(host_id)
            self._abort_if_unique_id_mismatch(reason="wrong_device")
            return self.async_update_reload_and_abort(entry, data_updates=data)
        if host_id is not None and not any(e.unique_id == host_id for e in self._async_current_entries()):
            # An entry without an ID yet gets this TrueNAS's, unless another entry already has it.
            return self.async_update_reload_and_abort(entry, unique_id=host_id, data_updates=data)
        return self.async_update_reload_and_abort(entry, data_updates=data)
