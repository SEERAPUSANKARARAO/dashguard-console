"""Pixel helpers (numpy + Pillow only). Used by the independent re-derivation code paths.

Nothing here reads a spec, a fault record or a task answer: the inputs are the decoded PNG, boxes
(search regions) and colour tables.
"""
from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional, Sequence

import numpy as np
from PIL import Image

Box = tuple[float, float, float, float]


@lru_cache(maxsize=6)
def _load_cached(path: str, mtime_ns: int, size: int) -> np.ndarray:
    with Image.open(path) as im:
        im.load()
        return np.asarray(im.convert("RGB")).copy()


def load_rgb(path) -> np.ndarray:
    """Decode a PNG to an (H, W, 3) uint8 array (cached by path, mtime and size)."""
    st = os.stat(path)
    arr = _load_cached(str(path), st.st_mtime_ns, st.st_size)
    arr.flags.writeable = False
    return arr


def clip_box(arr: np.ndarray, box: Box, pad: float = 0.0) -> tuple[int, int, int, int]:
    """Integer (x0, y0, x1, y1) of ``box`` grown by ``pad`` and clipped to the image (x1, y1 exclusive)."""
    h, w = arr.shape[:2]
    x0 = int(max(0, np.floor(box[0] - pad)))
    y0 = int(max(0, np.floor(box[1] - pad)))
    x1 = int(min(w, np.ceil(box[2] + pad)))
    y1 = int(min(h, np.ceil(box[3] + pad)))
    return x0, y0, max(x0, x1), max(y0, y1)


def crop(arr: np.ndarray, box: Box, pad: float = 0.0) -> np.ndarray:
    x0, y0, x1, y1 = clip_box(arr, box, pad)
    return arr[y0:y1, x0:x1]


def pack(a: np.ndarray) -> np.ndarray:
    """Pack RGB triples into one int32 per pixel (for histogram work)."""
    a = a.astype(np.int32)
    return (a[..., 0] << 16) | (a[..., 1] << 8) | a[..., 2]


def unpack(v: int) -> tuple[int, int, int]:
    return (v >> 16) & 255, (v >> 8) & 255, v & 255


def mode_colour(a: np.ndarray) -> tuple[int, int, int]:
    """Most frequent colour of a region (the background of a text box / panel)."""
    if a.size == 0:
        return (0, 0, 0)
    if a.shape[0] * a.shape[1] > 40000:  # large regions: a strided sample finds the same background
        a = a[::3, ::3]
    vals, counts = np.unique(pack(a).ravel(), return_counts=True)
    return unpack(int(vals[np.argmax(counts)]))


def l1(a: np.ndarray, rgb: Sequence[int]) -> np.ndarray:
    """Per-pixel L1 distance of ``a`` (..., 3) to a colour."""
    r, g, b = (int(x) for x in rgb)
    return (np.abs(a[..., 0].astype(np.int16) - r) + np.abs(a[..., 1].astype(np.int16) - g)
            + np.abs(a[..., 2].astype(np.int16) - b))


def dist(c1: Sequence[float], c2: Sequence[float]) -> float:
    """Euclidean RGB distance between two colours."""
    return float(np.sqrt(sum((float(x) - float(y)) ** 2 for x, y in zip(c1, c2))))


def ink_colour(arr: np.ndarray, box: Box, pad: float = 1.0) -> tuple[tuple[int, int, int], tuple[int, int, int], float]:
    """(ink colour, background colour, ink coverage) of a text box.

    Background = the most frequent colour of the box; ink = mean of the pixels that are farthest
    from it (>= 85 % of the maximum L1 distance), i.e. fully covered glyph pixels. Coverage is the
    fraction of pixels that differ clearly from the background (0 means an empty box).
    """
    a = crop(arr, box, pad)
    if a.size == 0:
        return (0, 0, 0), (0, 0, 0), 0.0
    bg = mode_colour(a)
    d = l1(a, bg)
    mx = int(d.max())
    if mx < 40:
        return bg, bg, 0.0
    sel = d >= 0.85 * mx
    ink = a[sel].reshape(-1, 3).mean(axis=0)
    cov = float((d >= 60).mean())
    return (int(round(ink[0])), int(round(ink[1])), int(round(ink[2]))), bg, cov


def ink_bbox(arr: np.ndarray, box: Box, pad: float = 2.0, thresh: int = 90) -> Optional[Box]:
    """Tight box of the pixels that differ clearly from the local background inside ``box`` (+ pad)."""
    x0, y0, x1, y1 = clip_box(arr, box, pad)
    a = arr[y0:y1, x0:x1]
    if a.size == 0:
        return None
    bg = mode_colour(a)
    m = l1(a, bg) >= thresh
    if not m.any():
        return None
    ys, xs = np.nonzero(m)
    return (float(x0 + xs.min()), float(y0 + ys.min()), float(x0 + xs.max() + 1), float(y0 + ys.max() + 1))


def luminance(rgb: Sequence[float]) -> float:
    def lin(c: float) -> float:
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(float(c)) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(c1: Sequence[float], c2: Sequence[float]) -> float:
    """WCAG contrast ratio of two colours (1 .. 21)."""
    a, b = luminance(c1), luminance(c2)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def sample_colour(arr: np.ndarray, cx: float, cy: float, r: int = 1) -> tuple[int, int, int]:
    """Mean colour of the (2r+1)^2 pixel block around (cx, cy)."""
    x, y = int(cx), int(cy)
    h, w = arr.shape[:2]
    blk = arr[max(0, y - r):min(h, y + r + 1), max(0, x - r):min(w, x + r + 1)]
    if blk.size == 0:
        return (0, 0, 0)
    m = blk.reshape(-1, 3).mean(axis=0)
    return int(round(m[0])), int(round(m[1])), int(round(m[2]))


def runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Half-open index runs [a, b) where a 1-D boolean mask is True."""
    if mask.size == 0:
        return []
    m = np.concatenate([[False], mask.astype(bool), [False]])
    d = np.diff(m.astype(np.int8))
    starts, ends = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
    return list(zip(starts.tolist(), ends.tolist()))


def erode(mask: np.ndarray, k: int) -> np.ndarray:
    """Binary erosion with a k x k square (pure numpy)."""
    h, w = mask.shape
    if h < k or w < k:
        return np.zeros_like(mask)
    out = np.ones((h - k + 1, w - k + 1), dtype=bool)
    for dy in range(k):
        for dx in range(k):
            out &= mask[dy:h - k + 1 + dy, dx:w - k + 1 + dx]
    full = np.zeros_like(mask)
    off = k // 2
    full[off:off + out.shape[0], off:off + out.shape[1]] = out
    return full


def components(mask: np.ndarray) -> list[np.ndarray]:
    """4-connected components of a (small, sparse) boolean mask as arrays of (y, x) points."""
    ys, xs = np.nonzero(mask)
    pts = set(zip(ys.tolist(), xs.tolist()))
    comps: list[np.ndarray] = []
    while pts:
        seed = pts.pop()
        stack, comp = [seed], [seed]
        while stack:
            y, x = stack.pop()
            for n in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if n in pts:
                    pts.remove(n)
                    stack.append(n)
                    comp.append(n)
        comps.append(np.array(comp))
    return comps
