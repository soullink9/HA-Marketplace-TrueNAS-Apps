from enum import StrEnum


def callback(f):
    return f


class SupportsResponse(StrEnum):
    NONE = "none"
    OPTIONAL = "optional"
    ONLY = "only"


ServiceResponse = dict | None


class ServiceCall:
    def __init__(self, hass, domain, service, data):
        self.hass, self.domain, self.service, self.data = hass, domain, service, data


class _Services:
    def __init__(self):
        self.registered = {}

    def has_service(self, domain, service):
        return (domain, service) in self.registered

    def async_register(self, domain, service, handler, schema=None, supports_response=SupportsResponse.NONE):
        self.registered[(domain, service)] = (handler, schema, supports_response)

    async def async_call(self, hass, domain, service, data):
        handler, schema, _ = self.registered[(domain, service)]
        defaults = {k: k.default for k in schema.schema if getattr(k, "default", None) is not None}
        return await handler(ServiceCall(hass, domain, service, defaults | data))


class _CE:
    def __init__(self):
        self.reloads = []
        self.entries = {}

    def async_get_entry(self, entry_id):
        return self.entries.get(entry_id)

    def async_schedule_reload(self, eid):
        self.reloads.append(eid)

    async def async_forward_entry_setups(self, entry, platforms):
        pass

    async def async_unload_platforms_or_raise(self, entry, platforms):
        pass


class HomeAssistant:
    def __init__(self):
        self.config_entries = _CE()
        self.session = None
        self.notifications = {}
        self.services = _Services()
        self.devices = {}  # device id -> DeviceEntry, for helpers.device_registry
