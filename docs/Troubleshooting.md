# Troubleshooting

Start with the log: **Settings → System → Logs**, search for `truenas_apps`.

## Debug logging and diagnostics

In normal running the integration logs nothing but warnings about real problems (and one line when they clear). For
more detail, open **Settings → Devices & services → TrueNAS Apps**, choose **⋮ → Enable debug logging**, reproduce
the problem, then **Disable debug logging**: Home Assistant offers the log as a download.

**⋮ → Download diagnostics** on the same page gives a file with the settings and the last data TrueNAS sent. The API
key, the host, host names, licence and serial details, app notes and app addresses are replaced with
`**REDACTED**` first, so it's safe to attach to an issue (have a look before you share it anyway).

A value that looks wrong may be Home Assistant rather than the integration: a newly enabled entity shows Unknown for
about 30 seconds, units can be changed in the entity's settings, and an update only takes effect after the restart
Home Assistant offers. [How the Numbers Work](How-the-Numbers-Work.md) says where each value comes from.

## Setup says "Cannot connect to TrueNAS"

- Check the host. Use just the name or IP (`truenas.local`, `192.168.1.10`), with `:port` if needed. No `https://`.
- Home Assistant connects with `wss://` (secure websocket), so TrueNAS's HTTPS must be reachable from Home Assistant.
- The API key must be allowed to read apps (setup tests this).

## Setup says "TrueNAS's certificate couldn't be verified"

**Verify SSL certificate** is on (the default) and Home Assistant doesn't trust the certificate TrueNAS presented.
Out of the box TrueNAS uses a self-signed certificate, which always fails this check. Either:

- install a certificate Home Assistant trusts on TrueNAS (for example from Let's Encrypt, in TrueNAS under
  **Credentials → Certificates**) and enter the name on that certificate as the host, or
- turn **Verify SSL certificate** off to connect anyway. The connection stays encrypted, but Home Assistant can't
  tell whether it's really talking to your TrueNAS; see [Settings](Settings.md#verify-ssl-certificate).

## Setup says the host is invalid

Enter only a hostname or IP address, with `:port` (1–65535) if TrueNAS isn't on 443: `truenas.local`,
`192.168.1.10:8443`, `fd00::10` or `[fd00::10]:8443`. No `https://`, path, `user@` or IPv6 zone (`%eth0`).

## Setup says "Invalid API key"

The key was typed wrong, deleted, or belongs to a user that can't use the API. Make a new one in TrueNAS.

## "Reconfiguration required" appeared later

TrueNAS stopped accepting the key. Open the notice (or ⋮ → **Reconfigure**) and enter a new key.

## A repair says "SSL certificate verification is off"

You set up (or reconfigured) TrueNAS with **Verify SSL certificate** off. It works, but a device on your network
could pose as TrueNAS and capture the API key. Install a certificate Home Assistant trusts on TrueNAS, then
Reconfigure with the name on the certificate and verification on: the repair goes away by itself. If you accept the
risk, choose **Ignore** on the repair. See [Settings](Settings.md#verify-ssl-certificate).

## Reconfigure says "That's a different TrueNAS"

The address you entered leads to another TrueNAS than the one the entry was set up with (they have different
machine IDs). Check the address. To add a second TrueNAS, use **Add integration** instead.

## Everything is unavailable

TrueNAS is down, rebooting or unreachable. Entities recover on their own at the next poll after it's back
(within a minute).

## An app's device disappeared

The app was removed from TrueNAS (or renamed, which TrueNAS does by removing and reinstalling), so Home Assistant
removed its device at the next poll. A reinstalled app gets new entities; the old ones' history isn't carried over.

## A button or switch does nothing / "another action is still running"

Only one action per app runs at a time. Wait for the first to finish. A very slow job is abandoned after 30 minutes.

## "app.… on <app> failed: …" notification

TrueNAS ran the job and it failed (or the connection dropped while waiting). The text after the colon is TrueNAS's own
error. Check the app in the TrueNAS UI (**Apps**) and its job list.

## Update shows "update available" with no version number

TrueNAS flagged an update without saying which version. The Install button still upgrades to the latest.

## An app has no Visit link, or it opens the wrong address

The link is the app's **Web UI** address from TrueNAS. Custom apps and apps without a web page have none. If the
address is wrong, set the app's port or host in TrueNAS (**Apps → the app → Edit**); Home Assistant follows within a
minute. An app behind a reverse proxy still shows its direct address.

## A pool shows "Problem"

TrueNAS says the pool isn't healthy. The entity's `status` and `detail` attributes hold its explanation; open
**Storage** in TrueNAS to see which disk is affected. An `ONLINE` pool can have a problem too, for example disk errors.

## CPU, memory or network sensors are unavailable

- **Only the TrueNAS ones** (CPU, memory, ZFS cache, interfaces): the API key may not read reporting data
  (`REPORTING_READ`), or TrueNAS's reporting service (netdata) isn't running yet, for example just after a reboot.
- **The app ones**: TrueNAS's apps service isn't running, or it didn't send a sample within 20 seconds (very many
  containers can slow it down). The log then has a warning such as `TrueNAS app.stats failed (not a permission
  problem): …`, once, and an info line when it works again.

The other entities keep working either way.

## Get app logs fails

- "isn't running": TrueNAS only has logs of a running, deploying or crashed app.
- "Choose the device of a TrueNAS app": pick an app's device, not the TrueNAS device.
- "has no container": the **Container** field must be a service name from the app (for example `server`), or leave it
  empty for all of them.
- "Couldn't get the logs of …": TrueNAS couldn't be reached, or it refused; the rest of the message is its reason.

## The TrueNAS update entity is unavailable, or the card shows —

The API key isn't allowed to read update status or system information. Those parts are optional; use a key with
more rights if you want them.

If the key is allowed, check the log: when TrueNAS fails one of these for any other reason, the integration logs a
warning naming the call (`update.status`, `webui.main.dashboard.sys_info` or `truenas.is_ix_hardware`) and TrueNAS's
error, once, and logs again when it works.

## Known limitations

- **Samples, not averages.** Usage sensors show one sample per minute ([How the Numbers Work](How-the-Numbers-Work.md)).
- **Upgrade progress moves in steps**, as TrueNAS reports it, and stands at about 50 % while the image downloads. Other
  actions (start, stop, restart, recreate) show "in progress" without a percentage.
- **What's new** is only as good as the changelog TrueNAS has; many apps have a short one or none.
- **The TrueNAS system update is never installed** from Home Assistant, on purpose ([Entities](Entities.md)).
- **Discovery needs a TrueNAS release after 25.10.** 25.10 doesn't announce its API, so add it by hand there. A
  discovered TrueNAS is offered by IP address; if you verify its certificate, change the host to the certificate's name.
- **Without the read-only admin role** the key can't read TrueNAS's machine ID, so Home Assistant can only tell two
  entries for the same TrueNAS apart by their address.
- **Logs** come only from running, deploying or crashed apps, at most 1000 lines per container, and are never stored.
- **One poll interval** (a minute) for everything; it isn't adjustable ([Settings](Settings.md#fixed-settings)).

## Still stuck

[Open an issue](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/issues/new/choose) with your versions, the log
lines and, if you can, the diagnostics file. Remove your API key and anything private from logs first.