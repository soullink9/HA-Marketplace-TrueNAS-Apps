# How the Numbers Work

Every value comes from your TrueNAS, once a minute. Each poll opens one connection, asks for everything below,
and closes it again. Nothing is averaged or stored by the integration; Home Assistant keeps the history.

## Apps

| Value | From TrueNAS | How it's worked out |
|---|---|---|
| Status | `app.query`, the app's `state` | Shown in lower case: `running`, `stopped`, `crashed`, `deploying` or `stopping`. Anything that isn't text shows as Unknown. |
| Switch | the same `state` | On while the app is `running` or `deploying`, so it doesn't flicker while an app starts. |
| Update | `app.query`'s `upgrade_available` | TrueNAS decides whether there's an update; the integration doesn't compare version strings. The newest version shown is TrueNAS's `latest_version` (or "update available" when TrueNAS doesn't name one). |
| Update progress | the upgrade job's `progress.percent` (`core.get_jobs`) | Read every second while an upgrade you started from Home Assistant runs. TrueNAS counts steps, not time. |
| What's new | `app.upgrade_summary`, `changelog` | Read when you open the update. HTML and pictures are neutralised and it's cut at 20,000 characters. |
| Visit link | `app.query`'s `portals` | The one named "Web UI", otherwise the first `http` or `https` address. TrueNAS fills in the address Home Assistant reached it at; if that's `0.0.0.0` or a loopback address, the host from the settings is used. |
| CPU usage | one `app.stats` sample | TrueNAS's own figure: percent of the **whole system's** CPU the app's containers used over 2 seconds, so 100 % means every core busy. It's what the TrueNAS Apps page shows. |
| Memory usage | the same sample | Bytes in use by all of the app's containers together, shown in MiB. |
| Network received / sent | the same sample | Bytes per second, measured over 2 seconds, added up over all of the app's container networks; shown in KiB/s. |

A stopped app reads 0 for CPU, memory and network, because TrueNAS reports it so.

## The TrueNAS device

| Value | From TrueNAS | How it's worked out |
|---|---|---|
| Pool usage | `pool.query`, `allocated` and `size` | `allocated ÷ size × 100`, rounded to one decimal. |
| Pool health | `pool.query`, `healthy` | Problem when TrueNAS says `healthy` is false. TrueNAS counts a pool that is resilvering, or that could be upgraded to newer ZFS features, as healthy. The attributes are `status` and `status_detail`. |
| CPU usage | one `reporting.realtime` sample | The all-cores figure (`cpu.cpu.usage`); TrueNAS also lists each core, which isn't used. |
| Memory usage | the same sample | `(total − available) ÷ total × 100`, from `physical_memory_total` and `physical_memory_available`: memory Linux could hand to a program right now counts as free. |
| Memory used | the same sample | `total − available`, shown in GiB. |
| ZFS cache | the same sample | `arc_size`: memory the ZFS cache holds. It isn't counted as used, because ZFS gives it back when apps need memory. |
| Interface received / sent | the same sample | Each configured interface's `received_bytes_rate` and `sent_bytes_rate`, in bytes per second, shown in KiB/s. One pair per interface, so traffic over a bridge or bond isn't added up twice. |
| System update | `update.status` | Shows a newer version only when TrueNAS names one. The installed version is `system.version_short`. |
| Attributes on `update.truenas` | `webui.main.dashboard.sys_info`, `truenas.is_ix_hardware` | `hostname` and `version_name` (the release codename) as TrueNAS reports them; `platform` is "TrueNAS hardware" on iXsystems hardware, otherwise "Generic"; `edition` is "Enterprise" when a licence is installed, otherwise "Community". |

## Samples, not averages

TrueNAS only offers live usage as a stream. So each poll subscribes, takes one sample and unsubscribes: the sensors
show the usage at the moment of the poll, not an average over the minute, and a short burst between polls won't
show. If no sample arrives within 20 seconds, only the usage sensors go unavailable until the next poll.

## Values TrueNAS didn't send

Anything that isn't a number (text, `true`/`false`, NaN or infinity) counts as missing, and that one sensor shows
Unknown. A record TrueNAS sends in a shape the integration doesn't recognise (an app without a proper name, say) is
skipped; the rest of the poll goes on. Pool usage is Unknown when TrueNAS reports a size of 0.
