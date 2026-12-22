"""Constants shared by every part of the TrueNAS Apps integration."""

import re

from homeassistant.const import Platform

DOMAIN = "truenas_apps"

# Entity platforms this integration provides (one module each).
PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR, Platform.SWITCH, Platform.UPDATE]

# The shape of an app or pool name. TrueNAS itself only allows lower-case letters, digits and "-" for apps, and
# letters, digits, "_", "-", "." and ":" for pools; this accepts both (and upper case) but nothing that could change
# the meaning of an identifier, such as spaces, "/" or control characters.
APP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")

# The shape of TrueNAS's system.host_id: a SHA-256 hex digest of /etc/hostid. It never changes for a machine, so it
# is the config entry's unique ID.
HOST_ID = re.compile(r"[0-9a-f]{64}")

# Largest websocket frame accepted from TrueNAS. app.query with many apps (their metadata included) is the biggest
# reply, well under this; anything larger is refused instead of being read into memory.
MAX_FRAME = 4 * 1024 * 1024

# All times are in seconds.
POLL_INTERVAL = 60  # how often Home Assistant asks TrueNAS for fresh data
POLL_TIMEOUT = 90  # hard cap for one poll (connect + log in + every query and usage sample)
CALL_TIMEOUT = 30  # longest we wait for the answer to a single request
STATS_TIMEOUT = 20  # longest a poll waits for one usage sample (app.stats needs about 2 s, more with many containers)
JOB_TIMEOUT = 1800  # give up waiting for an app job (upgrade/redeploy) after 30 minutes
JOB_CHECK_INTERVAL = 1  # how often a running job is checked for completion

# An app update's release notes
CHANGELOG_LIMIT = 20_000  # characters kept of a changelog

# The get_logs action
MAX_LOG_LINES = 1000  # most lines it returns per container
LOG_LINE_LIMIT = 2000  # characters kept of one log line
LOG_WAIT = 15  # seconds it waits for one container's lines in all
LOG_IDLE = 1  # ...and for the next line once they've started (a log stream never says it's done)
