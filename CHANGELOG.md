# Changelog

## 2026.12.21

App updates now show what's new and how far they are, each app's device links to the app, and TrueNAS warns you in
Home Assistant when a storage pool has a problem. Existing entities, their names and IDs, and every setting stay as
they were.

- **A progress bar for app updates.** The update shows the percentage TrueNAS reports while it installs. TrueNAS counts
  steps, so the bar moves in jumps and stands at about 50 % while the new image downloads.
- **What's new, before you install.** Opening an app update shows the changelog TrueNAS has for the new version (many
  apps have a short one or none). It's read from TrueNAS only when you open the update. Pictures in it become links, so
  your browser contacts no other server.
- **A link to each app.** An app's device page has a **Visit** link to the app's own web page, the same address as the
  **Web UI** button in TrueNAS. It follows changes made in TrueNAS. Apps without a web page have none.
- **Pool health.** A new binary sensor per pool shows **Problem** when TrueNAS says the pool isn't healthy (degraded,
  faulted, offline or disk errors), with TrueNAS's explanation in its attributes. The docs have an automation for it.

### Repository

- `requirements_test.txt` pins three Bluetooth libraries that Home Assistant loads (`bleak`, `bluetooth-auto-recovery`
  and `habluetooth`) at the versions Home Assistant 2026.12.2 ships with. Newer releases came out that the test plugin
  can't work with, and every test failed on a fresh install.

## 2026.12.13

TrueNAS Apps now meets every rule of Home Assistant's integration quality scale up to **Platinum**, and its tests run
on a real Home Assistant. Entity names and IDs, and every setting, stay as they were.

- **App updates show "in progress".** The update entity of an app now shows that an upgrade (or any other action on
  the app) is running; Home Assistant had been ignoring it.
- **Removed apps tidy themselves up.** When an app is deleted in TrueNAS, its device and entities are removed after
  the next poll, and a removed pool's sensor likewise. Nothing is removed while TrueNAS can't be reached. You can
  still delete an app's device by hand.
- **Discovery.** TrueNAS releases after 25.10 announce their API on the network, and Home Assistant then offers to set
  TrueNAS Apps up with the address filled in. (TrueNAS 25.10 doesn't announce it; add it by hand there.)
- **One entry per TrueNAS.** The integration reads TrueNAS's permanent machine ID (when the API key may: read-only
  admin role) and uses it as the entry's unique ID. The same TrueNAS can't be added twice under different addresses,
  and Reconfigure refuses an address that leads to a different TrueNAS. Existing entries pick their ID up at the
  first poll after updating.
- **A repair while SSL verification is off.** Settings → Repairs shows a warning, with how to fix it, while an entry
  doesn't verify TrueNAS's certificate. It clears itself once verification is on, or you can ignore it.
- **The app status sensor is an enum** (running, deploying, stopping, stopped, crashed), so automations and the UI
  offer the states as a list. A state TrueNAS adds in future shows as Unknown rather than as raw text.
- **New installs:** the per-app **Network received/sent** sensors start disabled (enable them in the entity's
  settings), and **Force recreate** is listed under the device's Configuration section. Existing entities keep their
  current settings.
- The setup forms say when a re-authentication or Reconfigure succeeded, instead of showing a bare message key.
- The code is fully typed and checked with mypy in strict mode.

### Repository

- **Tests moved to pytest on a real Home Assistant** (2026.12.2) with `pytest-homeassistant-custom-component`,
  replacing the stand-in Home Assistant and the simulated-days run. 170 tests, 99 % coverage, all of the setup form.
  The plugin's newest release (0.13.375) still pins Home Assistant 2026.10, so it's installed without its pins and
  `tests/conftest.py` adapts it in two small ways until a matching release exists.
- `requirements_test.txt` pins the test tools, now including **mypy 2.4.1** for strict typing.
  `scripts/install_test_requirements.sh` installs them and ruff, and every workflow that tests calls it;
  `scripts/check.sh` adds mypy and the coverage checks and no longer takes a number of days.
- `custom_components/truenas_apps/quality_scale.yaml` records how each quality scale rule is met (or why it's
  exempt), and the manifest declares `quality_scale: platinum`.
- Docs: discovery, the machine ID, automatic clean-up, the SSL repair, a Known limitations section, and the new test
  layout.

## 2026.12.12

Dependency update. Nothing changes in how TrueNAS Apps works.

### Repository

- CI moves to the latest pinned versions: the Gitea image `python:3.14-trixie` to its current digest (Python
  3.14.11, which carries upstream security fixes for cookie handling, archive extraction, IMAP and XML parsing via a
  newer libexpat, plus Debian trixie's latest security updates), and ruff 0.17.6 to 0.17.7 by its wheel hashes
  (`requirements-ci.txt`). The GitHub actions (`actions/checkout` v7.0.1, `actions/setup-python` v7.1.0, hassfest,
  the HACS action) were already at their latest.

## 2026.11.29

Versions are now dates. This release is newer than 1.5.0 and the Marketplace offers it as the usual update. Entities,
their names and IDs, and every setting stay as they were.

- **Diagnostics download.** **Settings → Devices & services → TrueNAS Apps → ⋮ → Download diagnostics** gives the
  settings and the last data TrueNAS sent, for bug reports. The API key, host, host names, licence and serial
  details, app notes and app addresses are removed first.
- **Sturdier with odd data from TrueNAS.** An app or pool record without a proper name is skipped instead of failing
  the whole poll, and a value that isn't a number (or a pool size of 0) shows as Unknown for that one sensor.
- **Messages in Home Assistant's own way.** Entity names, icons and every error message (from the Get app logs
  action, the system update's Install button, a busy app, a failed poll) now come from the integration's
  translations. The English text is unchanged.
- The **TrueNAS** device links to the TrueNAS web UI from its device page.
- The **Get app logs** action is registered once when Home Assistant starts, so automations that use it check out
  even while TrueNAS isn't loaded.
- Built for Home Assistant 2026.11's entity ID hook: an entity whose ID you rename is moved in place.
- **Get app logs** finds the app's TrueNAS through the device's single config entry, as Home Assistant 2026.11 asks
  (the old way is deprecated and stops working in 2027.10).
- The setup form's host help no longer contains a web address scheme (Home Assistant's checks refuse addresses in
  translated text).
- **Licence:** TrueNAS Apps is now under the MIT licence (it was GPL-3.0), and the licence ships inside the
  integration's folder.

### Repository

- Date versions (`YYYY.M.D`, with `.2`, `.3`... for a later release the same day). The release scripts refuse any
  other tag, sort versions by number, and publish no pre-releases; release titles are `V<version>`.
- Every workflow runs bash, starts its `env:` with `GH_TELEMETRY: "false"` and `DO_NOT_TRACK: "1"` (a test checks
  it), and runs the same `scripts/check.sh`. GitHub actions are pinned to commit SHAs (`actions/checkout` v7.0.1,
  `actions/setup-python` v7.1.0), the Gitea image `python:3.14-trixie` by digest, and ruff 0.17.6 by its wheel
  hashes (`requirements-ci.txt`).
- The CI workflow that runs on pull requests fetches the code with plain git instead of `actions/checkout`, which
  sends GitHub a report on pull requests that can't be switched off. `actions/checkout` stays only in the release
  workflow, without stored credentials. Release jobs get write access only where they publish.
- Gitea's workflows pass the token to git through the environment only, and its release workflow runs every check
  (90 simulated days) before publishing.
- The zip check also requires the licence and both brand icons at their exact sizes.
- New pages: Settings, How the Numbers Work, and Dashboards and Automations (with the System Information card, which
  replaces `examples/`). Entities and Controls is now Entities, Privacy and Security is now Privacy (with every
  request listed, the telemetry checks and the security notes). New `SECURITY.md`; the Code of Conduct is now the
  Contributor Covenant 2.1; CONTRIBUTING.md is reorganised.
- New tests: translations (names, icons, error messages, no URLs), diagnostics redaction, malformed records, the
  workflows' telemetry, shell and pinning, date versions, and that the minimum Home Assistant version agrees
  everywhere.

## 1.5.0 (2026-11-28)

Usage sensors for every app and for TrueNAS itself, and app logs on request.

- **Per app:** CPU usage (percent of the whole system, as TrueNAS's Apps page shows it), memory usage, and network
  received and sent per second, all of the app's containers and networks added up. A stopped app reads 0.
- **TrueNAS device:** CPU usage, memory usage (percent) and memory used, ZFS cache (ARC) size, and received and sent
  per second for each network interface TrueNAS has configured.
- **Get app logs** (`truenas_apps.get_logs`): an action that returns the latest log lines (1 to 1000, default 100)
  of each of an app's containers, or of one container, as response data for scripts and automations. Logs are read
  only when the action runs and are never stored or polled. Colour codes and control characters are removed and
  lines are cut at 2,000 characters. TrueNAS only has logs of running, deploying or crashed apps.
- TrueNAS only offers these figures as live streams, so each poll subscribes, takes one sample and unsubscribes on
  its usual short connection: the sensors show the usage at the moment of the poll, once a minute (apps are measured
  over 2 seconds), not an average. A poll now takes about 2 seconds longer.
- The usage sensors are optional like the update and system information ones: when the API key may not read them
  (the TrueNAS ones need `REPORTING_READ`) or no sample arrives within 20 seconds, only they go unavailable, and an
  error other than a permission refusal is logged as a warning once.

## 1.4.1 (2026-11-25)

Dependency update. Nothing changes in the integration itself: it still needs no Python packages from PyPI.

### Repository

- GitHub workflows: `actions/checkout` v5 to v7.0.1 and `actions/setup-python` v6 to v7.1.0.
- hassfest pinned to `home-assistant/actions` master as of 2026-11-25, and the HACS action re-checked (its `main` is
  unchanged since the last pin).
- Gitea workflows run in `python:3.14-trixie` (Debian 13, the current stable) instead of `python:3.14-bookworm`.
- Bug report form: the example versions now read Home Assistant 2026.11.3, TrueNAS 25.10.8 and TrueNAS Apps 1.4.1.

## 1.4.0 (2026-11-22)

Security hardening, from a security review.

- **Verify SSL certificate is now on by default** for new setups. TrueNAS's default certificate is self-signed, so
  setup now says so plainly ("TrueNAS's certificate couldn't be verified") and explains the two ways forward: install a
  trusted certificate, or turn verification off deliberately. With it off, Home Assistant logs a warning each time the
  integration starts, since a device on the network could pose as TrueNAS and capture the API key. Existing entries keep
  their setting; turn it on with Reconfigure once TrueNAS has a trusted certificate.
- The Reconfigure form no longer pre-fills the saved API key (it was sent back to the browser). Leave the field blank
  to keep the saved key. Re-authentication never shows the old or mistyped key either.
- The host field is checked properly: a valid hostname, IPv4 address or IPv6 address (bare or in brackets) and an
  optional port from 1 to 65535. Empty labels, bad ports, stray brackets and IPv6 zones are refused with a clear
  message, and a bare IPv6 address is stored in brackets so the connection works.
- The optional parts (system update, system information) now only go quiet when TrueNAS refuses them for lack of
  permission. Any other error there is logged as a warning naming the call, once, instead of looking like a
  restricted API key. Error messages from TrueNAS now show its actual reason instead of "Method call error".
- When an app action waits for its TrueNAS job, only the record of that exact job counts: an answer about another job
  is reported as an error instead of being taken as done.
- Error text from TrueNAS is stripped of control characters and capped at 500 characters before it's shown in a
  notification.

### Repository

- The Marketplace (HACS) check and hassfest actions are pinned to a commit instead of following a branch.

## 1.3.0 (2026-11-15)

Built for Home Assistant 2026.11 and the Marketplace. **Needs Home Assistant 2026.11 or newer**: older versions keep
being offered 1.2.0, the last release that runs on them.

- App updates now come straight from TrueNAS's own "update available" flag (Home Assistant's new `has_update`), so an
  app shows an update exactly when TrueNAS says it has one, including when TrueNAS doesn't name the version. The
  TrueNAS system update works the same way.
- Set-up and unload follow Home Assistant 2026.11: an unload that fails now says why instead of failing silently.
- The setup form uses Probatio, Home Assistant's own validation library, directly instead of the old voluptuous name.
- "Settings updated" and "Re-authentication successful" now use Home Assistant's shared wording, translated into
  every language Home Assistant has.
- No backwards-compatibility code for older Home Assistant or Python versions remains: the code is Python 3.14 only.
- The Marketplace installs it without a restart the first time; the docs say so.

### Repository

- Gitea is the main copy: its runner checks every push and publishes releases (`.gitea/workflows/`), with nothing
  downloaded from GitHub, so it keeps working when GitHub can't be reached. Gitea push-mirrors to GitHub, and every
  push from it publishes on GitHub the releases GitHub doesn't have yet, with the same files and notes, where the
  Marketplace installs from.
- The release helpers live in `scripts/` and are used by both: the version check and notes, building the zip, and
  publishing on Gitea. Every release's notes now start with how to install it.
- The release's zip is now always `truenas_apps.zip` (it had the version in its name), so
  `.../releases/latest/download/truenas_apps.zip` always gets the newest. Each zip is checked before it's published.
- The tests run on Python 3.14 (Home Assistant 2026.9's Python, which the workflows use): they stopped before the
  first check there, on a function Python 3.14 deprecates.

## 1.2.0 (2026-11-04)

- Moved to its own repository, [HA-Marketplace-TrueNAS-Apps](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps), so it can be installed and updated
  from the Home Assistant Marketplace (Home Assistant 2026.11 and newer). Installing by hand works as before.
- Lists its categories, so it shows up in the right place when browsing the Marketplace. No other changes to how
  the integration works.

## 1.1.1 (2026-11-02)

- No changes to the integration.

## 1.1.0 (2026-11-01)

- No changes to the integration.

## 1.0.2 (2026-11-01)

- No changes to the integration.

## 1.0.0 (2026-11-01)

Initial release.

- Every Docker app on TrueNAS becomes a Home Assistant device with:
  - a **status** sensor (running, stopped, crashed, deploying, stopping),
  - an on/off **switch**,
  - **Restart** and **Force recreate** buttons,
  - an **update** entity that shows in Settings → Updates and can install the app update.
- A **TrueNAS** device with a usage-percent sensor per storage pool and a system **update** entity. The system update
  entity shows that an update exists but deliberately cannot install it. Its attributes (hostname, platform, edition,
  version name) feed the example System Information card.
- Setup, **reconfigure** (host, API key, SSL check) and **re-authentication** when TrueNAS rejects the API key.
- Apps removed from TrueNAS can be deleted from Home Assistant's device page.
- Actions run in the background with one action per app at a time; a failure leaves a persistent notification.
- Built to survive long unattended runs: every poll has a time limit, odd or dropped websocket frames are handled,
  and a rejected API key stops polling instead of retrying forever.
