"""The setup form: first setup, discovery, reconfigure and re-authentication, every error, and host checking."""

from ipaddress import ip_address

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.truenas_apps.config_flow import RECONFIGURE_SCHEMA, SCHEMA, valid_host
from custom_components.truenas_apps.const import DOMAIN

from .conftest import DATA
from .fake_truenas import HOST_ID, Server

OTHER_ID = "a" * 64


async def start(hass: HomeAssistant) -> str:
    """Open the setup form and return the flow's ID."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user" and result["errors"] == {}
    return result["flow_id"]


def suggested(result: dict, field: str) -> object:
    """What the form pre-fills ``field`` with (None for nothing)."""
    for key in result["data_schema"].schema:
        if key == field:
            return (key.description or {}).get("suggested_value")
    raise KeyError(field)


async def test_user_creates_entry(hass: HomeAssistant, truenas: Server) -> None:
    flow_id = await start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {**DATA, CONF_HOST: " nas.example.com "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "nas.example.com"
    assert result["data"] == DATA
    assert result["result"].unique_id == HOST_ID
    assert truenas.last_url == "wss://nas.example.com/api/current"


async def test_verification_is_on_by_default_and_key_optional_on_reconfigure() -> None:
    for schema in (SCHEMA, RECONFIGURE_SCHEMA):
        defaults = {str(key): key.default() for key in schema.schema if str(key) == CONF_VERIFY_SSL}
        assert defaults == {CONF_VERIFY_SSL: True}
    key = next(key for key in RECONFIGURE_SCHEMA.schema if key == CONF_API_KEY)
    assert type(key).__name__ == "Optional"


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        (lambda s: setattr(s, "key", "OTHER"), "invalid_auth"),
        (lambda s: setattr(s, "self_signed", True), "cert_failed"),
        (lambda s: setattr(s, "up", False), "cannot_connect"),
        (lambda s: s.broken.add("app.query"), "cannot_connect"),
    ],
)
async def test_user_errors_then_recovers(hass: HomeAssistant, truenas: Server, setup, error) -> None:
    flow_id = await start(hass)
    setup(truenas)
    result = await hass.config_entries.flow.async_configure(flow_id, DATA)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": error}
    assert suggested(result, CONF_HOST) == DATA[CONF_HOST]
    assert suggested(result, CONF_API_KEY) is None, "the typed key was sent back to the browser"
    fixed = Server()
    truenas.__dict__.update({k: v for k, v in fixed.__dict__.items() if k != "counts"})
    result = await hass.config_entries.flow.async_configure(flow_id, DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_bad_host_and_blank_key_never_connect(hass: HomeAssistant, truenas: Server) -> None:
    flow_id = await start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {**DATA, CONF_HOST: "https://nas/evil"})
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    result = await hass.config_entries.flow.async_configure(flow_id, {**DATA, CONF_API_KEY: ""})
    assert result["errors"] == {CONF_API_KEY: "invalid_auth"}
    assert truenas.counts["connect"] == 0


async def test_key_without_host_id_role_sets_up_without_unique_id(hass: HomeAssistant, truenas: Server) -> None:
    truenas.deny.add("system.host_id")
    flow_id = await start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["result"].unique_id is None


async def test_same_truenas_twice_is_refused(hass: HomeAssistant, entry: MockConfigEntry, truenas: Server) -> None:
    entry.add_to_hass(hass)
    # the same host
    flow_id = await start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, DATA)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    # another address for the same machine
    flow_id = await start(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {**DATA, CONF_HOST: "192.168.1.10"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_reconfigure(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    result = await loaded.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reconfigure"
    assert suggested(result, CONF_HOST) == DATA[CONF_HOST]
    assert suggested(result, CONF_API_KEY) is None, "the saved key was sent to the browser"
    # a blank key keeps the saved one
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.10:8443", CONF_VERIFY_SSL: False}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert dict(loaded.data) == {CONF_HOST: "192.168.1.10:8443", CONF_API_KEY: "KEY", CONF_VERIFY_SSL: False}


async def test_reconfigure_to_another_truenas_is_refused(
    hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server
) -> None:
    truenas.host_id = OTHER_ID
    result = await loaded.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**DATA, CONF_HOST: "other"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "wrong_device"
    assert loaded.data[CONF_HOST] == DATA[CONF_HOST]


async def test_reconfigure_errors(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    result = await loaded.start_reconfigure_flow(hass)
    truenas.up = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_gives_entry_its_unique_id(hass: HomeAssistant, truenas: Server) -> None:
    truenas.deny.add("system.host_id")  # so setup can't adopt it first
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DATA), unique_id=None)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    truenas.deny.clear()
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful" and entry.unique_id == HOST_ID


async def test_reconfigure_keeps_no_id_when_another_entry_has_it(hass: HomeAssistant, truenas: Server) -> None:
    MockConfigEntry(domain=DOMAIN, data={**DATA, CONF_HOST: "a"}, unique_id=HOST_ID).add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=dict(DATA), unique_id=None)
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful" and entry.unique_id is None


async def test_reauth(hass: HomeAssistant, loaded: MockConfigEntry, truenas: Server) -> None:
    truenas.key = "NEW"
    result = await loaded.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**DATA, CONF_API_KEY: "WRONG"})
    assert result["errors"] == {"base": "invalid_auth"} and suggested(result, CONF_API_KEY) is None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**DATA, CONF_API_KEY: "NEW"})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful"
    assert loaded.data[CONF_API_KEY] == "NEW"


def discovery(address: str = "192.168.1.10", port: int = 443, hostname: str = "truenas.local.") -> ZeroconfServiceInfo:
    """What Home Assistant hands over when TrueNAS announces ``_truenas-api._tcp``."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(address),
        ip_addresses=[ip_address(address)],
        hostname=hostname,
        name="truenas._truenas-api._tcp.local.",
        port=port,
        type="_truenas-api._tcp.local.",
        properties={"txtvers": "1", "api": "min=v25.04.0,max=v26.04.0", "mech": "API_KEY,PASSWORD"},
    )


async def test_zeroconf_prefills_the_address(hass: HomeAssistant, truenas: Server) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery(port=8443)
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    assert suggested(result, CONF_HOST) == "192.168.1.10:8443"
    # the same TrueNAS announcing again doesn't start a second flow
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery(port=8443)
    )
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_in_progress"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, CONF_HOST: "192.168.1.10:8443", CONF_VERIFY_SSL: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["result"].unique_id == HOST_ID


async def test_zeroconf_ipv6(hass: HomeAssistant, truenas: Server) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery("fd00::10")
    )
    assert suggested(result, CONF_HOST) == "[fd00::10]"


@pytest.mark.parametrize("host", ["192.168.1.10", "truenas.local", "truenas"])
async def test_zeroconf_skips_a_truenas_already_set_up(hass: HomeAssistant, truenas: Server, host: str) -> None:
    MockConfigEntry(domain=DOMAIN, data={**DATA, CONF_HOST: host}).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery())
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_zeroconf_with_unusable_port(hass: HomeAssistant, truenas: Server) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery(port=70000)
    )
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "cannot_connect"


GOOD_HOSTS = {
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
BAD_HOSTS = [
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


@pytest.mark.parametrize(("value", "expected"), GOOD_HOSTS.items())
def test_valid_host_accepts(value: str, expected: str) -> None:
    assert valid_host(value) == expected


@pytest.mark.parametrize("value", BAD_HOSTS)
def test_valid_host_refuses(value: str) -> None:
    assert valid_host(value) is None


async def test_zeroconf_two_truenas_at_once(hass: HomeAssistant, truenas: Server) -> None:
    first = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery())
    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovery("192.168.1.11", hostname="other.local.")
    )
    assert first["type"] is second["type"] is FlowResultType.FORM
