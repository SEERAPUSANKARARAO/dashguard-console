"""Colour words for colour questions.

The canonical source is ``dashguard.render.palette`` (``COLOR_NAMES``, ``STATUS_COLOR_NAMES``).
It is imported lazily on every call; the fallback table below keeps this package importable (and
testable) when the render package is missing or incomplete.
"""
from __future__ import annotations

SERIES_SLOTS = ("s1", "s2", "s3", "s4")
STATUS_STATES = ("ok", "warn", "alert")

_FALLBACK_SERIES = {"s1": "blue", "s2": "orange", "s3": "pink", "s4": "cyan"}
_FALLBACK_STATUS = {"ok": "green", "warn": "amber", "alert": "red"}


def _tables() -> tuple[dict, dict]:
    """(COLOR_NAMES, STATUS_COLOR_NAMES); tests may monkeypatch this function."""
    try:
        from dashguard.render.palette import COLOR_NAMES, STATUS_COLOR_NAMES

        return COLOR_NAMES, STATUS_COLOR_NAMES
    except Exception:  # render not available yet: fall back to the documented table
        return {}, _FALLBACK_STATUS


def color_name(theme: str, slot: str) -> str | None:
    """Colour word of a series slot in a theme, or None if unknown."""
    names, _ = _tables()
    table = names.get(theme) or names.get("light") or _FALLBACK_SERIES
    return table.get(slot)


def color_options(theme: str) -> list[str]:
    """Distinct colour words of slots s1..s4 in slot order (answer options for colour questions)."""
    out: list[str] = []
    for slot in SERIES_SLOTS:
        n = color_name(theme, slot)
        if n and n not in out:
            out.append(n)
    return out


def status_color_name(state: str) -> str:
    _, status = _tables()
    return status[state]


def status_options() -> list[str]:
    """Light colour words in ok, warn, alert order."""
    return [status_color_name(s) for s in STATUS_STATES]
