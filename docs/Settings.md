# Settings

Everything is set in the UI. The setup form asks for three things; the same form comes back as **Reconfigure**
(**Settings → Devices & services → TrueNAS Apps → ⋮ → Reconfigure**) and, with only the API key, when TrueNAS
rejects the saved key. There is no separate Configure form: nothing else needs choosing.

| Option | Default | What it does |
|---|---|---|
| **Host** | none | The hostname or IP address of your TrueNAS, with `:port` if it doesn't answer HTTPS on 443. Examples: `truenas.local`, `192.168.1.10`, `192.168.1.10:8443`, `fd00::10`, `[fd00::10]:8443`. Just the name or address: no `https://`, path, `user@` or IPv6 zone (`%eth0`). |
| **API key** | none | A key made in TrueNAS (user menu in the top right → **API Keys** → **Add**). On Reconfigure the field starts empty; leave it empty to keep the saved key. |
| **Verify SSL certificate** | on | Whether Home Assistant checks that TrueNAS's certificate is one it trusts, for the name you entered as the host. |

## Choosing the host

Use the address Home Assistant can reach TrueNAS at. If you turn certificate checking on, use the name that's on
TrueNAS's certificate (for example `nas.example.com`), not its IP address. The integration doesn't follow
redirects, so enter the final address: if TrueNAS's web UI is on another port, include it.

## Choosing the API key

The simplest choice is a key for an administrator account. A key with fewer rights works too; what each part needs
is listed in [Installation](Installation.md#2-make-an-api-key-in-truenas). Entities the key may not read show as
unavailable, and a control it may not use fails with an error.

## Verify SSL certificate

Leave it **on** when TrueNAS has a certificate Home Assistant trusts (for example one from Let's Encrypt, in TrueNAS
under **Credentials → Certificates**). Out of the box TrueNAS uses a self-signed certificate, which always fails
the check, so setup then says "TrueNAS's certificate couldn't be verified".

Turning it **off** still encrypts the connection, but Home Assistant can no longer tell whether it's really talking
to your TrueNAS: a device on your network that poses as TrueNAS could capture the API key and use it to control your
apps. While it's off, Home Assistant shows a repair under **Settings → Repairs** and logs a warning each time the
integration starts. [Privacy](Privacy.md#security)
has more.

Entries set up before version 1.4.0 keep the setting they were saved with (off, unless you changed it): turn it on
with Reconfigure once TrueNAS has a trusted certificate.

## Fixed settings

These aren't adjustable, because the defaults suit every TrueNAS:

| Setting | Value | Why |
|---|---|---|
| How often it polls | once a minute | Fast enough to see changes, light on TrueNAS. Each poll is one short connection. |
| Longest a poll may take | 90 seconds | A hung TrueNAS can't hold Home Assistant up; the next poll tries again. |
| Longest an app action may run | 30 minutes | Upgrades can take a while; after that the app is released for new actions. |
