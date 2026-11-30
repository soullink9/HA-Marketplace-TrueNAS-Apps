# Development

How the integration is put together. [CONTRIBUTING.md](../CONTRIBUTING.md) covers the checks, the standards every
change keeps, commits and releasing.

## Files

```text
custom_components/truenas_apps/
  __init__.py          set-up and unload, registering the get_logs action, deleting an app's device
  const.py             domain, platforms, timing numbers, the accepted shape of names, frame size cap
  api.py               the websocket connection: connect, log in, call(method, params), events()
  coordinator.py       polls TrueNAS once a minute and runs app actions in the background
  entity.py            base entity classes, and add_per_item, which adds entities for new apps, pools, interfaces
  sensor.py switch.py button.py update.py   one entity platform each
  services.py          the get_logs action (services.yaml describes its fields)
  config_flow.py       setup, reconfigure and re-authentication (one form)
  diagnostics.py       the diagnostics download, redacted
  translations/en.json entity names, form text, action text, error messages
  icons.json           entity and action icons, by translation key
  brand/               icon.png (256×256), icon@2x.png (512×512)
  LICENSE              the MIT licence, which ships in the release zip
tests/
  README.md            what each test checks
  test_integration.py  the integration against a fake TrueNAS on a virtual clock
  test_release.py      the release scripts, the workflows and the version checks
  fake_truenas.py      a fake TrueNAS plus a virtual clock
  translations.py      reads en.json and icons.json the way Home Assistant does
  stubs/               small stand-ins for Home Assistant, aiohttp and probatio
scripts/               check.sh and the release helpers, shared by the Gitea and GitHub workflows
.gitea/workflows/      tests and releases on Gitea, the main copy (nothing downloaded from GitHub)
.github/workflows/     GitHub's checks (hassfest, the Marketplace's) and its copy of each release
docs/                  these pages; docs/images/ has the README logo
```

## How an update works

1. Every minute `coordinator.py` opens a connection (`api.connect`), logs in with the API key, and calls
   `app.query`, `pool.query` and `system.version_short` (required: if one fails, the poll fails and every entity
   goes unavailable until the next one), then `update.status`, `webui.main.dashboard.sys_info` and
   `truenas.is_ix_hardware` (optional, through `api.optional()`), and takes one sample of the `app.stats` and
   `reporting.realtime` event sources (optional too). Then it closes the connection.
2. Entities only read the coordinator's data. They talk to TrueNAS only through `coordinator.app_action`, which
   starts a job (`app.start`, `app.stop`, `app.redeploy`, `app.upgrade`) on its own connection, waits for it with
   `core.get_jobs`, reports a failure as a persistent notification, and refreshes.
3. `entity.add_per_item` creates entities for every app, pool and network interface now, and for any that appear in
   a later poll, without a reload.

## Data shapes

`coordinator.data` is one dict:

| Key | Holds |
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

## Entity naming and IDs

Every entity has `has_entity_name`; its name comes from `translations/en.json` by translation key, and its icon
from `icons.json`. The app switch and update entities, and the system update, carry no name of their own and are
named after their device.

Unique IDs are `<entry id>_<app>_<kind>` for app entities (`status`, `cpu`, `memory`, `network_rx`, `network_tx`,
`switch`, `restart`, `recreate`, `update`) and `<entry id>_<kind>` on the TrueNAS device (`pool_<name>`, `cpu`,
`memory_usage`, `memory_used`, `zfs_cache`, `interface_<name>_<rx|tx>`, `system_update`). They never change:
changing one, or a translation key, orphans every user's entities and is a breaking change.

Devices: the TrueNAS device is identified by the entry ID and links to the TrueNAS web UI; each app's device by
`<entry id>_<app>`. No `sw_version` is set: the device registry only takes it when an entity is added, so it would
be stale after an update until Home Assistant restarts, and the update entities show the versions live.

## Data sources

Only the TrueNAS JSON-RPC 2.0 API over a websocket (`wss://<host>/api/current`), as described in the
[TrueNAS API documentation](https://www.truenas.com/docs/scale/25.10/api/). [Privacy](Privacy.md) lists every call.

## Decisions and trade-offs

These are deliberate; change them only on purpose.

- **No unique ID on the config entry.** A second entry for the same TrueNAS is refused by its host instead. A
  stable ID from TrueNAS (such as its host ID) would need a migration that connects to TrueNAS for every existing
  entry; it's left for a later release once the right call has been checked on a real system.
- **Private addresses aren't blocked.** TrueNAS lives on the local network, so blocking private IP addresses would
  block every real setup.
- **Redirects.** aiohttp's `ws_connect` follows redirects during the handshake and has no option to refuse them.
  TrueNAS doesn't redirect its API, the URL's scheme and path are fixed, and with certificate checking on any server
  it ends up at must prove its identity before the key is sent. See [Privacy](Privacy.md#the-connection).
- **The "Verify SSL off" warning** is logged at every start, on purpose: it's a security risk the user chose, not
  noise.
- **Not adjustable:** the poll interval (one minute) and the timeouts. See [Settings](Settings.md#fixed-settings).
- **Logs are an action, not a sensor**, so they never reach the recorder.
- **Home Assistant quality scale** rules that don't apply: `entity-disabled-by-default` (every entity is useful by
  default), `discovery` (TrueNAS doesn't announce itself), `dynamic-devices` and `stale-devices` are covered by
  `add_per_item` and `async_remove_config_entry_device`, and there is no options flow because nothing needs
  choosing after setup.

## Testing

`python3 tests/test_integration.py [days]` runs the real integration code against a fake TrueNAS on a virtual
clock: a simulated month in a few seconds (use 90 days before a release). It covers normal running, flaky networks,
a revoked key, odd websocket frames and malformed records, hangs and outages, apps and pools coming and going, API
changes, every control, the get_logs action, diagnostics redaction, and that every name, icon and error message
resolves from the translations.

The tests stand in for Home Assistant (`tests/stubs/`) instead of running a real one. The usual tool for that,
`pytest-homeassistant-custom-component`, has no release for Home Assistant 2026.11 yet (its newest, 0.13.375,
brings 2026.10.4 and doesn't load against 2026.11); the tests move to it once one exists. Until then, try changes on
a real Home Assistant too.

`python3 tests/test_release.py` checks the release scripts, the workflows (no telemetry, bash, pinning) and that
the minimum Home Assistant version agrees everywhere. `scripts/check.sh` runs everything CI runs.

## Tests and releases: the files

| File | What it does |
|---|---|
| `.gitea/workflows/test.yml` | Every check on each push to Gitea, with nothing downloaded from GitHub |
| `.gitea/workflows/release.yml` | On a pushed version tag (or Run workflow): checks the tag, version and changelog, runs every check, publishes the Gitea release |
| `.github/workflows/ci.yml` | GitHub's checks on every push, pull request and weekly: lint, hassfest, tests and build |
| `.github/workflows/validate.yml` | The Marketplace's own checks (the HACS action), which its catalog requires |
| `.github/workflows/release.yml` | After any mirror push, publishes every version tag GitHub has no release for, with the same files, title and notes as Gitea |
| `scripts/check.sh` | Lint, format, the tests and the build, as every workflow runs them |
| `scripts/release_notes.py` | Checks the tag is a date version matching `manifest.json` and `CHANGELOG.md`, gives the title and writes the notes |
| `scripts/build_package.py` | Builds `dist/truenas_apps.zip`, the same bytes every time, and checks it with `check_package.py` |
| `scripts/check_package.py` | Checks the zip the way it gets installed: one `truenas_apps/` folder, the manifest at the repository's version, the licence and brand icons, exactly the integration's files |
| `scripts/publish_gitea_release.py` | Creates or updates the Gitea release and uploads its files, through Gitea's API |
| `scripts/plan_github_releases.py` | Lists the version tags GitHub has no published release for, oldest first by number, and which one becomes "Latest" |
| `requirements-ci.txt` | ruff, pinned by version and hashes |
| `tests/test_release.py` | Tests the scripts (publishing against a fake Gitea server), the workflows and the version agreement |
