# Privacy

The integration talks to one place only: the TrueNAS host you entered. It has no account, cloud service, analytics
or update check of its own.

## Every request it makes

| Sent to | What is sent | Why | How often |
|---|---|---|---|
| Your TrueNAS (`wss://<host>/api/current`) | The API key (`auth.login_with_api_key`) | To log in | Once per connection |
| Your TrueNAS | Requests for apps (`app.query`), pools (`pool.query`), the version (`system.version_short`), the update status (`update.status`), system information (`webui.main.dashboard.sys_info`, `truenas.is_ix_hardware`), the machine ID (`system.host_id`), and one sample each of app and system usage (`app.stats`, `reporting.realtime`) | To keep the entities up to date, and to recognise the same TrueNAS under another address | Once a minute |
| Your TrueNAS | The API key, then `app.query` and `system.host_id` | To test what you typed on the setup or Reconfigure form | When you submit the form |
| Your TrueNAS | The app's name and the action (`app.start`, `app.stop`, `app.redeploy`, `app.upgrade`), then checks on that job (`core.get_jobs`) | To run a switch, button or Install you pressed | Only when you use one |
| Your TrueNAS | The API key, then the app's name (`app.upgrade_summary`) | To show what's new in an app update | Only when you open an update that is waiting |
| Your TrueNAS | The app's name, a container and how many lines (`app.container_log_follow`) | To answer a **Get app logs** action | Only when the action runs |

Home Assistant itself may fetch each app's icon (the address TrueNAS gives for it, usually on the TrueNAS catalog's
servers) to show on the app's update entity; that's Home Assistant showing a picture, not the integration sending
anything. Nothing the integration sends contains a location.

**Changelogs load nothing from elsewhere.** An app's changelog comes from TrueNAS, but its author could have put
pictures in it, which your browser would fetch from their server. The integration turns pictures into plain links and
HTML into text, so nothing is fetched unless you click a link.

**Discovery only listens.** Newer TrueNAS releases announce their API on the local network (mDNS,
`_truenas-api._tcp`). Home Assistant's own zeroconf integration hears that and offers to set TrueNAS Apps up; the
integration sends nothing until you enter an API key and press Submit.

TrueNAS's machine ID (`system.host_id`, a hash of the machine's `/etc/hostid`) is stored as the config entry's unique
ID, which stays in Home Assistant, and is taken out of the diagnostics download along with the host, serials, host
names, app notes and addresses.

## Telemetry

None, anywhere: not in the integration, its tests, its CI or the tools they use. Every workflow sets
`GH_TELEMETRY=false` and `DO_NOT_TRACK=1` at the top, and a test (`tests/test_release.py`) fails if one doesn't.

| Source | Status |
|---|---|
| GitHub CLI (`gh`), used by the GitHub release workflow | Telemetry on by default; turned off with `GH_TELEMETRY` and `DO_NOT_TRACK` |
| `actions/checkout` on pull requests to a public repository | Sends GitHub a "stale merge" report that can't be switched off, so the workflows that run on pull requests fetch the code with plain `git` instead; `actions/checkout` is used only by the release workflow |
| hassfest, the HACS action, `actions/setup-python`, ruff | Checked: no telemetry |
| Test tools: Home Assistant, `pytest-homeassistant-custom-component` and the pytest plugins it uses, mypy (`requirements_test.txt`) | Checked: no telemetry. The tests run with network access blocked (pytest-socket), and Home Assistant's opt-in analytics integration is never loaded |
| pip installing ruff and the test tools from PyPI | pip's User-Agent (operating system, Python version) feeds PyPI's public download statistics. That is PyPI's server log, not code in this project, and it can't be switched off |

The integration has no Python dependencies of its own (`"requirements": []`).

## Security

### The API key

- It's stored in Home Assistant's own configuration storage, like any integration's credentials.
- It is sent only to your TrueNAS, once per connection, to log in.
- It never appears in the log at any level, and the diagnostics download replaces it (and the host, host names,
  licence and serial details, app notes and app addresses) with `**REDACTED**`.
- The Reconfigure form never sends the saved key back to your browser: the field starts empty, and leaving it empty
  keeps the saved key.
- Delete the key in TrueNAS if you stop using the integration, and use a key from an account you're happy to give
  this access.

### The connection

The scheme (`wss://`) and path are fixed; only the host is yours, and it's checked to be a valid hostname, IPv4 or
IPv6 address with an optional port from 1 to 65535, so the address can't be turned into a different one.

**Verify SSL certificate** is on by default. With it on, Home Assistant only sends the API key to a server that
proves, with a certificate Home Assistant trusts, that it's the TrueNAS you entered. With it off, the connection is
still encrypted but Home Assistant can't tell whether the server is really your TrueNAS, so a device on the network
path could capture the API key and use it to control your apps. [Settings](Settings.md#verify-ssl-certificate) says
how to choose.

Redirects: Home Assistant's websocket client (aiohttp) follows an HTTP redirect while opening the connection, and
has no switch to stop it. TrueNAS's API doesn't redirect, so enter the final address, as the
[Settings](Settings.md#choosing-the-host) page says. With certificate checking on, any server the connection ends
up at must still prove its identity for its own name before the API key is sent.

### What the integration can do to your TrueNAS

With a key that can change apps, it can start, stop, restart, redeploy and upgrade your apps, and nothing else. It
deliberately **cannot** install a TrueNAS system update, change storage, delete data or touch containers directly.
Anyone who can use buttons and switches in your Home Assistant can use those controls, so think about who has
access to them (for example, hide them from dashboards shared with guests).

### App logs

App logs often hold things you wouldn't want spread around (paths, user names, sometimes tokens an app prints).
So the integration never polls or stores them: the **Get app logs** action reads them from TrueNAS only when it runs,
and only the action's caller gets them. They end up somewhere else only if your script or automation puts them there
(a notification, a file, a template sensor), so think about who can read that. Anyone who can run actions in your
Home Assistant (administrators, by default) can read app logs with it.

### Hardening in the code

- Every network operation has a time limit, so a hung server can't freeze Home Assistant, and websocket frames
  larger than 4 MiB are refused.
- Everything TrueNAS sends is checked before use: wrong types, NaN and infinity count as missing, and a record with
  an unexpected name is skipped.
- Only a permission refusal from TrueNAS is treated as "this API key may not read that"; any other error on the
  optional calls is logged as a warning, once.
- When waiting for an app job, only the record of that exact job counts.
- An app's link must be a plain `http` or `https` address without a user name or password in it, or it isn't used.
- Error text from TrueNAS is stripped of control characters and shortened before it's shown, and log lines lose
  terminal escape codes and control characters and are cut at 2,000 characters.
- A rejected API key stops polling instead of retrying forever.
- The CI workflows pin every action to a commit, the Gitea image by digest and ruff by its hashes.

### Reporting a vulnerability

Please don't open a public issue. Use **Report a vulnerability** on the repository's
[Security tab](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/security); [SECURITY.md](../SECURITY.md) has
the details.
