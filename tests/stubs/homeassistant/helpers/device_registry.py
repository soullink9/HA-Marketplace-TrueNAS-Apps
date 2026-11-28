from dataclasses import dataclass, field


@dataclass(kw_only=True)
class DeviceInfo:  # a dataclass since 2026.11 (no longer a dict); unknown fields raise TypeError
    identifiers: set = field(default_factory=set)
    name: str | None = None
    manufacturer: str | None = None


class DeviceEntry:
    def __init__(self, identifiers, config_entries=()):
        self.identifiers = identifiers
        self.config_entries = set(config_entries)


class _Registry:
    def __init__(self, hass):
        self.hass = hass

    def async_get(self, device_id):
        return self.hass.devices.get(device_id)


def async_get(hass):
    return _Registry(hass)
