# Tests

Run everything from the repository root. Each test is a plain Python script, not a pytest suite: it prints what it
checks and exits non-zero if anything failed. `scripts/check.sh` runs them, as every workflow does:

```sh
python3 tests/test_integration.py 30
python3 tests/test_release.py
```

| File | What it checks |
|---|---|
| `test_integration.py` | The real integration code against a fake TrueNAS on a virtual clock: polling, failures and recovery, malformed data, every entity's values, controls and jobs, the get_logs action, the setup form, diagnostics redaction, and that every entity name, icon and error message resolves from the translations (with no URLs in them) |
| `test_release.py` | The release scripts in `scripts/` (date version tags, the notes, building and checking the zip, publishing to a fake Gitea server, planning GitHub's releases), every workflow (no telemetry, bash, pinned actions, no actions on Gitea) and that the minimum Home Assistant version agrees everywhere |
| `fake_truenas.py` | The fake TrueNAS and the virtual clock the integration tests run against |
| `translations.py` | Reads `translations/en.json` and `icons.json` the way Home Assistant does |
| `stubs/` | Small stand-ins for Home Assistant, aiohttp and probatio |

[CONTRIBUTING.md](../CONTRIBUTING.md#checking-a-change) says which to run for which change. The tests stand in for
Home Assistant (`stubs/`), so they can't prove the integration works on a real Home Assistant: try changes on a real
installation too. They move to `pytest-homeassistant-custom-component` once it has a release for Home Assistant
2026.11.
