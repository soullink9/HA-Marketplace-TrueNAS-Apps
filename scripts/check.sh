#!/usr/bin/env bash
# Every check a change must pass, in the order CI runs them: lint, formatting, strict typing, the tests with their
# coverage, and building the release zip (which checks the zip too). All five workflows that test call this, so
# Gitea and GitHub run the same checks.
#
#   scripts/check.sh
#
# Needs Python 3.14 with scripts/install_test_requirements.sh run first (ruff, Home Assistant, pytest, mypy).
set -euo pipefail
cd "$(dirname "$0")/.."

ruff check
ruff format --check
mypy
# Home Assistant's quality scale: over 95 % coverage overall (pyproject.toml sets fail_under) and all of the setup
# form. --cov-fail-under=0 leaves that verdict to the two coverage reports below.
python3 -m pytest --cov --cov-report= --cov-fail-under=0
python3 -m coverage report
python3 -m coverage report --include='custom_components/truenas_apps/config_flow.py' --fail-under=100
python3 scripts/build_package.py
