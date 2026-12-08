// Charts are plain DOM: no library, no network. Every value is also printed as text (colour is never the only cue).
import { h, pct, ciText, ramp } from "./ui.js";

/** A 0-100% track with a filled bar and, when given, a Wilson interval whisker. */
export function accTrack(cell, { color, base = false, partial = false } = {}) {
  const track = h("div", { class: "track", role: "img",
    "aria-label": cell ? `${pct(cell.rate)}${ciText(cell) ? `, interval ${ciText(cell)}` : ""}` : "no data" });
  if (!cell) return track;
  const fill = h("div", { class: `fill${base ? " base" : ""}${partial ? " partial" : ""}`, style: { width: `${100 * cell.rate}%` } });
  if (color) fill.style.setProperty("--c", color);
  track.append(fill);
  if (cell.lo != null && cell.hi != null) {
    track.append(h("div", { class: "whisker", style: { left: `${100 * cell.lo}%`, width: `${100 * (cell.hi - cell.lo)}%` } }));
  }
  return track;
}

/** One leaderboard-style row: label, bar with interval, value. */
export function accRow({ name, sub, cell, base = false, partial = null, color }) {
  return h("div", { class: "bar-row" },
    h("div", { class: "bar-label" }, h("b", {}, name), sub ? h("small", {}, sub) : null,
      partial ? h("span", { class: "tag partial", title: "This run did not score every task" }, partial) : null),
    accTrack(cell, { base, partial: !!partial, color }),
    h("div", { class: "bar-val" }, h("b", {}, cell ? pct(cell.rate) : "n/a"),
      cell && ciText(cell) ? h("small", {}, `95% CI ${ciText(cell)}`) : null,
      cell ? h("small", {}, `n = ${cell.n}`) : null));
}

export function axisRow() {
  return h("div", { class: "axis", "aria-hidden": "true" }, h("div"),
    h("div", {}, h("span", {}, "0%"), h("span", {}, "50%"), h("span", {}, "100%")), h("div"));
}

/** Small count bars for dataset balance. */
export function miniBars(title, data) {
  const entries = Object.entries(data);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return h("div", { class: "mini-bars" }, h("h3", {}, title),
    entries.map(([k, v]) => h("div", { class: "mini" }, h("span", {}, k),
      h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${(100 * v) / max}%` } })),
      h("span", { class: "num" }, v))));
}

/** Accuracy heatmap. matrix = {rows:[{key,label}], cols:[{id,label,baseline}], cells:{row:{col:cell}}}. */
export function heatTable(matrix) {
  if (!matrix.rows.length) return h("p", { class: "muted" }, "No data for this view yet.");
  const head = h("tr", {}, h("th", { class: "row" }, ""),
    matrix.cols.map((c) => h("th", { class: c.baseline ? "base" : "", title: c.label }, c.label)));
  const body = matrix.rows.map((r) => h("tr", {}, h("th", { class: "row", scope: "row" }, r.label),
    matrix.cols.map((c) => {
      const cell = matrix.cells[r.key][c.id];
      if (!cell) return h("td", { class: "empty", title: "no tasks" }, "–");
      const { bg, fg } = ramp(cell.rate);
      return h("td", { style: { background: bg, color: fg }, title: `${r.label} · ${c.label}: ${cell.k ?? "?"} of ${cell.n}` },
        `${Math.round(100 * cell.rate)}%`, h("small", {}, `n=${cell.n}`));
    })));
  return h("div", { class: "scroll" }, h("table", { class: "heat" }, h("thead", {}, head), h("tbody", {}, body)));
}
