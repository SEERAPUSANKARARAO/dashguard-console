"""Theme palettes and colour names (single source of truth for colour words).

Other modules import ``COLOR_NAMES`` / ``STATUS_COLOR_NAMES`` from here.

* Series slots ``s1..s4`` are blue / orange / pink / cyan in every theme (hex values differ per
  theme so that each one keeps contrast against its surface).  The four hues were picked with the
  dataviz validator (distinct under normal vision, CVD separation >= 6 with direct labels as the
  secondary channel) and deliberately avoid the words green / amber / red, which belong to the
  status lights, so a colour word is never ambiguous within one dashboard.
* ``style_seed`` never changes which colour a slot has, so ``COLOR_NAMES[theme][slot]`` is valid
  for every spec of that theme.
"""
from __future__ import annotations

from typing import Optional

SLOTS: tuple[str, ...] = ("s1", "s2", "s3", "s4")
STATUS_STATES: tuple[str, ...] = ("ok", "warn", "alert")

STATUS_COLOR_NAMES: dict[str, str] = {"ok": "green", "warn": "amber", "alert": "red"}
_SERIES_NAMES = {"s1": "blue", "s2": "orange", "s3": "pink", "s4": "cyan"}
COLOR_NAMES: dict[str, dict[str, str]] = {
    t: dict(_SERIES_NAMES) for t in ("light", "dark", "contrast", "warm")
}

# Theme fields
#   page/card/border: backgrounds; ink/ink2: primary/secondary text; grid/axis: chart chrome
#   band/band_ink/band_ink2: dashboard header; head_fill/row_alt/total_fill: table fills
#   series: s1..s4; status: ok/warn/alert light colours; light_ring: outline of status lights
THEMES: dict[str, dict] = {
    "light": dict(
        page="#eceff4", card="#ffffff", border="#d3d9e2", border_px=1,
        ink="#1b2430", ink2="#566274", grid="#e3e8ef", axis="#aab4c2",
        band="#17233b", band_ink="#ffffff", band_ink2="#b9c4d8",
        head_fill="#f1f4f8", row_alt="#f8fafc", total_fill="#e8edf4",
        series=dict(s1="#1d4ed8", s2="#d9600a", s3="#db2777", s4="#0891b2"),
        status=dict(ok="#12a05a", warn="#f6b100", alert="#c4162a"),
        light_ring="#ffffff",
    ),
    "dark": dict(
        page="#0e131b", card="#1a2130", border="#2c3649", border_px=1,
        ink="#e8edf5", ink2="#9ba8bc", grid="#2a3344", axis="#56637b",
        band="#0a0e15", band_ink="#f1f4f9", band_ink2="#8794ab",
        head_fill="#232c40", row_alt="#1e2638", total_fill="#27324a",
        series=dict(s1="#4a7df0", s2="#f58a2e", s3="#ee6aa7", s4="#22c0cf"),
        status=dict(ok="#2fbf71", warn="#ffc21a", alert="#ef3340"),
        light_ring="#1a2130",
    ),
    "contrast": dict(
        page="#d9d9d9", card="#ffffff", border="#000000", border_px=2,
        ink="#000000", ink2="#262626", grid="#c2c2c2", axis="#000000",
        band="#000000", band_ink="#ffffff", band_ink2="#e0e0e0",
        head_fill="#e6e6e6", row_alt="#f4f4f4", total_fill="#d4d4d4",
        series=dict(s1="#0a3fd0", s2="#d45500", s3="#c71585", s4="#00789a"),
        status=dict(ok="#00803a", warn="#ffb000", alert="#b00020"),
        light_ring="#000000",
    ),
    "warm": dict(
        page="#f1e8d6", card="#fffaf1", border="#dfcfb0", border_px=1,
        ink="#33261a", ink2="#6b5843", grid="#ebe0cb", axis="#b9a789",
        band="#6a3f1f", band_ink="#fff8ec", band_ink2="#e2cdb0",
        head_fill="#f6ecda", row_alt="#fbf3e5", total_fill="#efe1c6",
        series=dict(s1="#1d4ed8", s2="#d9600a", s3="#d02a78", s4="#0891b2"),
        status=dict(ok="#2f9e55", warn="#f2b000", alert="#c4202a"),
        light_ring="#fffaf1",
    ),
}


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def theme_palette(name: str) -> dict:
    """Palette dict of a theme (falls back to light for unknown names)."""
    return THEMES.get(name, THEMES["light"])


def series_color(theme: str, slot: str) -> str:
    """Hex colour of palette slot ``s1..s4`` (unknown slots fall back to s1)."""
    series = theme_palette(theme)["series"]
    return series.get(slot, series["s1"])


def color_name(theme: str, slot: str, style_seed: Optional[int] = None) -> str:
    """Colour word of a series slot. ``style_seed`` is accepted for API symmetry and ignored."""
    return COLOR_NAMES.get(theme, COLOR_NAMES["light"]).get(slot, "blue")


def status_color(theme: str, state: str) -> str:
    return theme_palette(theme)["status"].get(state, theme_palette(theme)["status"]["ok"])
