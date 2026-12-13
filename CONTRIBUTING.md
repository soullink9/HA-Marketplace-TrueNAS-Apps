# Contributing to TNA

Thanks for helping. This page is for anyone changing TrueNAS Apps (TNA): how to check a change, the rules the code
keeps, how to write commits, and how a release is made. [Development](docs/Development.md) is the map of the code.

## Checking a change

You need Python 3.14 (what Home Assistant 2026.11 and newer run on, and what CI uses). In a virtual environment:

```sh
python3 -m venv .venv && . .venv/bin/activate
scripts/install_test_requirements.sh   # ruff (hash-pinned), Home Assistant, pytest and its plugins, mypy
scripts/check.sh                       # everything below, in order, exactly as every workflow runs it
```

Its parts, for when you want just one:

| Command | What it checks |
|---|---|
| `ruff check` and `ruff format --check` (`ruff format` fixes the formatting) | lint and formatting |
| `mypy` | strict typing of the integration (settings in `pyproject.toml`) |
| `pytest --cov` | every test, on a real Home Assistant, with coverage (at least 95 % overall) |
| `coverage report --include='custom_components/truenas_apps/config_flow.py' --fail-under=100` | the setup form is fully covered |
| `python3 scripts/build_package.py` | builds `dist/truenas_apps.zip` and checks it installs |

The tests run a real Home Assistant in the test process (`pytest-homeassistant-custom-component`) against a fake
TrueNAS (`tests/fake_truenas.py`), with network access blocked, so they need no server and take seconds. Home
Assistant's `hassfest` and the Marketplace's own checks only run on GitHub, after a push.

## Standards for every change

- **Readable over clever.** Write code a newcomer can follow on the first read. Prefer a few plain lines with a named
  variable to a dense one-liner, a nested conditional expression, or a trick that needs a comment to decode.
- **Comment the why.** Every function and class has a docstring. Comments explain why the code does something
  non-obvious (a quirk of TrueNAS, a Home Assistant rule, a deliberate trade-off), not what each line does.
- **Consistent names.** The same words for the same things, Home Assistant's conventions for entities and config
  entries, `snake_case` in Python.
- **Docs in step.** When a change alters something the README, a page in `docs/`, a docstring or a comment describes,
  update it in the same commit, and add the change to [CHANGELOG.md](CHANGELOG.md).
- **Tests green.** Every change keeps existing behaviour and passes every check. When you fix a bug, add the situation
  that caused it to the tests so it stays fixed.
- **No new dependencies without approval.** `manifest.json` has `"requirements": []`: the websocket client is the
  `aiohttp` that ships with Home Assistant, and the API is plain JSON-RPC. Ask in an issue before adding a library,
  a CI tool or an action.
- **No telemetry, ever.** Nothing in the integration, the tests, CI or the tools may report usage. Every workflow's
  `env:` starts with `GH_TELEMETRY: "false"` and `DO_NOT_TRACK: "1"` (checked by `tests/test_release.py`). When you
  add or update a tool, check it for telemetry and turn it off; [Privacy](docs/Privacy.md#telemetry) lists what has
  been checked.
- **Strictly typed.** `mypy` runs in strict mode on the integration; type every function, and prefer a checked
  `isinstance` over a `cast`.
- **The quality scale.** The integration meets Home Assistant's integration quality scale up to Platinum, and
  `custom_components/truenas_apps/quality_scale.yaml` says how, rule by rule. A change that affects a rule updates
  that file in the same commit; a test fails if a rule is missing.
- **Validate everything TrueNAS sends.** Wrong types, NaN and infinity count as missing; one bad record never fails a
  poll; each optional part fails on its own (only its entities go unavailable).
- **Every request is bounded.** A time limit on every wait, a size limit on every frame.
- **Stay slim.** The integration exposes Docker apps (status, usage, logs on request, updates and controls), pool
  usage, the system's CPU, memory and network, and the TrueNAS system update. Please open an issue before adding a
  new kind of entity.
- **Never install a TrueNAS system update from Home Assistant.** That stays a deliberate action in TrueNAS, after a
  backup. `SystemUpdate.async_install` refuses on purpose.
- **Keep unique IDs and translation keys stable.** Changing one orphans every user's entities.
- **Write down skipped hardening.** When a security step is deliberately left out, say why in
  [Development](docs/Development.md#decisions-and-trade-offs).

### Test layout

```text
tests/
  README.md              what each test checks
  conftest.py            fixtures: the fake TrueNAS wired in, a config entry, the entry set up
  fake_truenas.py        the fake TrueNAS, which can be told to misbehave
  helpers.py             poll(): let a minute pass so the integration polls
  test_init.py           setup, unload, retries, re-authentication, the SSL repair, unique IDs, stale devices
  test_config_flow.py    setup, discovery, reconfigure and re-authentication forms, every error, host checking
  test_sensor.py         every sensor's value, unit and availability, missing and malformed figures
  test_controls.py       switches, buttons and update entities, their jobs and failures
  test_services.py       the get_logs action
  test_coordinator.py    polling through outages, hangs, odd frames and API changes, and the API layer
  test_diagnostics.py    the diagnostics download, and that nothing private survives
  test_translations.py   names, icons, error and repair texts resolve, and no URLs in them
  test_quality_scale.py  quality_scale.yaml lists every rule
  test_release.py        the release scripts, the workflows, the version agreement, the no-telemetry check
```

Set the integration up the way Home Assistant does (the `loaded` fixture), read entities through `hass.states`, and
fake TrueNAS rather than patching the integration's own functions. Every bug fix adds the situation that caused it.

`requirements_test.txt` pins everything the tests use. `pytest-homeassistant-custom-component` lags Home Assistant:
its newest release (0.13.375) is built for 2026.10, so the tests install it without its own pins and run on the
Home Assistant release in `requirements_test.txt`, with two small adjustments described in `tests/conftest.py`. Once
a matching release exists, pin it, drop those adjustments, and install it normally.

### The Marketplace

`hacs.json` is the Marketplace's file: the name it lists and the oldest Home Assistant release the integration
works with. `hacs.json` says `2026.11.0`. Users add the repository as a custom repository (the README's first
button does that). `hacs.json` doesn't set `zip_release`: the Marketplace installs `custom_components/truenas_apps/`
straight from the tagged source.

### Only the latest Home Assistant

The integration is built for the current Home Assistant release and nothing older: no backwards-compatibility code,
and new Home Assistant behaviour is opted in to straight away. When the code needs a newer release, raise the
minimum in `hacs.json`, in the **Needs** lines of the README and [Installation](docs/Installation.md), and in the
sentence above; a test fails if they differ.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/): a type, then a short summary in the imperative,
lower case. A release commit ends its subject with `, release <version>`. The body is a sentence or two on what
changed for users and why, then a list.

```text
feat: show each app's CPU usage, release 2026.11.29

Apps get a CPU usage sensor, read from TrueNAS's app.stats once a minute:
- AppCpu sensor, percent of the whole system's CPU
- docs/Entities.md lists it
```

Types: `feat`, `fix`, `ci`, `docs`, `refactor`, `test`, `chore`. A breaking change (an entity ID, a state value, a
removed option) adds `!` after the type and a `BREAKING CHANGE:` paragraph, and needs the maintainer's approval
first. The only trailer used is `Co-authored-by:`, for a contributor whose work is applied.

## Releasing

Gitea is the main copy of this repository. It push-mirrors to GitHub, the public copy: the Marketplace installs from
GitHub's releases, so every link in the docs and release notes points there.

**Versions are dates**: `YYYY.M.D`, the release date in US Eastern time with no leading zeros (`2026.11.29`,
`2026.1.5`). A second release on the same day adds a fourth number from 2 (`2026.11.29.2`, `2026.11.29.3`). That is
Home Assistant's own format, and it sorts correctly for the Marketplace (a `-R2` suffix would sort as a pre-release,
below the plain version) and for Python (which would turn `2026.01.05` into `2026.1.5`). There are no pre-releases.
`manifest.json` holds the only version number. (Releases up to 1.5.0 used `X.Y.Z`; any date version is newer.)

To cut a release:

1. Make the change, with its docs and tests.
2. Bump `version` in `custom_components/truenas_apps/manifest.json`.
3. Add `## <version>` at the top of [CHANGELOG.md](CHANGELOG.md) (moving what's under `## Unreleased` into it):
   user-facing bullets first, developer-only changes under `### Repository`.
4. Run every check (above).
5. Commit on `main` (`feat: ..., release 2026.11.29`), and tag it: `git tag -a v2026.11.29 -m "TNA 2026.11.29"`.
6. Push both to Gitea: `git push origin main v2026.11.29` (main first or together, never the tag alone).

What happens next:

- Gitea's **Release** workflow (`.gitea/workflows/release.yml`) checks the tag is a date version that matches
  `manifest.json` and has a `CHANGELOG.md` section (`scripts/release_notes.py`), runs every check
  (`scripts/check.sh`), builds `truenas_apps.zip` (`scripts/build_package.py`) and publishes the Gitea release, titled
  `V2026.11.29`, with install steps and that version's changelog section. If anything fails, nothing is published.
  **Actions → Release → Run workflow** with the version does the same and creates the tag itself.
- The push mirror (set to sync when commits are pushed, as well as on its interval, and to mirror tags) sends the
  commits and the tag to GitHub. **Settings → Repository → Mirror settings → Synchronize now** on Gitea pushes it
  straight away.
- Every push from the mirror starts GitHub's **Release** workflow (`.github/workflows/release.yml`), which publishes
  every version tag that has no GitHub release yet: the same checks, then the same files (the builds are repeatable,
  byte for byte), title and notes. The Marketplace picks the release up from GitHub.

**Doc-only changes are not released.** A change that touches only the README, `docs/`, `CONTRIBUTING.md` or the other
root `.md` files is a plain `docs: ...` commit on `main`, with no version bump and no tag. Add a bullet under
`## Unreleased` → `### Repository` in the changelog if it's worth a reader's notice; the next release moves it under
its version.

**Pinning.** GitHub actions are pinned to a full commit SHA (with the tag or branch in a comment), the Gitea job image
by digest, ruff by version and wheel hashes in `requirements-ci.txt`, and the test tools (Home Assistant included)
by exact version in `requirements_test.txt`. To update one, look up the new value,
check what changed (and that it sends no telemetry), replace every occurrence (`grep -rn` the old value) and ship it
as a maintenance release.

**Keep every tag on Gitea.** Never delete or move a pushed tag: the mirror deletes it on GitHub too, and the GitHub
release turns into a draft. Never make tags or releases on GitHub itself. A mistake is fixed with a new release.

**When a release doesn't appear on GitHub:** check that the tag reached GitHub (the mirror runs on an interval;
Synchronize now pushes it), then look at GitHub's **Release** workflow run. GitHub starts no workflow when more than
three tags arrive in one push, which is why the workflow also runs on every push to `main` and publishes every
missing release; **Actions → Release → Run workflow** on GitHub runs it by hand. If the Marketplace's own check fails
on a fresh repository, the repository needs its description and topics set on GitHub.

## Reporting bugs

[Open an issue](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/issues/new/choose) with your Home Assistant,
TrueNAS and integration versions, what you did and what you expected, and the log (**Settings → System → Logs**,
search for `truenas_apps`). The diagnostics download helps too ([Troubleshooting](docs/Troubleshooting.md#debug-logging-and-diagnostics)).
Remove API keys and hostnames you don't want public before posting. Security problems go through
[SECURITY.md](SECURITY.md) instead.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).
