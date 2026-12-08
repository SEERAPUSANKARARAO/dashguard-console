"""Grid layout planner.

Tiles a ``rows x cols`` grid completely with one rectangle per widget (no overlaps, no gaps) using
a handful of structural templates (KPI row on top, KPI column left or right, free guillotine
partition) plus random guillotine splits for the remaining area, so chart sizes and table placement vary.
"""
from __future__ import annotations

import numpy as np

Rect = tuple[int, int, int, int]  # row, col, row_span, col_span

GRID_OPTIONS: dict[int, list[tuple[int, int]]] = {
    3: [(2, 3), (2, 4)],
    4: [(2, 3), (2, 4)],
    5: [(2, 4), (3, 3), (3, 4)],
    6: [(3, 3), (3, 4)],
    7: [(3, 4)],
    8: [(3, 4)],
}
MODES = ("top", "left", "right", "free")
MODE_P = (0.45, 0.2, 0.15, 0.2)

CANVAS_BODY_PX = 900  # approx. height available for the grid below the header


class LayoutError(RuntimeError):
    pass


def compatible(kind: str, rect: Rect) -> bool:
    _, _, rs, cs = rect
    area = rs * cs
    if kind == "kpi":
        return rs == 1 and cs == 1
    if kind == "status":
        return area <= 2
    if kind in ("bar", "table"):
        return cs >= 2 and 2 <= area <= 4
    if kind == "line":
        return cs >= 2 and 2 <= area <= 6
    raise ValueError(kind)


def row_px(rows: int) -> float:
    return CANVAS_BODY_PX / rows


def table_body_cap(rows: int, rs: int) -> int:
    """Max body rows (excluding header and total row) that stay legible in a panel."""
    lines = int((rs * row_px(rows) - 70) / 30)
    return max(3, lines - 2)


def status_item_cap(rows: int, rs: int) -> int:
    return min(6, max(3, int((rs * row_px(rows) - 110) / 45)))


def _partition(rect: Rect, k: int, rng: np.random.Generator) -> list[Rect] | None:
    r, c, h, w = rect
    if k == 1:
        return [rect]
    if h * w < k:
        return None
    axes = (["h"] if h > 1 else []) + (["v"] if w > 1 else [])
    ax = axes[int(rng.integers(len(axes)))]
    if ax == "h":
        pos = int(rng.integers(1, h))
        a, b = (r, c, pos, w), (r + pos, c, h - pos, w)
    else:
        pos = int(rng.integers(1, w))
        a, b = (r, c, h, pos), (r, c + pos, h, w - pos)
    area_a, area_b = a[2] * a[3], b[2] * b[3]
    lo, hi = max(1, k - area_b), min(area_a, k - 1)
    if lo > hi:
        return None
    k1 = int(rng.integers(lo, hi + 1))
    pa, pb = _partition(a, k1, rng), _partition(b, k - k1, rng)
    if pa is None or pb is None:
        return None
    return pa + pb


def _assign(kinds: list[str], idx: list[int], rects: list[Rect],
            rng: np.random.Generator) -> dict[int, Rect] | None:
    """Backtracking bijection widget -> rect honouring ``compatible`` (random choice order)."""
    cand = {i: [j for j, rc in enumerate(rects) if compatible(kinds[i], rc)] for i in idx}
    order = sorted(idx, key=lambda i: (len(cand[i]), float(rng.random())))
    used: set[int] = set()
    out: dict[int, Rect] = {}

    def rec(p: int) -> bool:
        if p == len(order):
            return True
        i = order[p]
        opts = [j for j in cand[i] if j not in used]
        for j in rng.permutation(opts).tolist() if opts else []:
            used.add(j)
            out[i] = rects[j]
            if rec(p + 1):
                return True
            used.discard(j)
            out.pop(i, None)
        return False

    return out if rec(0) else None


def _try(kinds: list[str], rows: int, cols: int, mode: str,
         rng: np.random.Generator) -> list[Rect] | None:
    n = len(kinds)
    kpi = [i for i, k in enumerate(kinds) if k == "kpi"]
    other = [i for i, k in enumerate(kinds) if k != "kpi"]
    if mode == "free":
        pieces = _partition((0, 0, rows, cols), n, rng)
        if pieces is None:
            return None
        got = _assign(kinds, list(range(n)), pieces, rng)
        return None if got is None else [got[i] for i in range(n)]

    k = len(kpi)
    fixed: dict[int, Rect] = {}
    leftover: list[Rect] = []
    end = bool(rng.integers(2))
    if mode == "top":
        if k > cols:
            return None
        c0 = cols - k if end else 0
        for j, i in enumerate(kpi):
            fixed[i] = (0, c0 + j, 1, 1)
        if k < cols:
            leftover.append((0, 0 if end else k, 1, cols - k))
        main = (1, 0, rows - 1, cols)
    else:
        if k > rows:
            return None
        col = 0 if mode == "left" else cols - 1
        r0 = rows - k if end else 0
        for j, i in enumerate(kpi):
            fixed[i] = (r0 + j, col, 1, 1)
        if k < rows:
            leftover.append((0 if end else k, col, rows - k, 1))
        main = (0, 1, rows, cols - 1) if mode == "left" else (0, 0, rows, cols - 1)
    need = len(other) - len(leftover)
    if need < 1:
        return None
    pieces = _partition(main, need, rng)
    if pieces is None:
        return None
    got = _assign(kinds, other, leftover + pieces, rng)
    if got is None:
        return None
    got.update(fixed)
    return [got[i] for i in range(n)]


def plan_layout(kinds: list[str], rng: np.random.Generator,
                attempts: int = 400) -> tuple[int, int, list[Rect]]:
    """Return ``(grid_rows, grid_cols, rect per widget)`` aligned with ``kinds``."""
    options = GRID_OPTIONS[len(kinds)]
    for _ in range(attempts):
        rows, cols = options[int(rng.integers(len(options)))]
        mode = MODES[int(rng.choice(len(MODES), p=MODE_P))]
        rects = _try(kinds, rows, cols, mode, rng)
        if rects is not None:
            return rows, cols, rects
    raise LayoutError(f"no layout found for kinds={kinds}")
