class HomeAssistantError(Exception):
    def __init__(self, *args, translation_domain=None, translation_key=None, translation_placeholders=None):
        super().__init__(*args)
        self.translation_domain, self.translation_key = translation_domain, translation_key
        self.translation_placeholders = translation_placeholders or {}

    def __str__(self):  # Home Assistant shows the translated message; the tests read it from en.json the same way
        if self.translation_key and not self.args:
            from translations import exception_message

            return exception_message(self.translation_key, self.translation_placeholders)
        return super().__str__()


class ConfigEntryAuthFailed(HomeAssistantError):
    pass


class ConfigEntryNotReady(HomeAssistantError):
    pass


class ServiceValidationError(HomeAssistantError):
    pass
