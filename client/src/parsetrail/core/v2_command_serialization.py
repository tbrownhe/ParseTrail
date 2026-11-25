"""Canonical command serialization without copying immutable model graphs."""

import json
from dataclasses import fields, is_dataclass


def command_fields(record, *, exclude=()):
    return {field.name: getattr(record, field.name) for field in fields(record) if field.name not in exclude}


def command_json_default(value):
    if is_dataclass(value) and not isinstance(value, type):
        return command_fields(value)
    # Preserve the command format's typed-date and other scalar rendering.
    return str(value)


def command_payload(record):
    """Materialize the existing JSON request shape once, without deepcopy first."""
    return json.loads(json.dumps(record, sort_keys=True, default=command_json_default))
