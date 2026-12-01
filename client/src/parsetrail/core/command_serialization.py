"""Canonical command serialization without copying immutable model graphs."""

import json
from dataclasses import fields, is_dataclass
from functools import lru_cache


@lru_cache(maxsize=256)
def command_field_descriptors(record_type):
    """Cache trusted class metadata, never profile values or proof instances."""
    return fields(record_type)


def command_fields(record, *, exclude=()):
    optional = dict(getattr(type(record), "__command_optional_defaults__", ()))
    return {
        field.name: getattr(record, field.name)
        for field in command_field_descriptors(type(record))
        if field.name not in exclude
        and not (
            field.name in optional
            and type(getattr(record, field.name)) is type(optional[field.name])
            and getattr(record, field.name) == optional[field.name]
        )
    }


def command_json_default(value):
    if is_dataclass(value) and not isinstance(value, type):
        return command_fields(value)
    # Preserve the command format's typed-date and other scalar rendering.
    return str(value)


def command_payload(record):
    """Materialize the existing JSON request shape once, without deepcopy first."""
    return json.loads(json.dumps(record, sort_keys=True, default=command_json_default))
