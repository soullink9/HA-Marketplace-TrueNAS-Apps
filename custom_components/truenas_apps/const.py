"""Constants shared by every part of the TrueNAS Apps integration."""

from homeassistant.const import Platform

DOMAIN = "truenas_apps"

# Entity platforms this integration provides (one module each).
PLATFORMS = [Platform.BUTTON, Platform.SENSOR, Platform.SWITCH, Platform.UPDATE]

# All times are in seconds.
POLL_INTERVAL = 60  # how often Home Assistant asks TrueNAS for fresh data
POLL_TIMEOUT = 90  # hard cap for one poll (connect + log in + every query and usage sample)
CALL_TIMEOUT = 30  # longest we wait for the answer to a single request
STATS_TIMEOUT = 20  # longest a poll waits for one usage sample (app.stats needs about 2 s, more with many containers)
JOB_TIMEOUT = 1800  # give up waiting for an app job (upgrade/redeploy) after 30 minutes
JOB_CHECK_INTERVAL = 1  # how often a running job is checked for completion

# The get_logs action
MAX_LOG_LINES = 1000  # most lines it returns per container
LOG_LINE_LIMIT = 2000  # characters kept of one log line
LOG_WAIT = 15  # seconds it waits for one container's lines in all
LOG_IDLE = 1  # ...and for the next line once they've started (a log stream never says it's done)
