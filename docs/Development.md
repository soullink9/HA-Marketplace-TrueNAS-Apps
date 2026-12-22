# Development

How the integration is put together. [CONTRIBUTING.md](../CONTRIBUTING.md) covers the checks, the standards every
change keeps, commits and releasing.

## Files

```text
custom_components/truenas_apps/
  __init__.py          set-up and unload, the get_logs action, the SSL repair, the unique ID, stale devices
  const.py             domain, platforms, timing numbers, the accepted shape of names, frame size cap
  api.py               the websocket connection: connect, log in, call(method, params), events()
  coordinator.py       polls TrueNAS once a minute and runs app actions in the background
  entity.py            base entity classes, and add_per_item, which adds entities for new apps, pools, interfaces
  sensor.py binary_sensor.py switch.py button.py update.py   one entity platform each
  services.py          the get_logs action (services.yaml describes its fields)
  config_flow.py       setup, discovery, reconfigure and re-authentication (one form)
  diagnostics.py       the diagnostics download, redacted
  translations/en.json entity names, form text, action text, error messages
  icons.json           entity and action icons, by translation key
  quality_scale.yaml   how each Home Assistant quality scale rule is met, up to Platinum
  brand/               icon.png (256×256), icon@2x.png (512×512)
  LICENSE              the MIT licence, which ships in the release zip
tests/                 pytest on a real Home Assistant against a fake TrueNAS (tests/README.md lists each file)
scripts/               check.sh, install_test_requirements.sh and the release helpers, shared by every workflow
.gitea/workflows/      tests and releases on Gitea, the main copy (nothing downloaded from GitHub)
.github/workflows/     GitHub's checks (hassfest, the Marketplace's) and its copy of each release
docs/                  these pages; docs/images/ has the README logo
```

## How an update works

1. Every minute `coordinator.py` opens a connection (`api.connect`), logs in with the API key, and calls
   `app.query`, `pool.query` and `system.version_short` (required: if one fails, the poll fails and every entity
   goes unavailable until the next one), then `update.status`, `webui.main.dashboard.sys_info` and
   `truenas.is_ix_hardware` and `system.host_id` (optional, through `api.optional()`), and takes one sample of the `app.stats` and
   `reporting.realtime` event sources (optional too). Then it closes the connection.
2. Entities only read the coordinator's data, except that an app's update entity fetches its changelog
   (`app.upgrade_summary`) when someone opens the update. They change things on TrueNAS only through
   `coordinator.app_action`, which starts a job (`app.start`, `app.stop`, `app.redeploy`, `app.upgrade`) on its own
   connection, waits for it with `core.get_jobs` (noting an upgrade's percentage in `coordinator.progress`), reports a
   failure as a persistent notification, and refreshes.
3. `entity.add_per_item` creates entities for every app, pool and network interface now, and for any that appear in
   a later poll, without a reload.
4. After each successful poll `__init__._remove_stale` deletes the devices of apps and the entities of pools that
   TrueNAS no longer has (never after a failed poll, whose data is old), and `add_per_item` forgets them, so an app
   that comes back gets new entities. Interfaces are left alone: they vanish whenever a reporting sample is missing.

## Data shapes

`coordinator.data` is a `TrueNASData` (a frozen dataclass in `coordinator.py`, built fresh by each poll):

| Field | Holds |
|---|---|
| `apps` | `{app name: app.query record}` (records without a valid name are skipped) |
| `pools` | `{pool name: pool.query record}` |
| `version` | the short TrueNAS version, e.g. `"25.10.7"` |
| `update` | the `update.status` result, or `None` when the key may not read it |
| `info` | `webui.main.dashboard.sys_info` (hostname, codename, licence), or `None` |
| `ix` | `True` on iXsystems hardware, or `None` when unknown |
| `app_stats` | `{app name: app.stats record}`, or `None` when unreadable |
| `system_stats` | one `reporting.realtime` event (cpu, memory, interfaces), or `None` |
| `interfaces` | `{interface name: its record in system_stats}`, empty without a sample |
| `host_id` | TrueNAS's machine ID (`system.host_id`, 64 hex digits), or `None` when the key may not read it |

Records are `dict[str, Any]` exactly as TrueNAS sent them, so every reader checks the type of each value it uses.

## Entity naming and IDs

Every entity has `has_entity_name`; its name comes from `translations/en.json` by translation key, and its icon
from `icons.json`. The app switch and update entities, and the system update, carry no name of their own and are
named after their device.

Unique IDs are `<entry id>_<app>_<kind>` for app entities (`status`, `cpu`, `memory`, `network_rx`, `network_tx`,
`switch`, `restart`, `recreate`, `update`) and `<entry id>_<kind>` on the TrueNAS device (`pool_<name>`, `cpu`,
`memory_usage`, `memory_used`, `zfs_cache`, `interface_<name>_<rx|tx>`, `system_update`). They never change:
changing one, or a translation key, orphans every user's entities and is a breaking change.

Devices: the TrueNAS device is identified by the entry ID and links to the TrueNAS web UI; each app's device by
`<entry id>_<app>`, linking to the app's own web page (`entity.app_url`; `__init__._update_app_links` keeps it right
after each poll, because `DeviceInfo` is only read when an entity is added). A pool's usage sensor and health binary
sensor share the unique ID `<entry id>_pool_<name>`; Home Assistant keeps them apart by platform. No `sw_version` is set: the device registry only takes it when an entity is added, so it would
be stale after an update until Home Assistant restarts, and the update entities show the versions live.

## Data sources

Only the TrueNAS JSON-RPC 2.0 API over a websocket (`wss://<host>/api/current`), as described in the
[TrueNAS API documentation](https://www.truenas.com/docs/scale/25.10/api/). [Privacy](Privacy.md) lists every call.

## Decisions and trade-offs

These are deliberate; change them only on purpose.

- **The config entry's unique ID is TrueNAS's `system.host_id`** (a SHA-256 of `/etc/hostid`, which survives
  reboots and upgrades). Entries from before 2026.12.13 have none; the first successful poll gives them theirs
  (`_adopt_unique_id`), with no stored-data change and so no config entry migration. A key without the read-only
  admin role can't read it: the entry then has no unique ID, and duplicates are refused by host only. Two older
  entries for the same TrueNAS both keep working; only the first gets the ID.
- **Discovery** listens for `_truenas-api._tcp`, which TrueNAS announces from releases after 25.10 (25.10 itself
  announces only generic services, `_http._tcp` and `_smb._tcp`, that can't be told apart from other devices). The
  announcement carries no machine ID, so it can't update an existing entry's address (`discovery-update-info` is
  exempt); a discovered address an entry already uses is skipped.
- **Private addresses aren't blocked.** TrueNAS lives on the local network, so blocking private IP addresses would
  block every real setup.
- **Redirects.** aiohttp's `ws_connect` follows redirects during the handshake and has no option to refuse them.
  TrueNAS doesn't redirect its API, the URL's scheme and path are fixed, and with certificate checking on any server
  it ends up at must prove its identity before the key is sent. See [Privacy](Privacy.md#the-connection).
- **The "Verify SSL off" warning** is logged at every start and shown as a repair, on purpose: it's a security
  risk the user chose, not noise. The user can ignore the repair.
- **Not adjustable:** the poll interval (one minute) and the timeouts. See [Settings](Settings.md#fixed-settings).
- **Logs are an action, not a sensor**, so they never reach the recorder.
- **Home Assistant quality scale:** every rule up to Platinum is met or exempt with a reason, as recorded in
  `custom_components/truenas_apps/quality_scale.yaml` (hassfest only reads that file for Home Assistant's own
  integrations, so `tests/test_quality_scale.py` checks it lists every rule). Exempt: `entity-event-setup` (no
  entity subscribes to events), `docs-triggers` and `docs-conditions` (none provided), `docs-configuration-parameters`
  (no options flow: nothing needs choosing after setup) and `discovery-update-info` (see above).
- **App devices aren't child devices of the TrueNAS device.** Home Assistant 2026.12 added child devices, but moving
  existing app devices under it would change every user's device structure for no gain in function.

## Testing

The tests are pytest with `pytest-homeassistant-custom-component`: a real Home Assistant (the release pinned in
`requirements_test.txt`) runs in the test process, sets the integration up as it would for a user, and the tests read
the results through `hass.states` and the registries. TrueNAS is the fake in `tests/fake_truenas.py`, swapped in for
Home Assistant's aiohttp session, so nothing touches the network (which pytest-socket blocks anyway). They cover setup
and every form, normal polling, outages, hangs, flaky connections and odd frames, a revoked key, malformed and
changing replies, apps and pools coming and going, every control and job outcome, the get_logs action, diagnostics
redaction, translations and the quality scale file, with at least 95 % coverage (all of `config_flow.py`).

`pytest-homeassistant-custom-component` has no release for Home Assistant 2026.11 or newer yet (its newest,
0.13.375, pins 2026.10.4), so `scripts/install_test_requirements.sh` installs it without its pins and
`tests/conftest.py` makes two small adjustments for it; both go once a matching release exists.

`mypy` checks the integration in strict mode, the same settings as Home Assistant's own Platinum integrations.
`scripts/check.sh` runs everything CI runs.

## Tests and releases: the files

| File | What it does |
|---|---|
| `.gitea/workflows/test.yml` | Every check on each push to Gitea, with nothing downloaded from GitHub |
| `.gitea/workflows/release.yml` | On a pushed version tag (or Run workflow): checks the tag, version and changelog, runs every check, publishes the Gitea release |
| `.github/workflows/ci.yml` | GitHub's checks on every push, pull request and weekly: lint, hassfest, tests and build |
| `.github/workflows/validate.yml` | The Marketplace's own checks (the HACS action), which its catalog requires |
| `.github/workflows/release.yml` | After any mirror push, publishes every version tag GitHub has no release for, with the same files, title and notes as Gitea |
| `scripts/check.sh` | Lint, format, strict typing, the tests with coverage and the build, as every workflow runs them |
| `scripts/install_test_requirements.sh` | Installs ruff (hash-pinned) and `requirements_test.txt`, as every workflow that tests does |
| `scripts/release_notes.py` | Checks the tag is a date version matching `manifest.json` and `CHANGELOG.md`, gives the title and writes the notes |
| `scripts/build_package.py` | Builds `dist/truenas_apps.zip`, the same bytes every time, and checks it with `check_package.py` |
| `scripts/check_package.py` | Checks the zip the way it gets installed: one `truenas_apps/` folder, the manifest at the repository's version, the licence and brand icons, exactly the integration's files |
| `scripts/publish_gitea_release.py` | Creates or updates the Gitea release and uploads its files, through Gitea's API |
| `scripts/plan_github_releases.py` | Lists the version tags GitHub has no published release for, oldest first by number, and which one becomes "Latest" |
| `requirements-ci.txt` | ruff, pinned by version and hashes |
| `requirements_test.txt` | Home Assistant, `pytest-homeassistant-custom-component`, the pytest plugins it uses and mypy, pinned exactly |
| `tests/test_release.py` | Tests the scripts (publishing against a fake Gitea server), the workflows and the version agreement |
