"""Shared fixtures: a real Home Assistant (pytest-homeassistant-custom-component), the fake TrueNAS, a config entry.

The first lines work around pytest-homeassistant-custom-component 0.13.375 (the newest) being built for Home
Assistant 2026.10, while the tests run on the release the integration targets (requirements_test.txt):
- Home Assistant 2026.11 aliases ``httpx`` to ``httpx2`` and requires that to happen before anything imports httpx,
  so Home Assistant is imported first and the respx plugin (which imports httpx) is switched off in pyproject.toml;
- ``_clear_logger_overwrites`` moved from ``homeassistant.components.logger`` to its ``helpers`` module, so it is
  put back where the plugin looks for it. Importing the logger integration loads the recorder's helpers, which the
  plugin must patch first, so its patch modules are imported (in the plugin's own order) before that.
Remove them when a matching pytest-homeassistant-custom-component release exists (see CONTRIBUTING.md).
"""

import homeassistant  # noqa: F401, I001  (must come first: see above)
import pytest_homeassistant_custom_component.patch_json  # noqa: F401
import pytest_homeassistant_custom_component.patch_recorder  # noqa: F401
import pytest_homeassistant_custom_component.patch_time  # noqa: F401
from homeassistant.components import logger as _logger
from homeassistant.components.logger.helpers import _clear_logger_overwrites

_logger._clear_logger_overwrites = _clear_logger_overwrites  # type: ignore[attr-defined]

pytest_plugins = ["pytest_homeassistant_custom_component.plugins"]

from collections.abc import AsyncIterator, Iterator  # noqa: E402
from unittest.mock import patch  # noqa: E402

from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_VERIFY_SSL  # noqa: E402
from homeassistant.core import HomeAssistant  # noqa: E402
import pytest  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.truenas_apps import api, coordinator  # noqa: E402
from custom_components.truenas_apps.const import DOMAIN  # noqa: E402

from .fake_truenas import HOST_ID, Server, Session  # noqa: E402

DATA = {CONF_HOST: "nas.example.com", CONF_API_KEY: "KEY", CONF_VERIFY_SSL: True}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components/."""


@pytest.fixture(autouse=True)
def _fast_jobs() -> Iterator[None]:
    """Check running jobs without pausing, and start every test with no remembered failing methods."""
    api._failing.clear()
    with patch.object(coordinator, "JOB_CHECK_INTERVAL", 0):
        yield


@pytest.fixture
def truenas() -> Iterator[Server]:
    """The fake TrueNAS, wired in where the integration asks Home Assistant for its aiohttp session."""
    server = Server()

    def session(hass: HomeAssistant, verify_ssl: bool = True) -> Session:
        return Session(server, verify_ssl)

    with patch.object(api, "async_get_clientsession", session):
        yield server


@pytest.fixture
def entry() -> MockConfigEntry:
    """A config entry as setup creates it."""
    return MockConfigEntry(domain=DOMAIN, title=DATA[CONF_HOST], data=dict(DATA), unique_id=HOST_ID)


@pytest.fixture
async def loaded(hass: HomeAssistant, entry: MockConfigEntry, truenas: Server) -> AsyncIterator[MockConfigEntry]:
    """The entry, set up against the fake TrueNAS."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
