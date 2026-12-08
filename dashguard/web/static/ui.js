// DOM and formatting helpers. Data is only ever inserted with textContent / createTextNode, never innerHTML.
const SVGNS = "http://www.w3.org/2000/svg";

export function h(tag, attrs, ...kids) {
  const el = tag.startsWith("svg:") ? document.createElementNS(SVGNS, tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "style" && typeof v === "object") {
      for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith("--")) el.style.setProperty(sk, sv);
        else el.style[sk] = sv;
      }
    } else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

// Static icon paths (16x16). These strings are constants in this file, not data.
const ICONS = {
  check: '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M4.6 8.4l2.4 2.4 4.5-5" fill="none" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
  half: '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M8 1.8a6.2 6.2 0 010 12.4z" fill="currentColor"/>',
  none: '<circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2.4 2"/>',
  cross: '<circle cx="8" cy="8" r="7" fill="currentColor"/><path d="M5.4 5.4l5.2 5.2M10.6 5.4l-5.2 5.2" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>',
  warn: '<path d="M8 1.5l7 12.5H1z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M8 6.2v3.6M8 11.6v.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
  info: '<circle cx="8" cy="8" r="6.4" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M8 7.2v4M8 4.8v.2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
  overview: '<rect x="1.8" y="1.8" width="5" height="5" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="9.2" y="1.8" width="5" height="3" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="9.2" y="7.2" width="5" height="7" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="1.8" y="9.2" width="5" height="5" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  specimens: '<rect x="1.8" y="2.6" width="12.4" height="10.8" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M5 2.6V1M11 2.6V1M5 13.4V15M11 13.4V15M1.8 8h12.4" stroke="currentColor" stroke-width="1.3"/>',
  models: '<path d="M2 3h8M2 8h12M2 13h5" stroke="currentColor" stroke-width="2.4" stroke-linecap="butt"/>',
  proof: '<path d="M8 1.6l5.6 2v4.2c0 3.2-2.3 5.4-5.6 6.6C4.7 13.2 2.4 11 2.4 7.8V3.6z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M5.4 8l2 2 3.4-3.8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
  reproduce: '<rect x="1.8" y="2.4" width="12.4" height="11.2" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M4.6 6l2.4 2-2.4 2M8.4 10.4h3" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>',
  copy: '<rect x="5.2" y="5.2" width="8.6" height="8.6" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10.8 5.2V2.2H2.2v8.6h3" fill="none" stroke="currentColor" stroke-width="1.5"/>',
  down: '<path d="M8 2v8M4.6 7l3.4 3.4L11.4 7M2.5 13.5h11" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
};

export function icon(name, cls) {
  const el = document.createElementNS(SVGNS, "svg");
  el.setAttribute("viewBox", "0 0 16 16");
  el.setAttribute("aria-hidden", "true");
  if (cls) el.setAttribute("class", cls);
  el.innerHTML = ICONS[name] || "";
  return el;
}

export const pct = (v, d = 1) => (v == null ? "n/a" : `${(100 * v).toFixed(d)}%`);
export const pct0 = (v) => (v == null ? "n/a" : `${Math.round(100 * v)}%`);
export const ciText = (c) => (c && c.lo != null && c.hi != null ? `${(100 * c.lo).toFixed(1)}–${(100 * c.hi).toFixed(1)}` : "");
export const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;

let toastTimer;
export function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 1800);
}

export async function copyText(text, what = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = h("textarea", { style: { position: "fixed", opacity: "0" } });
    ta.value = text;
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }
  toast(what);
}

// Sequential single-hue ramp for accuracy heatmaps (light = low, dark = high).
export function ramp(v) {
  const a = [237, 242, 251], b = [29, 63, 148];
  const c = a.map((x, i) => Math.round(x + (b[i] - x) * Math.max(0, Math.min(1, v))));
  return { bg: `rgb(${c[0]}, ${c[1]}, ${c[2]})`, fg: v > 0.5 ? "#fff" : "#0e1a33" };
}
