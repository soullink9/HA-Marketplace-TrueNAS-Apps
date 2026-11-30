"""Reads the integration's translations/en.json the way Home Assistant does, for the tests.

Home Assistant names an entity from ``entity.<platform>.<translation_key>.name`` (with its placeholders filled in)
and shows an error from ``exceptions.<translation_key>.message``. The stand-ins in ``stubs/`` and the tests use these
functions to get the same text, so a missing or misspelt key fails a test instead of showing a blank in the UI.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "truenas_apps"
EN = json.loads((INTEGRATION / "translations" / "en.json").read_text())
ICONS = json.loads((INTEGRATION / "icons.json").read_text())


def platform_of(entity):
    """The platform an entity belongs to ("sensor", "button", ...): the module its class is defined in."""
    return type(entity).__module__.rsplit(".", 1)[-1]


def entity_name(entity):
    """The entity's own name as Home Assistant shows it (None: it's named after its device)."""
    own_classes = [c for c in type(entity).__mro__ if c.__module__.startswith("custom_components.")]
    if "_attr_name" in vars(entity) or any("_attr_name" in vars(c) for c in own_classes):
        return entity._attr_name
    key = entity._attr_translation_key
    template = EN["entity"][platform_of(entity)][key]["name"]
    return template.format(**(getattr(entity, "_attr_translation_placeholders", None) or {}))


def entity_icon(entity):
    """The entity's default icon from icons.json."""
    return ICONS["entity"][platform_of(entity)][entity._attr_translation_key]["default"]


def exception_message(key, placeholders):
    """The text Home Assistant shows for an error raised with ``translation_key=key``."""
    return EN["exceptions"][key]["message"].format(**(placeholders or {}))
