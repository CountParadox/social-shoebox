"""Repair Meta's text encoding.

Meta writes each UTF-8 byte as its own \\u00XX character, so "é" arrives as "Ã©". Only runs of
such characters that decode cleanly as UTF-8 are changed; everything else is left alone.
"""
import re

_RUN = re.compile("[\x80-\xff]+")


def _decode(match):
    raw = match.group().encode("latin-1")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as err:
        # Long captions are cut at a byte limit, which can split the last character.
        tail = raw[err.start:]
        if err.reason == "unexpected end of data" and any(b < 0xA0 for b in tail):
            return raw[: err.start].decode("utf-8")
        return match.group()


def fix(value):
    return _RUN.sub(_decode, value) if isinstance(value, str) else value


def deep_fix(value):
    if isinstance(value, str):
        return fix(value)
    if isinstance(value, list):
        return [deep_fix(v) for v in value]
    if isinstance(value, dict):
        return {fix(k): deep_fix(v) for k, v in value.items()}
    return value


def seconds(value):
    """Accept seconds, milliseconds or microseconds; return seconds, or 0 when unknown."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0
    if value <= 0:
        return 0
    while value > 1e11:
        value /= 1000
    return value
