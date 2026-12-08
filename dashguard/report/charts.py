"""Deterministic matplotlib charts rendered to self-contained, theme-aware inline SVG.

Style (one system for every figure): thin marks, 2px lines, hairline solid recessive grid, 4px rounded
data-ends on bars, 2px surface ring on dots, legend whenever there are >= 2 series, text in text
inks (never in series colours), categorical hues in a fixed order (colour follows the entity), one-hue
sequential ramp for accuracy heatmaps. Palette values come from the dataviz reference palette.

Every colour is written as a CSS custom property with a light fallback (``var(--dg-s1, #257de0)``),
so one SVG is correct in light and dark mode; the page (or the standalone SVG file) defines the
variables. Output is byte-identical for identical inputs: fonts are not embedded, ids are salted,
no dates or versions are written.
"""
from __future__ import annotations

import io
import re
from typing import Any, Optional, Sequence

import matplotlib

matplotlib.use("Agg")
from matplotlib import rc_context  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import PathPatch, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402

# --------------------------------------------------------------------------- #
# tokens: name -> (light, dark). The SENTINEL used while drawing is the light hex unless given.
# --------------------------------------------------------------------------- #
_NAMED: dict[str, tuple[str, str]] = {
    "ink": ("#191919", "#efefef"),
    "ink2": ("#666666", "#9c9c9c"),
    "grid": ("#e7e7e7", "#303030"),
    "axis": ("#c2c2c2", "#474747"),
    "surface": ("#ffffff", "#191919"),
    "gray": ("#a8adb5", "#6b7280"),
    "s1": ("#257de0", "#338ced"),  # blue
    "s2": ("#f47230", "#e76624"),  # orange
    "s3": ("#00b894", "#00a888"),  # aqua
    "s4": ("#f2a600", "#d28e05"),  # yellow
    "s5": ("#ee7fac", "#e24d8b"),  # magenta
    "s6": ("#008a17", "#0aac23"),  # green
    "s7": ("#6a4ce2", "#9887ef"),  # violet
    "s8": ("#ec4647", "#eb6263"),  # red
}
# 7-step one-hue (blue) sequential ramp. Light: low=light. Dark: low=dark (recedes into the surface).
_SEQ_LIGHT = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
_SEQ_DARK = ["#16324f", "#0f4a96", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"]
_SEQ_TXT_LIGHT = ["#191919", "#191919", "#191919", "#ffffff", "#ffffff", "#ffffff", "#ffffff"]
_SEQ_TXT_DARK = ["#ffffff", "#ffffff", "#ffffff", "#ffffff", "#0b0b0b", "#0b0b0b", "#0b0b0b"]

TOKENS: dict[str, dict[str, str]] = {}  # sentinel hex -> {"var","light","dark"}


def _register(name: str, light: str, dark: str, sentinel: Optional[str] = None) -> str:
    s = (sentinel or light).lower()
    if s in TOKENS and TOKENS[s]["var"] != f"--dg-{name}":
        raise ValueError(f"sentinel collision for {name}: {s}")
    TOKENS[s] = {"var": f"--dg-{name}", "light": light, "dark": dark}
    return s


NAME_TO_SENTINEL: dict[str, str] = {n: _register(n, *v) for n, v in _NAMED.items()}
SEQ_FILL: list[str] = [_register(f"seq{i}", _SEQ_LIGHT[i], _SEQ_DARK[i]) for i in range(7)]
SEQ_TEXT: list[str] = [
    _register(f"seqt{i}", _SEQ_TXT_LIGHT[i], _SEQ_TXT_DARK[i], sentinel=f"#0a0a{i}0") for i in range(7)
]


def c(name: str) -> str:
    return NAME_TO_SENTINEL[name]


def css_variables() -> str:
    """CSS defining every token: light by default, dark by OS setting, either forced by data-theme."""
    light = "".join(f"{t['var']}:{t['light']};" for t in TOKENS.values())
    dark = "".join(f"{t['var']}:{t['dark']};" for t in TOKENS.values())
    return (f":root{{{light}}}\n"
            f"@media (prefers-color-scheme: dark){{:root:where(:not([data-theme=\"light\"])){{{dark}}}}}\n"
            f":root[data-theme=\"dark\"]{{{dark}}}\n")


FONT_STACK = "system-ui, -apple-system, 'Segoe UI', Roboto, 'DejaVu Sans', sans-serif"

RC = {
    "font.family": "DejaVu Sans",
    "font.size": 9,
    "svg.fonttype": "none",
    "svg.hashsalt": "dashguard-report",
    "axes.linewidth": 0.8,
    "axes.unicode_minus": True,
    "figure.dpi": 100,
}
W_IN = 9.0  # all figures are 9in wide (648pt viewBox) and scale to the column
FS = 8.6  # tick/label size


def entity_colors(entities: Sequence[str]) -> dict[str, str]:
    """Stable categorical colour per entity (sorted order -> s1..s8, never cycled; extras are gray)."""
    out: dict[str, str] = {}
    for i, e in enumerate(sorted(set(entities))):
        out[e] = c(f"s{i + 1}") if i < 8 else c("gray")
    return out


class Chart:
    """A finished figure: inline SVG plus alt text. ``standalone()`` adds theme CSS for .svg files."""

    def __init__(self, svg: str, alt: str, name: str = ""):
        self.svg, self.alt, self.name = svg, alt, name

    def standalone(self) -> str:
        style = f"<style>{css_variables()}</style>"
        return '<?xml version="1.0" encoding="utf-8"?>\n' + re.sub(r"(<svg[^>]*>)", r"\1" + style, self.svg, count=1)


# --------------------------------------------------------------------------- #
# figure plumbing
# --------------------------------------------------------------------------- #
def _new_fig(h_in: float) -> Figure:
    fig = Figure(figsize=(W_IN, max(h_in, 1.0)))
    fig.patch.set_alpha(0)
    return fig


def _ax(fig: Figure, x: float, y: float, w: float, h: float):
    """Axes at inches (x from left, y from TOP)."""
    W, H = fig.get_size_inches()
    ax = fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H])
    ax.set_facecolor("none")
    ax.patch.set_alpha(0)
    return ax


def _style(ax, grid: str = "x", baseline: bool = True) -> None:
    for side in ("top", "right", "left", "bottom"):
        ax.spines[side].set_visible(False)
    ax.tick_params(length=0, labelsize=FS, colors=c("ink2"), pad=5)
    ax.set_axisbelow(True)
    if grid:
        ax.grid(axis=grid, color=c("grid"), linewidth=0.8, linestyle="-")
    if baseline:
        ax.spines["left"].set_visible(True)
        ax.spines["left"].set_color(c("axis"))


def _label_width_in(labels: Sequence[str], fs: float = FS) -> float:
    return max((len(s) for s in labels), default=4) * fs * 0.6 / 72 + 0.15


def _finish(fig: Figure, alt: str, name: str) -> Chart:
    buf = io.BytesIO()
    fig.savefig(buf, format="svg", metadata={"Date": None, "Creator": None}, transparent=True)
    svg = buf.getvalue().decode("utf-8")
    svg = re.sub(r"<\?xml.*?\?>\s*|<!DOCTYPE.*?>\s*", "", svg, flags=re.S)
    svg = re.sub(r"<metadata>.*?</metadata>\s*", "", svg, flags=re.S)
    svg = re.sub(r"<(/?)\s*dc:[^>]*>", "", svg)

    def tok(m: re.Match) -> str:
        t = TOKENS.get(m.group(0).lower())
        return f"var({t['var']}, {t['light']})" if t else m.group(0)

    svg = re.sub(r"#[0-9a-fA-F]{6}\b", tok, svg)
    svg = svg.replace("'DejaVu Sans'", FONT_STACK)
    esc = alt.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    svg = re.sub(
        r"<svg[^>]*>",
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'viewBox="0 0 {W_IN * 72:g} {fig.get_size_inches()[1] * 72:g}" role="img" '
        f'aria-label="{esc}" class="dg-chart"><title>{esc}</title>',
        svg, count=1,
    )
    return Chart(svg, alt, name)


def _scale(ax) -> tuple[float, float]:
    """Points per data unit along x and y (axes limits must be set)."""
    fig = ax.figure
    W, H = fig.get_size_inches()
    pos = ax.get_position()
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    return pos.width * W * 72 / abs(x1 - x0), pos.height * H * 72 / abs(y1 - y0)


def _rbar(ax, y: float, x0: float, x1: float, thick_pt: float, color: str, r_pt: float = 3.0, gap: bool = False):
    """Horizontal bar growing from x0 with a rounded (4px-style) data end and square baseline end."""
    if x1 <= x0:
        return
    ppx, ppy = _scale(ax)
    ry = thick_pt / 2 / ppy
    y0, y1 = y - ry, y + ry
    rx = min(r_pt / ppx, (x1 - x0))
    ry_c = min(r_pt / ppy, ry)
    v = [(x0, y0), (x1 - rx, y0), (x1, y0), (x1, y0 + ry_c), (x1, y1 - ry_c), (x1, y1), (x1 - rx, y1), (x0, y1), (x0, y0)]
    codes = [MPath.MOVETO, MPath.LINETO, MPath.CURVE3, MPath.CURVE3, MPath.LINETO, MPath.CURVE3, MPath.CURVE3,
             MPath.LINETO, MPath.CLOSEPOLY]
    ax.add_patch(PathPatch(MPath(v, codes), facecolor=color, edgecolor="none", linewidth=0, zorder=3))


def _legend(fig: Figure, handles: list, x_in: float, y_in: float, ncol: int = 6, align: str = "left"):
    W, H = fig.get_size_inches()
    leg = fig.legend(handles=handles, loc="upper left" if align == "left" else "upper right",
                     bbox_to_anchor=(x_in / W, 1 - y_in / H), ncol=ncol, frameon=False, fontsize=FS,
                     handlelength=1.2, handletextpad=0.5, columnspacing=1.4, borderaxespad=0)
    for t in leg.get_texts():
        t.set_color(c("ink"))
    return leg


def _legend_cols(labels: Sequence[str], avail_in: float, cap: int = 6) -> int:
    per = max((len(x) for x in labels), default=6) * FS * 0.6 / 72 + 0.55
    return max(1, min(cap, int(avail_in // per)))


def _swatch(color: str, label: str, marker: Optional[str] = None) -> Line2D:
    if marker:
        return Line2D([0], [0], marker=marker, color="none", markerfacecolor=color, markeredgecolor=color,
                      markersize=6.5, label=label)
    return Line2D([0], [0], marker="s", color="none", markerfacecolor=color, markeredgecolor="none",
                  markersize=8, label=label)


def _pct_axis(ax, lo: float = 0.0, hi: float = 1.0, step: float = 0.25):
    ax.set_xlim(lo, hi)
    ticks = [round(lo + i * step, 4) for i in range(int(round((hi - lo) / step)) + 1)]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{100 * t:.0f}%" for t in ticks])


def _wrap(s: str, width: int = 16, lines: int = 3) -> str:
    """Greedy wrap that breaks after '-', '_' or space (never inside a word when avoidable)."""
    toks = [t for t in re.split(r"(?<=[-_ ])", s) if t]
    out: list[str] = []
    cur = ""
    for t in toks:
        if cur and len((cur + t).rstrip()) > width:
            out.append(cur.rstrip())
            cur = t
        else:
            cur += t
    out.append(cur.rstrip())
    if len(out) > lines:
        out = out[:lines]
        out[-1] = out[-1][: max(0, width - 1)] + "\u2026"
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# 1. horizontal count bars in small multiples (dataset balance)
# --------------------------------------------------------------------------- #
def chart_balance(panels: list[tuple[str, list[tuple[str, int]]]], name: str = "balance") -> Chart:
    """``panels`` = [(title, [(label, count), ...]), ...] drawn as a grid, 3 per row."""
    with rc_context(RC):
        ncol = 3
        nrow = (len(panels) + ncol - 1) // ncol
        row_max = [max(len(p[1]) for p in panels[r * ncol:(r + 1) * ncol]) for r in range(nrow)]
        pitch = 0.27
        top = 0.1
        heights = [0.34 + m * pitch + 0.12 for m in row_max]
        fig = _new_fig(top + sum(heights) + 0.05)
        gutter, pw = 0.25, (W_IN - 0.1 - 2 * 0.25) / ncol
        y = top
        for r in range(nrow):
            for k, (title, items) in enumerate(panels[r * ncol:(r + 1) * ncol]):
                x = 0.05 + k * (pw + gutter)
                fig.text(x / W_IN, 1 - (y + 0.12) / fig.get_size_inches()[1], title, fontsize=FS,
                         fontweight="bold", color=c("ink2"), va="center", ha="left")
                labels = [str(i[0]) for i in items]
                lw = min(_label_width_in(labels), pw * 0.5)
                ax = _ax(fig, x + lw, y + 0.34, pw - lw - 0.1, row_max[r] * pitch)
                vmax = max([i[1] for i in items] + [1])
                ax.set_xlim(0, vmax * 1.25)
                ax.set_ylim(row_max[r] - 0.5, -0.5)
                _style(ax, grid="")
                ax.set_xticks([])
                ax.set_yticks(range(len(items)))
                ax.set_yticklabels(labels, color=c("ink"))
                for i, (_, v) in enumerate(items):
                    _rbar(ax, i, 0, v, 9, c("s1"))
                    ax.text(v + vmax * 0.03, i, f"{v:,}", va="center", ha="left", fontsize=FS, color=c("ink"))
            y += heights[r]
        alt = "Task counts: " + "; ".join(f"{t}: " + ", ".join(f"{a} {b}" for a, b in it) for t, it in panels)
        return _finish(fig, alt, name)


# --------------------------------------------------------------------------- #
# 2. stacked horizontal bars (generic): probe types by modality, error categories
# --------------------------------------------------------------------------- #
def chart_stacked(rows: list[tuple[str, dict[str, float]]], series: list[tuple[str, str]], name: str,
                  normalise: bool = False, total_suffix: str = "", min_label_frac: float = 0.09,
                  pitch: float = 0.34) -> Chart:
    """``rows`` = [(label, {series_key: value})]; ``series`` = [(key, display label)] in colour order."""
    with rc_context(RC):
        labels = [_wrap(r[0], 30, 2) for r in rows]
        lw = min(_label_width_in([max(l.split("\n"), key=len) for l in labels]), 3.2)
        n = len(rows)
        ncol = _legend_cols([lab for _, lab in series], W_IN - lw - 0.2, cap=4)
        legend_h = 0.1 + 0.26 * ((len(series) + ncol - 1) // ncol)
        fig = _new_fig(legend_h + 0.1 + n * pitch + 0.45)
        ax = _ax(fig, lw, legend_h + 0.1, W_IN - lw - 0.7, n * pitch)
        totals = [sum(r[1].values()) for r in rows]
        xmax = 1.0 if normalise else max(totals + [1]) * 1.12
        ax.set_xlim(0, xmax)
        ax.set_ylim(n - 0.5, -0.5)
        _style(ax, grid="x")
        ax.set_yticks(range(n))
        ax.set_yticklabels(labels, color=c("ink"))
        if normalise:
            _pct_axis(ax)
        ppx, _ = _scale(ax)
        for i, (_, vals) in enumerate(rows):
            tot = sum(vals.values()) or 1
            x = 0.0
            for j, (key, _lab) in enumerate(series):
                v = vals.get(key, 0)
                if v <= 0:
                    continue
                w = v / tot if normalise else v
                gap = 2.0 / ppx
                ax.add_patch(Rectangle((x, i - 0.24), max(w - gap, w * 0.5), 0.48, facecolor=c(f"s{j + 1}"),
                                       edgecolor="none", zorder=3))
                if w / xmax >= min_label_frac:
                    txt_col = "#0b0b0b" if j == 3 else "#ffffff"  # near-black on yellow
                    ax.text(x + w / 2 - gap / 2, i, f"{v:,.0f}", ha="center", va="center", fontsize=FS - 0.4,
                            color=txt_col, zorder=4)
                x += w
            tail = f"{totals[i]:,.0f}{total_suffix}"
            ax.text((1.0 if normalise else x) + xmax * 0.012, i, tail, va="center", ha="left", fontsize=FS,
                    color=c("ink2"))
        _legend(fig, [_swatch(c(f"s{j + 1}"), lab) for j, (_, lab) in enumerate(series)], lw, 0.05, ncol=ncol)
        alt = "Stacked bars: " + "; ".join(
            f"{lab}: " + ", ".join(f"{dl} {v.get(k, 0):g}" for k, dl in series if v.get(k, 0)) for lab, v in rows)
        return _finish(fig, alt, name)


# --------------------------------------------------------------------------- #
# 3. horizontal rate bars with right-hand annotation (pass rates, catch rates)
# --------------------------------------------------------------------------- #
def chart_rates(rows: list[tuple[str, Optional[float], str]], name: str, color: str = "s1",
                xlim: tuple[float, float] = (0.0, 1.0), pitch: float = 0.3, alt_prefix: str = "Rates") -> Chart:
    """``rows`` = [(label, rate 0..1 or None, annotation)]."""
    with rc_context(RC):
        labels = [_wrap(r[0], 34, 2) for r in rows]
        lw = min(_label_width_in([max(l.split("\n"), key=len) for l in labels]), 4.2)
        n = len(rows)
        fig = _new_fig(0.1 + n * pitch + 0.4)
        ax = _ax(fig, lw, 0.1, W_IN - lw - 1.35, n * pitch)
        ax.set_ylim(n - 0.5, -0.5)
        _style(ax, grid="x")
        _pct_axis(ax, xlim[0], xlim[1], 0.25 if xlim[1] - xlim[0] > 0.5 else 0.05)
        ax.set_yticks(range(n))
        ax.set_yticklabels(labels, color=c("ink"))
        for i, (_, v, note) in enumerate(rows):
            if v is not None:
                _rbar(ax, i, xlim[0], max(v, xlim[0]), 9, c(color))
            ax.text(xlim[1] + (xlim[1] - xlim[0]) * 0.02, i, note, va="center", ha="left", fontsize=FS, color=c("ink2"),
                    clip_on=False)
        alt = f"{alt_prefix}: " + "; ".join(f"{r[0]} {('n/a' if r[1] is None else f'{100 * r[1]:.0f}%')}" for r in rows)
        return _finish(fig, alt, name)


# --------------------------------------------------------------------------- #
# 4. dot + Wilson whisker panels (leaderboard, behaviour, visual dependence, P/R/F1)
# --------------------------------------------------------------------------- #
MARKERS = ["o", "s", "D", "^"]


def chart_dotci(
    panels: list[dict],
    row_labels: list[str],
    name: str,
    row_colors: Optional[list[str]] = None,
    legend: Optional[list[tuple[str, str, str]]] = None,
    pitch: Optional[float] = None,
    xlim: tuple[float, float] = (0.0, 1.0),
    alt_prefix: str = "Rates with 95% intervals",
) -> Chart:
    """Rows share y across panels. ``panels`` = [{"title", "series": [{"name","color","marker","entries"}]}]
    where entries[i] is None or {"rate","ci_low","ci_high"} for row i. ``row_colors`` overrides the
    series colour per row (single-series panels). ``legend`` = [(label, colour name, marker)]."""
    with rc_context(RC):
        row_labels = [_wrap(r, 30, 2) for r in row_labels]
        n = len(row_labels)
        m = max(len(p["series"]) for p in panels)
        wrapped = any("\n" in r for r in row_labels)
        pitch = pitch or ((0.4 if wrapped else 0.32) if m == 1 else 0.17 * m + 0.16)
        lw = min(_label_width_in([max(r.split("\n"), key=len) for r in row_labels]), 3.0)
        np_ = len(panels)
        gut = 0.5
        pw = (W_IN - lw - 0.35 - (np_ - 1) * gut) / np_
        legend_h = 0.32 if legend else 0.0
        title_lines = max(p["title"].count("\n") + 1 for p in panels)
        top = legend_h + 0.2 + 0.15 * title_lines
        fig = _new_fig(top + n * pitch + 0.4)
        for k, p in enumerate(panels):
            x = lw + k * (pw + gut)
            ax = _ax(fig, x, top, pw, n * pitch)
            ax.set_ylim(n - 0.5, -0.5)
            _pct_axis(ax, *xlim, 0.5 if np_ >= 3 else 0.25)
            ax.set_xlim(xlim[0] - 0.03, xlim[1] + 0.03)
            _style(ax, grid="x", baseline=(k == 0))
            ax.set_yticks(range(n))
            ax.set_yticklabels(row_labels if k == 0 else [], color=c("ink"))
            fig.text(x / W_IN, 1 - (top - 0.1) / fig.get_size_inches()[1], p["title"], fontsize=FS,
                     fontweight="bold", color=c("ink2"), va="bottom", ha="left", linespacing=1.15)
            ns = len(p["series"])
            for j, s in enumerate(p["series"]):
                off = (j - (ns - 1) / 2) * 0.24 if ns > 1 else 0.0
                for i, e in enumerate(s["entries"]):
                    if not e or e.get("rate") is None:
                        continue
                    col = (row_colors[i] if row_colors else None) or s["color"]
                    lo, hi = e.get("ci_low"), e.get("ci_high")
                    if lo is not None and hi is not None:
                        ax.plot([lo, hi], [i + off, i + off], color=col, linewidth=2, solid_capstyle="round",
                                zorder=3, alpha=0.9)
                    ax.plot([e["rate"]], [i + off], marker=s.get("marker", "o"), markersize=7, markerfacecolor=col,
                            markeredgecolor=c("surface"), markeredgewidth=1.5, linestyle="none", zorder=4, clip_on=False)
        if legend:
            _legend(fig, [_swatch(c(col), lab, mk) for lab, col, mk in legend], lw, 0.05, ncol=6)
        parts = []
        for p in panels:
            for s in p["series"]:
                vals = [f"{row_labels[i].replace(chr(10), ' ')} {100 * e['rate']:.0f}%" for i, e in enumerate(s["entries"])
                        if e and e.get("rate") is not None]
                parts.append(f"{p['title']} / {s['name']}: " + ", ".join(vals))
        return _finish(fig, f"{alt_prefix}. " + "; ".join(parts), name)


# --------------------------------------------------------------------------- #
# 5. heatmap (accuracy, one-hue sequential, value in each cell)
# --------------------------------------------------------------------------- #
def _bucket(v: float) -> int:
    return max(0, min(6, int(v * 7)))


def chart_heatmap(row_labels: list[str], col_labels: list[str], cells: list[list[Optional[dict]]], name: str,
                  col_wrap: int = 15) -> Chart:
    """``cells[r][c]`` = None or {"rate","n"} (rate 0..1). Cell text: percent and n."""
    with rc_context(RC):
        nr, nc = len(row_labels), len(col_labels)
        row_labels = [_wrap(r, 30, 2) for r in row_labels]
        lw = min(_label_width_in([max(r.split("\n"), key=len) for r in row_labels]), 3.3)
        cw = min(1.05, max(0.62, (W_IN - lw - 0.2) / max(nc, 1)))
        rh = 0.46 if any("\n" in r for r in row_labels) else 0.4
        hdr = 0.62
        bar_h = 0.5
        fig = _new_fig(hdr + nr * rh + bar_h + 0.1)
        ax = _ax(fig, lw, hdr, nc * cw, nr * rh)
        ax.set_xlim(0, nc)
        ax.set_ylim(nr, 0)
        _style(ax, grid="", baseline=False)
        ax.xaxis.tick_top()
        ax.set_xticks([i + 0.5 for i in range(nc)])
        ax.set_xticklabels([_wrap(s, col_wrap) for s in col_labels], color=c("ink"), fontsize=FS - 0.4, va="bottom")
        ax.tick_params(axis="x", pad=4)
        ax.set_yticks([i + 0.5 for i in range(nr)])
        ax.set_yticklabels(row_labels, color=c("ink"))
        gap = 0.04
        for r in range(nr):
            for k in range(nc):
                e = cells[r][k]
                if not e or e.get("rate") is None:
                    ax.add_patch(Rectangle((k + gap, r + gap), 1 - 2 * gap, 1 - 2 * gap, facecolor="none",
                                           edgecolor=c("grid"), linewidth=0.8))
                    ax.text(k + 0.5, r + 0.5, "–", ha="center", va="center", fontsize=FS, color=c("ink2"))
                    continue
                b = _bucket(e["rate"])
                ax.add_patch(Rectangle((k + gap, r + gap), 1 - 2 * gap, 1 - 2 * gap, facecolor=SEQ_FILL[b],
                                       edgecolor="none", zorder=2))
                ax.text(k + 0.5, r + 0.42, f"{100 * e['rate']:.0f}%", ha="center", va="center", fontsize=FS + 0.4,
                        fontweight="bold", color=SEQ_TEXT[b], zorder=3)
                ax.text(k + 0.5, r + 0.78, f"n={e.get('n', '?')}", ha="center", va="center", fontsize=FS - 1.8,
                        color=SEQ_TEXT[b], zorder=3)
        # scale legend: 7 swatches
        y0 = hdr + nr * rh + 0.2
        for i in range(7):
            sx = lw + i * 0.5
            fig.add_artist(Rectangle((sx / W_IN, 1 - (y0 + 0.14) / fig.get_size_inches()[1]), 0.46 / W_IN,
                                     0.14 / fig.get_size_inches()[1], facecolor=SEQ_FILL[i], edgecolor="none",
                                     transform=fig.transFigure))
        fig.text((lw + 7 * 0.5 + 0.1) / W_IN, 1 - (y0 + 0.07) / fig.get_size_inches()[1],
                 "accuracy 0% (left) to 100% (right); n = tasks in the cell",
                 fontsize=FS - 0.6, color=c("ink2"), va="center", ha="left")
        def _cell_text(cell) -> str:
            if not cell or cell.get("rate") is None:
                return "n/a"
            return "{:.0f}%".format(100 * cell["rate"])

        alt = "Accuracy heatmap. " + "; ".join(
            "{}: ".format(row_labels[r].replace(chr(10), " ")) + ", ".join(
                "{} {}".format(col_labels[k].replace(chr(10), " "), _cell_text(cells[r][k]))
                for k in range(nc)) for r in range(nr))
        return _finish(fig, alt, name)


# --------------------------------------------------------------------------- #
# 6. lines: accuracy by difficulty
# --------------------------------------------------------------------------- #
def chart_lines(x_labels: list[str], series: list[dict], name: str, ylabel: str = "accuracy") -> Chart:
    """``series`` = [{"name","color","entries":[None|{rate,ci_low,ci_high}], "emphasis": bool}]."""
    with rc_context(RC):
        ncol = _legend_cols([s_["name"] for s_ in series], W_IN - 0.9, cap=4)
        legend_h = 0.1 + 0.26 * ((len(series) + ncol - 1) // ncol)
        fig = _new_fig(legend_h + 3.0)
        ax = _ax(fig, 0.7, legend_h + 0.1, W_IN - 1.0, 2.35)
        ax.set_ylim(0, 1)
        ax.set_xlim(-0.35, len(x_labels) - 1 + 0.35)
        _style(ax, grid="y", baseline=False)
        ax.spines["bottom"].set_visible(True)
        ax.spines["bottom"].set_color(c("axis"))
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0])
        ax.set_yticklabels(["0%", "25%", "50%", "75%", "100%"])
        ax.set_xticks(range(len(x_labels)))
        ax.set_xticklabels(x_labels)
        ax.set_xlabel("task difficulty (1 = easiest)", color=c("ink2"), fontsize=FS, labelpad=6)
        handles = []
        for s in series:
            xs = [i for i, e in enumerate(s["entries"]) if e and e.get("rate") is not None]
            if not xs:
                continue
            ys = [s["entries"][i]["rate"] for i in xs]
            col = s["color"]
            lw_ = 1.4 if s.get("emphasis") is False else 2.0
            ax.plot(xs, ys, color=col, linewidth=lw_, solid_joinstyle="round", solid_capstyle="round", zorder=3)
            if s.get("emphasis") is not False:
                lo = [s["entries"][i].get("ci_low", ys[k]) for k, i in enumerate(xs)]
                hi = [s["entries"][i].get("ci_high", ys[k]) for k, i in enumerate(xs)]
                ax.fill_between(xs, lo, hi, color=col, alpha=0.10, linewidth=0, zorder=2)
            ax.plot(xs, ys, marker="o", markersize=6.5, markerfacecolor=col, markeredgecolor=c("surface"),
                    markeredgewidth=1.5, linestyle="none", zorder=4)
            handles.append(Line2D([0], [0], color=col, linewidth=lw_, marker="o", markersize=6, markerfacecolor=col,
                                  markeredgecolor="none", label=s["name"]))
        _legend(fig, handles, 0.7, 0.05, ncol=ncol)
        alt = "Accuracy by difficulty. " + "; ".join(
            f"{s['name']}: " + ", ".join(f"d{x_labels[i]} {100 * e['rate']:.0f}%" for i, e in enumerate(s['entries'])
                                         if e and e.get('rate') is not None) for s in series)
        return _finish(fig, alt, name)
