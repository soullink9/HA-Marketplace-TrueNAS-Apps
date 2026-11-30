# Security

## Reporting a vulnerability

Please report a vulnerability privately: use **Report a vulnerability** on the repository's
[Security tab](https://github.com/soullink9/HA-Marketplace-TrueNAS-Apps/security). Never open a public issue for it.

Include what's affected, how to reproduce it, and what someone could do with it. You'll get an answer there.

## Supported versions

Only the latest release gets fixes, as it only supports the latest Home Assistant. A fix ships as a normal release,
and the changelog credits the reporter if they'd like.

## What is in scope

The integration itself (`custom_components/truenas_apps/`), and this repository's workflows and scripts. Problems in
TrueNAS or Home Assistant belong with those projects. [Privacy](docs/Privacy.md#security) describes how the API key
and the connection are protected.
