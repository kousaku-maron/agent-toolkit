"""Checks of the JSON a worker gives and of what the verifier logs hold.

Python standard library only.
"""
from __future__ import annotations

from crazy_diamond import TriageError

MAX_FIELD_CHARS = 110


def as_object(value, where, required, optional=()):
    if not isinstance(value, dict):
        raise TriageError(f"{where}: must be an object")
    unknown = sorted(set(value) - set(required) - set(optional))
    if unknown:
        raise TriageError(f"{where}: unknown key(s): {', '.join(unknown)}")
    missing = [key for key in required if key not in value]
    if missing:
        raise TriageError(f"{where}: missing key(s): {', '.join(missing)}")
    return value


def as_list(value, where, least=0, most=None):
    if not isinstance(value, list):
        raise TriageError(f"{where}: must be a list")
    if len(value) < least or (most is not None and len(value) > most):
        raise TriageError(f"{where}: must have {least}{f' to {most}' if most else ' or more'} items, got {len(value)}")
    return value


def as_text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise TriageError(f"{where}: must be a non-empty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise TriageError(f"{where}: holds half a character, which UTF-8 cannot save") from None
    return value.strip()


def as_line(value, where):
    text = as_text(value, where)
    if any(ch in text for ch in "\n\r\x00"):
        raise TriageError(f"{where}: must be one line")
    return text


def as_texts(value, where, least=0, most=None):
    return [as_text(item, f"{where}[{i}]") for i, item in enumerate(as_list(value, where, least, most))]


def as_count(value, where):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TriageError(f"{where}: must be a whole number of 1 or more, got {value!r}")
    return value


def too_long(text, where, rest):
    """The problem with a text a command got, or None. Only what a command gets has the limit: logs hold older and
    generated reasons of any length."""
    length = len(text.strip()) if isinstance(text, str) else 0
    if length <= MAX_FIELD_CHARS:
        return None
    return f"{where}: at most {MAX_FIELD_CHARS} characters, got {length}; put the rest in {rest}"
