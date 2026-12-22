# Entities

Home Assistant asks TrueNAS for fresh data **once a minute**. Each poll opens a short connection and closes it again.

## Per app

Each app (not each container) is a Home Assistant device named after the app.

| Entity | Example id | What it does |
|---|---|---|
| Switch | `switch.plex` | On while the app is running or starting up. Turn off to stop it; turn on to start it. |
| Status sensor | `sensor.plex_status` | `running`, `stopped`, `crashed`, `deploying` or `stopping` (an enum sensor, so automations can pick a state from a list; a state TrueNAS adds later shows as Unknown). |
| CPU usage | `sensor.plex_cpu_usage` | Percent of the **whole system's** CPU the app's containers use (100 % = every core busy), the figure TrueNAS's Apps page shows. |
| Memory usage | `sensor.plex_memory_usage` | Memory used by all of the app's containers together (shown in MiB; change the unit in the entity's settings). |
| Network received / sent | `sensor.plex_network_received`, `sensor.plex_network_sent` | The app's traffic per second, all of its container networks added up (shown in KiB/s). **Off by default**: enable them in the entity's settings. |
| Restart button | `button.plex_restart` | Stops the app and starts it again. If the app is already stopped it only starts it. |
| Force recreate button | `button.plex_force_recreate` | Asks TrueNAS to redeploy the app, which rebuilds its containers from scratch. Listed under the device's **Configuration** section, and left off auto-generated dashboards, since it's a maintenance action. |
| Update | `update.plex` | On when TrueNAS says an update is available. Shows in Settings → Updates with the app's own icon, what's new and a progress bar ([App updates](#app-updates)). |

The device page also has a **Visit** link that opens the app's own web page, if the app has one. It's the address
TrueNAS uses for the app's **Web UI** button (the first address if the app has several and none is called "Web UI"),
and it follows changes you make in TrueNAS. Custom apps usually have none.

(Exact ids depend on your app names.) Names, icons and units follow Home Assistant's usual rules: change any of them
in the entity's settings. If you enable an entity that was disabled, it shows Unknown until Home Assistant reloads
the integration about 30 seconds later; that's normal.

### Usage sensors

TrueNAS only offers live usage as a stream, so each poll takes **one sample**: TrueNAS measures the apps over
2 seconds, and the system figures are its latest readings. A sensor therefore shows the usage at the moment of the
poll, once a minute, not an average over the minute; a short burst between polls won't show. A stopped app reads 0.
If the API key may not read the figures, or TrueNAS doesn't send them within 20 seconds, only these sensors are
unavailable until the next poll that gets them.

### App logs: the Get app logs action

Logs aren't a sensor: they change all the time (which would fill Home Assistant's history database), can be large,
and may contain things you don't want kept in Home Assistant. Instead the **TrueNAS Apps: Get app logs**
(`truenas_apps.get_logs`) action fetches them when you ask, straight from TrueNAS, and returns them as response
data. Nothing is stored.

| Field | |
|---|---|
| App | The app's device (required). |
| Lines | How many of the latest lines per container, 1 to 1000 (default 100). |
| Container | Only this container: its service name (as in the app's compose file) or container ID. Empty for all. |

Try it in **Developer tools → Actions**, with "Return response" on. The response looks like this:

```yaml
app: plex
containers:
  - service: plex
    id: 3f1c…
    state: running
    lines:
      - time: "2026-11-28 12:00:00.123456+00:00"
        message: "Server started"
```

In a script, save it with `response_variable` and use it, for example to send yourself the last lines when an app
crashes ([Dashboards and Automations](Dashboards-and-Automations.md) has this as a whole automation):

```yaml
actions:
  - action: truenas_apps.get_logs
    data:
      device_id: "{{ device_id('sensor.plex_status') }}"
      lines: 20
    response_variable: logs
  - action: notify.notify
    data:
      title: Plex crashed
      message: "{{ logs.containers[0].lines | map(attribute='message') | join('\n') }}"
```

TrueNAS only has logs while an app is running, deploying or crashed; for a stopped app the action says so. Colour
codes and control characters are removed, and very long lines are cut at 2,000 characters.

### Controls run in the background

Pressing a button or flipping a switch starts a TrueNAS job and returns straight away. The update entity shows
"in progress" until TrueNAS finishes, with a percentage while it's an upgrade. Things to know:

- Only **one action per app at a time**. A second press while one is running shows an error ("another action is still running").
- If a job fails, Home Assistant creates a **persistent notification** with TrueNAS's error. It clears itself after the next success.
- A job that never finishes is abandoned after 30 minutes and the app is released again.

### App updates

The **Install** button on an app's update entity upgrades the app to the latest version TrueNAS offers, with default
settings, the same as the Upgrade button in TrueNAS. The new image is pulled and the app is recreated by TrueNAS.

- **What's new:** opening the update shows the changelog TrueNAS has for the new version. Many apps have a short one or
  none; then the dialog simply doesn't show any. It's read from TrueNAS when you open the dialog. Pictures in it are
  shown as links, so opening it never makes your browser contact another server.
- **Progress:** the bar shows the percentage TrueNAS reports. TrueNAS counts steps rather than time, so the bar moves
  in jumps, and it stands at about 50 % while the new image downloads.

The "backup" checkbox in Home Assistant's update dialog does nothing here.

## The TrueNAS device

| Entity | Example id | What it does |
|---|---|---|
| Pool usage | `sensor.truenas_tank_usage` | Percent of the pool that's allocated, one per pool. |
| Pool health | `binary_sensor.truenas_tank_health` | **Problem** when TrueNAS says the pool isn't healthy (degraded, faulted, offline, disk errors), otherwise OK. One per pool. Its attributes `status` (for example `DEGRADED`) and `detail` (TrueNAS's explanation) say why. |
| CPU usage | `sensor.truenas_cpu_usage` | Percent of all CPU cores in use. |
| Memory usage / Memory used | `sensor.truenas_memory_usage`, `sensor.truenas_memory_used` | Physical memory in use (total minus what Linux reports as available), as a percentage and in GiB. |
| ZFS cache | `sensor.truenas_zfs_cache` | Memory the ZFS cache (ARC) holds. ZFS gives it back when apps need memory. |
| Interface received / sent | `sensor.truenas_enp1s0_received`, `sensor.truenas_enp1s0_sent` | Traffic per second on each network interface TrueNAS has configured (0 while its link is down). One pair per interface, so bridged or bonded traffic isn't added up twice. |
| System update | `update.truenas` | Shows the installed version and the newer one when TrueNAS finds an update, with a link to the release notes. |

### The system update entity never installs

This is deliberate. Updating the operating system should be done in the TrueNAS UI after saving your configuration
and taking a backup. If you press **Install** on this entity, Home Assistant shows a message saying so and nothing happens.

`update.truenas` also carries these **attributes**, which the System Information card in
[Dashboards and Automations](Dashboards-and-Automations.md) uses:
`hostname`, `platform` (`TrueNAS hardware` or `Generic`), `edition` (`Community` or `Enterprise`) and `version_name`
(the release codename).

## When things go wrong

- If TrueNAS can't be reached, all entities become **unavailable** and the integration retries every minute.
- If an app disappears from TrueNAS, its device and entities are removed after the next successful poll; a pool's sensors likewise. If it comes back, it gets new entities (with no history from before). Nothing is removed while TrueNAS can't be reached.
- If the API key isn't allowed to read update or system information, or usage figures, only the matching entities are unavailable.

See [Troubleshooting](Troubleshooting.md), and [How the Numbers Work](How-the-Numbers-Work.md) for where each value comes from.