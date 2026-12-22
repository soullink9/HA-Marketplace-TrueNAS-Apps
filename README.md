# Disclosure

This project was primarily created for personal use and for my family. While I may provide updates, they are not guaranteed. However, if you've stumbled upon this and find it interesting, feel free to download and use it. I had a great time building this and hope you enjoy it.

Note: Built with the assistance of Claude.ai. I'm putting it here now so you don't have to hunt for it below.

<p align="center">
  <img src="docs/images/logo.png" alt="soullink9 logo" width="200">
</p>

# TrueNAS Apps (TNA)

Your TrueNAS Docker apps in Home Assistant: see which are running and what they use, start, stop and restart them, read their logs, and get app and system updates in the Updates list. For anyone who runs apps on TrueNAS 25.10 or newer and wants to watch and control them from Home Assistant.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=soullink9&repository=HA-Marketplace-TrueNAS-Apps&category=integration)

[![Open your Home Assistant instance and start setting up TNA.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=truenas_apps)

- **One device per app** (not per container), with the app's own icon on its update entity.
- **A status sensor** per app: running, stopped, crashed, deploying or stopping.
- **CPU, memory and network sensors** per app (received and sent; the network ones are off until you enable them).
- **Get app logs**, an action that returns an app's latest log lines to scripts and automations. Logs are never stored.
- **An on/off switch**, plus **Restart** and **Force recreate** buttons, for every app.
- **App updates** in **Settings → Updates**, with an Install button that upgrades the app, what's new in the version (when TrueNAS has a changelog) and a progress bar.
- **A link to each app's own web page** on its device page (**Visit**), when the app has one.
- **A TrueNAS device** with a usage sensor and a health warning for every storage pool, plus CPU, memory, ZFS cache and per-interface network sensors for the system as a whole.
- **A TrueNAS system update entity** that tells you when an update exists. It cannot install it: updating the operating system should be done in TrueNAS, after a backup.
- **Tidy clean-up:** apps and pools you remove from TrueNAS disappear from Home Assistant after the next poll, and new ones appear without a restart.
- Setup, reconfigure and re-authentication are done entirely in the UI, with no YAML or extra packages. All it needs is an API key you make in TrueNAS. Newer TrueNAS releases announce themselves on the network, so Home Assistant offers to set them up.
- Built to Home Assistant's [integration quality scale](https://www.home-assistant.io/docs/quality_scale/) **Platinum** tier: fully typed and async, tested on a real Home Assistant. [quality_scale.yaml](custom_components/truenas_apps/quality_scale.yaml) shows how each rule is met.

Everything appears on the app devices and the **TrueNAS** device under **Settings → Devices & services → TrueNAS Apps**. The controls really start, stop and upgrade your apps, so think about who can use them in your Home Assistant.

## Install

**Needs:** Home Assistant 2026.11 or newer, and TrueNAS 25.10 (Goldeye) or newer, which has the Docker-based Apps.

1. **Download.** Install **TrueNAS Apps** from the Marketplace (**Settings → Marketplace**; no restart needed for a first install), or copy the [`custom_components/truenas_apps`](custom_components/truenas_apps) folder into `/config/custom_components/` and restart Home Assistant.
2. **Add the integration.** **Settings → Devices & services → Add integration → TrueNAS Apps** (or press the second button above).
3. **Configure.** Enter the TrueNAS hostname or IP, an API key you make in TrueNAS (user menu in the top right → **API Keys** → **Add**), and whether to verify the SSL certificate (on by default). [Settings](docs/Settings.md) explains each one.

## Documentation

The other pages here cover everything else:

| Page | What's in it |
|---|---|
| [Installation](docs/Installation.md) | What it needs, the Marketplace, installing by hand, the API key, adding, updating and removing. |
| [Settings](docs/Settings.md) | Every setting on the setup and Reconfigure forms, and how to choose them. |
| [Entities](docs/Entities.md) | Every entity, what each button does, the Get app logs action, and how updates behave. |
| [Dashboards and Automations](docs/Dashboards-and-Automations.md) | A System Information card made from a built-in card, and example automations. |
| [How the Numbers Work](docs/How-the-Numbers-Work.md) | Where each value comes from and how it's worked out. |
| [Troubleshooting](docs/Troubleshooting.md) | Debug logging, diagnostics, common problems and what the messages mean. |
| [Privacy](docs/Privacy.md) | Every request it makes, the no-telemetry rule, and how the API key is protected. |
| [Development](docs/Development.md) | The file map, how a poll works, the tests and the release files. |

## Privacy and Security

No accounts, no cloud and no tracking. The integration talks only to the TrueNAS address you enter, over an encrypted websocket, and sends it only your API key (to log in) and its requests for app, pool and system data and app actions. The API key is stored in Home Assistant's own configuration storage and never appears in its logs or in the diagnostics download. There is no telemetry anywhere in this project, and its CI turns off the GitHub CLI's opt-out telemetry. See [Privacy](docs/Privacy.md) and [SECURITY.md](SECURITY.md).

## Contributing

Bug reports and pull requests are welcome: [open an issue](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/issues/new/choose). [Development](docs/Development.md) covers how the code is laid out, and [CONTRIBUTING.md](CONTRIBUTING.md) how to check and release a change.

## Credits

- **TrueNAS**, the service this integration talks to, through its own API ([TrueNAS API documentation](https://www.truenas.com/docs/scale/25.10/api/)). No TrueNAS code or data is included here.

TrueNAS is a trademark of iXsystems, Inc. This project is not made by, affiliated with or endorsed by iXsystems or Home Assistant.

The icon is original artwork made for this project. It is not the TrueNAS logo.

Everything else was written for this project, with help from Claude, Anthropic's AI model.

## License

[MIT License](custom_components/truenas_apps/LICENSE). You may use, copy, change and share this integration freely, as long as you keep the copyright notice.
