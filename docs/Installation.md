# Installation

**Needs:** Home Assistant 2026.11 or newer, and TrueNAS 25.10 (Goldeye) or newer, reachable from Home Assistant
over HTTPS (it connects to `wss://<your TrueNAS>/api/current`). It was built and tested on TrueNAS 25.10.7. It
contacts nothing else.

## From the Marketplace

Open **Settings → Marketplace**, search for **TrueNAS Apps** and install it. A first install loads without a
restart. Updates show up under **Settings → Updates**; installing one needs a restart, and Home Assistant offers it
as a repair.

If it isn't listed yet, add it from its link instead: this repository's address,
`https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps`. Adding from a link needs Home Assistant to be connected to GitHub.

To install by hand instead, follow the steps below.

## 1. Download

Copy the [`custom_components/truenas_apps`](../custom_components/truenas_apps) folder from this repository into `/config/custom_components/` (so you end up with
`/config/custom_components/truenas_apps/manifest.json`), then restart Home Assistant.

## 2. Make an API key in TrueNAS

In the TrueNAS web UI open the user menu in the top right, choose **API Keys**, and **Add** one. Copy the key when
TrueNAS shows it; it can't be shown again.

What the key needs to be allowed to do:

| To get | The key must be able to |
|---|---|
| Apps, status, pools, what's new in an update | read apps and pools (required: setup fails without it) |
| Start, stop, restart, recreate, upgrade | change apps |
| TrueNAS system update entity | read the update status (optional) |
| System information attributes | read system information (optional) |
| App CPU, memory and network sensors, Get app logs | read apps (the same right the app entities need) |
| TrueNAS CPU, memory, ZFS cache and interface sensors | read reporting data (optional; TrueNAS role `REPORTING_READ`) |

The simplest choice is a key for an administrator account. A key with fewer rights should still work: the optional
entities then show as unavailable, and a control the key isn't allowed to use fails with an error in the log. The
exact minimum set of roles hasn't been tested, so if you build a restricted key, please open an issue with what
worked.

## 3. Add the integration

TrueNAS releases after 25.10 announce their API on the local network, and Home Assistant then shows **TrueNAS Apps**
as a discovered integration under **Settings → Devices & services**, with the address filled in: press **Add** and
continue below. Otherwise add it by hand:

**Settings → Devices & services → Add integration → TrueNAS Apps**, then enter:

- **Host**: the hostname or IP of TrueNAS, with `:port` if you changed the port. No `https://` and no path.
- **API key**: the key from step 2.
- **Verify SSL certificate**: **on** by default.

[Settings](Settings.md) explains each one, including what to do about TrueNAS's self-signed certificate.

Home Assistant tests the connection before saving, and creates one device per app plus a **TrueNAS** device. It
also reads TrueNAS's permanent machine ID (when the key may: it needs the read-only admin role), so the same TrueNAS
can't be added twice under different addresses, and Reconfigure can't point an entry at a different TrueNAS.

## Changing settings later

On the integration page (**Settings → Devices & services → TrueNAS Apps**), open ⋮ → **Reconfigure** to change the
host, the API key or the SSL setting without losing your entities. The form never shows the saved API key: leave
it blank to keep it.

If TrueNAS rejects the stored key (you deleted or regenerated it), Home Assistant shows a **Repair** / "Reconfiguration
required" notice. Open it and enter the new key. Polling stops until you do, so TrueNAS isn't hammered with bad logins.

## Apps you remove from TrueNAS

When you delete an app in TrueNAS, Home Assistant removes its device and entities after the next poll (within a
minute). The same goes for a pool's sensors. Nothing is removed while TrueNAS can't be reached. If the app comes back,
it gets new entities. You can also delete an app's device yourself from its device page once the app is gone.

## Updating the integration

From the Marketplace: updates appear under **Settings → Updates**. Install one, then restart Home Assistant when it
offers the restart as a repair.

By hand: replace the `truenas_apps` folder with the new version (the `truenas_apps.zip` on each
[release](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/releases) holds it) and restart.

## Removing

Delete the integration entry in **Settings → Devices & services**, then (optional) remove the folder and delete the API
key in TrueNAS.