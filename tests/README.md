# Tests

pytest, on a real Home Assistant (`pytest-homeassistant-custom-component`), against a fake TrueNAS. Run them from the
repository root after `scripts/install_test_requirements.sh`; `scripts/check.sh` runs them with coverage, as every
workflow does:

```sh
pytest                 # everything
pytest --cov           # with coverage (at least 95 % overall, all of config_flow.py)
pytest tests/test_sensor.py -k usage
```

| File | What it checks |
|---|---|
| `conftest.py` | Fixtures: the fake TrueNAS swapped in for Home Assistant's aiohttp session, a config entry, the entry set up (`loaded`); and the two adjustments the pytest plugin needs until it has a release for this Home Assistant |
| `fake_truenas.py` | The fake TrueNAS: the JSON-RPC calls and event sources the integration uses, jobs, and knobs to make it misbehave |
| `helpers.py` | `poll()`: let a minute pass so the integration polls |
| `test_init.py` | Setup, unload, retry when TrueNAS is down, re-authentication, the SSL repair, unique IDs, new and removed apps and pools, deleting devices, links to the apps' web pages |
| `test_config_flow.py` | The setup, discovery, reconfigure and re-authentication forms, every error, duplicates, the wrong TrueNAS, and host checking |
| `test_sensor.py` | Every sensor's value, unit, availability and default state, with missing, refused and malformed figures |
| `test_binary_sensor.py` | Each pool's health, its explanation, odd values, removal with the pool |
| `test_controls.py` | Switches, buttons and update entities: the jobs they start, progress and percentage, changelogs and making them safe, one action at a time, failures and their notifications |
| `test_services.py` | The get_logs action: lines, containers, cleaning, every error |
| `test_coordinator.py` | Polling through outages, hangs, flaky connections, odd frames and API changes; error replies; logging once |
| `test_diagnostics.py` | The diagnostics download, and that nothing private survives redaction |
| `test_translations.py` | Every name, icon, error, repair and abort text resolves, the English names never change, no URLs |
| `test_quality_scale.py` | `quality_scale.yaml` lists every quality scale rule, each done or exempt with a reason |
| `test_release.py` | The release scripts in `scripts/` (date version tags, the notes, building and checking the zip, publishing to a fake Gitea server, planning GitHub's releases), every workflow (no telemetry, bash, pinning, no actions on Gitea, test requirements installed) and that the minimum Home Assistant version agrees everywhere |
