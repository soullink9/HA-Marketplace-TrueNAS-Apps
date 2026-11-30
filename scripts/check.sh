#!/usr/bin/env bash
# Every check a change must pass, in the order CI runs them: lint, formatting, the tests, and building the release
# zip (which checks the zip too). All five workflows that test call this, so Gitea and GitHub run the same checks.
#
#   scripts/check.sh [days]      days: how long the simulated integration run is (default 30; 90 before a release)
#
# Needs Python 3.14 and the pinned ruff from requirements-ci.txt:
#   python3 -m pip install --require-hashes --only-binary=:all: -r requirements-ci.txt
set -euo pipefail
cd "$(dirname "$0")/.."

days="${1:-30}"

ruff check
ruff format --check
python3 tests/test_integration.py "$days"
python3 tests/test_release.py
python3 scripts/build_package.py
