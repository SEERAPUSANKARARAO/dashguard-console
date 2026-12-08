"""Low-level drawing surface: one full-canvas Agg axes whose data units are image pixels.

The axes spans the whole figure with ``xlim=(0, W)`` and ``ylim=(H, 0)``, so every coordinate used
by the widget code is an image coordinate (origin top-left) and the text boxes read back from
matplotlib only need a y flip. Only the DejaVu Sans files bundled with matplotlib are used.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

import matplotlib
import numpy as np
from matplotlib import patheffects
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Circle, FancyBboxPatch, Polygon, Rectangle
from matplotlib.text import Text
from PIL import Image

from dashguard.models import BBox, DashboardSpec, TextItem
from dashguard.render.palette import theme_palette

MIN_PX = 11.5  # smallest em-size (px) ever drawn; the contract requires >= 11 px
_FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
_FONT_FILES = {"normal": _FONT_DIR / "DejaVuSans.ttf", "bold": _FONT_DIR / "DejaVuSans-Bold.ttf"}
RC = {
    "text.hinting": "force_autohint",
    "text.hinting_factor": 8,
    "text.kerning_factor": 0,
    "text.antialiased": True,
    "path.snap": True,
}


class Painter:
    def __init__(self, spec: DashboardSpec):
        c = spec.canvas
        self.W, self.H, self.dpi = c.width, c.height, c.dpi
        self.pal = theme_palette(spec.theme.name)
        self.theme_name = spec.theme.name
        self.fs = min(max(spec.theme.font_scale, 0.8), 1.3)
        eps = 1e-6  # keep int(figsize * dpi) == canvas size despite float rounding
        self.fig = Figure(
            figsize=((self.W + eps) / self.dpi, (self.H + eps) / self.dpi),
            dpi=self.dpi,
            facecolor=self.pal["page"],
        )
        self.canvas = FigureCanvasAgg(self.fig)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, self.W)
        self.ax.set_ylim(self.H, 0)
        self.ax.axis("off")
        self.renderer = self.canvas.get_renderer()
        self.items: list[TextItem] = []
        self.widget_id: Optional[str] = None  # tag applied to texts drawn while a widget is active
        self._measure_cache: dict = {}

    # ------------------------------------------------------------------ fonts / text
    def sz(self, base_px: float) -> float:
        """Scale a base size by the theme's font scale, never below the legibility floor."""
        return max(MIN_PX, base_px * self.fs)

    def _font(self, weight: str, px: float) -> FontProperties:
        return FontProperties(fname=str(_FONT_FILES[weight]), size=px * 72.0 / self.dpi)

    def measure(self, s: str, px: float, weight: str = "normal") -> tuple[float, float]:
        """Pixel (width, height) of ``s`` (may contain newlines) as matplotlib will lay it out."""
        key = (s, round(px, 2), weight)
        if key not in self._measure_cache:
            t = Text(0, 0, s, fontproperties=self._font(weight, px), linespacing=1.15)
            t.set_figure(self.fig)
            bb = t.get_window_extent(self.renderer)
            self._measure_cache[key] = (bb.width, bb.height)
        return self._measure_cache[key]

    def descent(self, px: float, weight: str = "normal") -> float:
        """Descent (px below the baseline) of a line of text at this size."""
        return self.renderer.get_text_width_height_descent("lp", self._font(weight, px), False)[2]

    def fit(self, s: str, max_w: float, px: float, weight: str = "normal", min_px: float = MIN_PX,
            max_lines: int = 1) -> tuple[str, float]:
        """Return ``(text, px)`` that fits ``max_w``: shrink, then wrap (if allowed), then ellipsize."""
        max_w = max(max_w, 8.0)
        floor = max(min_px, px * 0.84) if max_lines > 1 else min_px
        p = px
        while p >= floor - 1e-9:
            if self.measure(s, p, weight)[0] <= max_w:
                return s, p
            p -= 0.5
        if max_lines > 1:
            p = px
            while p >= min_px - 1e-9:
                lines = self._wrap(s, max_w, p, weight, max_lines)
                if lines is not None:
                    return "\n".join(lines), p
                p -= 0.5
            lines = self._wrap(s, max_w, min_px, weight, max_lines, truncate=True)
            return "\n".join(lines), min_px
        return self._ellipsize(s, max_w, min_px, weight), min_px

    def _ellipsize(self, s: str, max_w: float, px: float, weight: str) -> str:
        if self.measure(s, px, weight)[0] <= max_w:
            return s
        while len(s) > 1 and self.measure(s.rstrip() + "…", px, weight)[0] > max_w:
            s = s[:-1]
        return s.rstrip() + "…"

    def _wrap(self, s: str, max_w: float, px: float, weight: str, max_lines: int,
              truncate: bool = False) -> Optional[list[str]]:
        lines, cur = [], ""
        for word in s.split():
            trial = f"{cur} {word}".strip()
            if self.measure(trial, px, weight)[0] <= max_w:
                cur = trial
            elif not cur:
                cur = self._ellipsize(word, max_w, px, weight)
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        if len(lines) > max_lines:
            if not truncate:
                return None
            tail = " ".join(lines[max_lines - 1:])
            lines = lines[: max_lines - 1] + [self._ellipsize(tail, max_w, px, weight)]
        if any(self.measure(ln, px, weight)[0] > max_w for ln in lines):
            return None if not truncate else [self._ellipsize(ln, max_w, px, weight) for ln in lines]
        return lines

    def text(self, x: float, y: float, s: str, px: float, color: str, weight: str = "normal",
             ha: str = "left", va: str = "center", rotation: float = 0, role: str = "",
             halo: Optional[str] = None, z: int = 6, record: bool = True) -> BBox:
        """Draw text anchored at image coords (x, y); record it in the text layer; return its bbox."""
        t = self.ax.text(x, y, s, fontproperties=self._font(weight, px), color=color, ha=ha, va=va,
                         rotation=rotation, rotation_mode="anchor", linespacing=1.15,
                         clip_on=False, zorder=z)
        if halo:
            t.set_path_effects([patheffects.withStroke(linewidth=3.0, foreground=halo)])
        bb = t.get_window_extent(self.renderer)
        bbox: BBox = (float(bb.x0), float(self.H - bb.y1), float(bb.x1), float(self.H - bb.y0))
        if record and s.strip():  # wrapped titles are recorded as one string (spaces for line breaks)
            self.items.append(TextItem(text=s.replace("\n", " "), widget_id=self.widget_id, role=role,
                                       bbox=bbox))
        return bbox

    # ------------------------------------------------------------------ shapes
    @staticmethod
    def _px_lw(px: float) -> float:
        return px * 72.0 / 100.0

    def rect(self, x0: float, y0: float, x1: float, y1: float, color: str, z: int = 1) -> None:
        """Crisp filled rectangle (use integer coords for pixel-exact edges)."""
        if x1 <= x0 or y1 <= y0:
            return
        self.ax.add_artist(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=color, edgecolor="none",
                                    linewidth=0, antialiased=False, zorder=z))

    def hline(self, x0: float, x1: float, y: float, color: str, h: int = 1, z: int = 1) -> None:
        self.rect(x0, y, x1, y + h, color, z)

    def vline(self, x: float, y0: float, y1: float, color: str, w: int = 1, z: int = 1) -> None:
        self.rect(x, y0, x + w, y1, color, z)

    def rrect(self, x0: float, y0: float, x1: float, y1: float, fill: str, edge: Optional[str] = None,
              edge_px: float = 1.0, radius: float = 8.0, z: int = 1) -> None:
        inset = edge_px / 2.0 if edge else 0.0
        r = max(0.0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2) - inset)
        self.ax.add_artist(FancyBboxPatch(
            (x0 + inset, y0 + inset), x1 - x0 - 2 * inset, y1 - y0 - 2 * inset,
            boxstyle=f"round,pad=0,rounding_size={r}", facecolor=fill,
            edgecolor=edge if edge else "none", linewidth=self._px_lw(edge_px) if edge else 0,
            zorder=z))

    def circle(self, cx: float, cy: float, r: float, fill: str, edge: Optional[str] = None,
               edge_px: float = 0.0, z: int = 4) -> None:
        self.ax.add_artist(Circle((cx, cy), r, facecolor=fill, edgecolor=edge or "none",
                                 linewidth=self._px_lw(edge_px) if edge else 0, zorder=z))

    def polygon(self, pts: list[tuple[float, float]], fill: str, edge: Optional[str] = None,
                edge_px: float = 0.0, z: int = 4) -> None:
        self.ax.add_artist(Polygon(pts, closed=True, facecolor=fill, edgecolor=edge or "none",
                                  linewidth=self._px_lw(edge_px) if edge else 0,
                                  joinstyle="round", zorder=z))

    def polyline(self, xs, ys, color: str, width_px: float, z: int = 3, clip: Optional[BBox] = None):
        (ln,) = self.ax.plot(list(xs), list(ys), color=color, linewidth=self._px_lw(width_px),
                             solid_capstyle="round", solid_joinstyle="round", zorder=z)
        if clip is not None:
            x0, y0, x1, y1 = clip
            clip_rect = Rectangle((x0, y0), x1 - x0, y1 - y0, transform=self.ax.transData,
                                  facecolor="none", edgecolor="none")
            ln.set_clip_path(clip_rect)
        return ln

    def thin_line(self, p0: tuple[float, float], p1: tuple[float, float], color: str,
                  width_px: float = 1.0, z: int = 2) -> None:
        self.ax.plot([p0[0], p1[0]], [p0[1], p1[1]], color=color,
                     linewidth=self._px_lw(width_px), solid_capstyle="butt", zorder=z)

    # ------------------------------------------------------------------ output
    def to_png_bytes(self) -> bytes:
        """Render and encode: RGB, fixed compression, no ancillary chunks (byte-deterministic)."""
        self.canvas.draw()
        buf = np.asarray(self.canvas.buffer_rgba())
        img = Image.fromarray(np.ascontiguousarray(buf[:, :, :3]))
        out = io.BytesIO()
        img.save(out, format="PNG", compress_level=6, optimize=False)
        return out.getvalue()
