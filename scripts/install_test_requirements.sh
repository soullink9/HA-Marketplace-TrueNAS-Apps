#!/usr/bin/env bash
# Install everything scripts/check.sh needs into the current Python: the hash-pinned ruff (requirements-ci.txt) and
# the test requirements (requirements_test.txt: Home Assistant, pytest-homeassistant-custom-component, mypy).
# Every workflow that tests calls this, so Gitea and GitHub install the same things.
#
# pytest-homeassistant-custom-component goes in without its own dependencies, because the release pinned pins an
# older Home Assistant than the one the tests run on (see the comment in requirements_test.txt).
set -euo pipefail
cd "$(dirname "$0")/.."

plugin="$(grep -E '^pytest-homeassistant-custom-component==' requirements_test.txt)"
rest="$(mktemp)"
trap 'rm -f "$rest"' EXIT
grep -vE '^pytest-homeassistant-custom-component==' requirements_test.txt > "$rest"

python3 -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-ci.txt
python3 -m pip install --no-cache-dir -r "$rest"
python3 -m pip install --no-cache-dir --no-deps "$plugin"
