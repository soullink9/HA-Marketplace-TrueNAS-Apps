REDACTED = "**REDACTED**"


def async_redact_data(data, to_redact):  # same behaviour as Home Assistant's: every level, lists included
    if isinstance(data, list):
        return [async_redact_data(item, to_redact) for item in data]
    if not isinstance(data, dict):
        return data
    return {k: REDACTED if k in to_redact else async_redact_data(v, to_redact) for k, v in data.items()}
