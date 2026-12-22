# Dashboards and Automations

Everything here uses Home Assistant's built-in cards and automations: nothing to install from the Marketplace, no
custom cards, no JavaScript.

## System Information card

A card that looks like the **System Information** panel in TrueNAS, plus a few counts from this integration. It's a
plain **Markdown** card that reads the attributes of the `update.truenas` entity.

It shows platform, edition, version (with the release codename if TrueNAS reports one), hostname, whether a system
update is waiting, how many apps are running out of the total, and how many app updates are pending.

To add it: edit a dashboard, **Add card → Manual**, and paste this.

```yaml
type: markdown
title: System Information
content: >
  {% set u = 'update.truenas' %}

  {% set v = state_attr(u, 'installed_version') %}

  {% set name = state_attr(u, 'version_name') %}

  {% set ents = integration_entities('truenas_apps') %}

  {% set apps = ents | select('match', 'switch.') | list %}

  {% set app_updates = ents | select('match', 'update.') | reject('eq', u) |
  select('is_state', 'on') | list %}

  | | |

  |:--|:--|

  | **Platform** | {{ state_attr(u, 'platform') or '—' }} |

  | **Edition** | {{ state_attr(u, 'edition') or '—' }} |

  | **Version** | {{ (v ~ (' - ' ~ name if name else '')) if v else '—' }} |

  | **Hostname** | {{ state_attr(u, 'hostname') or '—' }} |

  | **System update** | {% if is_state(u, 'on') %}⬆️ {{ state_attr(u,
  'latest_version') }} available{% else %}✅ Up to date{% endif %} |

  | **Apps** | {{ apps | select('is_state', 'on') | list | count }} running / {{
  apps | count }} total |

  | **App updates** | {{ app_updates | count }} pending |
```

- The card assumes the system update entity is `update.truenas`. If yours is named differently, change the
  `{% set u = 'update.truenas' %}` line at the top.
- Uptime isn't shown because the integration doesn't expose it.
- If the API key can't read system information, platform, edition, version name and hostname show `—`.

## A card for one app

An **Entities** card with an app's controls and figures (replace `plex` with your app's name):

```yaml
type: entities
title: Plex
entities:
  - switch.plex
  - sensor.plex_status
  - sensor.plex_cpu_usage
  - sensor.plex_memory_usage
  - button.plex_restart
  - update.plex
```

## Automation: send the last log lines when an app crashes

Uses the **Get app logs** action ([Entities](Entities.md#app-logs-the-get-app-logs-action)). Change `plex` and the
notify action to yours.

```yaml
alias: Plex crashed
triggers:
  - trigger: state
    entity_id: sensor.plex_status
    to: crashed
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

## Automation: tell me when a pool has a problem

```yaml
alias: Pool problem
triggers:
  - trigger: state
    entity_id: binary_sensor.truenas_tank_health
    to: "on"
actions:
  - action: notify.notify
    data:
      title: "TrueNAS pool tank: {{ state_attr('binary_sensor.truenas_tank_health', 'status') }}"
      message: "{{ state_attr('binary_sensor.truenas_tank_health', 'detail') or 'Check the pool in TrueNAS.' }}"
```

## Automation: tell me when a pool is nearly full

```yaml
alias: Pool nearly full
triggers:
  - trigger: numeric_state
    entity_id: sensor.truenas_tank_usage
    above: 85
actions:
  - action: notify.notify
    data:
      message: "The tank pool is {{ states('sensor.truenas_tank_usage') }} % full."
```
