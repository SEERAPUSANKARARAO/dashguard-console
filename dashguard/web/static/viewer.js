// The specimen viewer: the dashboard image under pixel rulers, with a live coordinate and colour readout.
// The validator measures bars and markers in these same image pixels, so the readout is the real instrument.
import { h } from "./ui.js";

const MAJOR = 200, MINOR = 50;

function ruler(axis, size) {
  const el = h("div", { class: `ruler-${axis}`, "aria-hidden": "true" });
  for (let v = 0; v < size; v += MAJOR) {
    const s = h("span", {}, v);
    s.style[axis === "x" ? "left" : "top"] = `${(100 * v) / size}%`;
    el.append(s);
  }
  return el;
}

/**
 * viewer({ run, task })  ->  { el, setBoxes(boxes), clearBoxes() }
 * boxes = [{ role: "fault" | "evidence", title, bbox: [x0, y0, x1, y1] }] in image pixels.
 */
export function viewer({ run, task, eager = false }) {
  const W = task.image.width, H = task.image.height;
  const img = h("img", { src: `/media/${run}/${task.id}.png`, alt: `Dashboard specimen ${task.id}`, width: W, height: H,
    draggable: "false", loading: eager ? "eager" : "lazy", decoding: "async" });
  const boxLayer = h("div", { class: "boxes", style: { position: "absolute", inset: "0", pointerEvents: "none" } });
  const rx = h("i", { class: "rx" }), ry = h("i", { class: "ry" });
  const reticle = h("div", { class: "reticle" }, rx, ry);
  const plate = h("div", { class: "plate" }, img, boxLayer, reticle);
  const body = h("div", { class: "vbody", tabindex: "0", role: "group", "aria-label": "Specimen image, scrollable when zoomed" }, plate);

  const grid = h("div", { class: "vgrid", style: { "--nx": W / MINOR, "--nx-major": W / MAJOR, "--ny": H / MINOR, "--ny-major": H / MAJOR } },
    h("div", { class: "vcorner" }), ruler("x", W), ruler("y", H), body);

  const xy = h("b", {}, "x –  y –");
  const swatch = h("i", { style: { display: "inline-block", width: ".7rem", height: ".7rem", border: "1px solid #cdd5df", verticalAlign: "-1px", margin: "0 .35rem 0 .6rem", background: "transparent" } });
  const hex = h("b", {}, "");
  const readout = h("div", { class: "readout", "aria-hidden": "true" }, "pointer ", xy, " px", swatch, hex);

  // Colour sampling uses an offscreen canvas of the same-origin PNG; failures just leave the swatch empty.
  let ctx = null;
  const prepare = () => {
    if (ctx || !img.naturalWidth) return;
    try {
      const c = document.createElement("canvas");
      c.width = img.naturalWidth; c.height = img.naturalHeight;
      ctx = c.getContext("2d", { willReadFrequently: true });
      ctx.drawImage(img, 0, 0);
    } catch { ctx = null; }
  };
  plate.addEventListener("pointermove", (e) => {
    const r = plate.getBoundingClientRect();
    const x = Math.max(0, Math.min(W - 1, Math.round(((e.clientX - r.left) / r.width) * W)));
    const y = Math.max(0, Math.min(H - 1, Math.round(((e.clientY - r.top) / r.height) * H)));
    rx.style.left = `${(100 * x) / W}%`;
    ry.style.top = `${(100 * y) / H}%`;
    xy.textContent = `x ${String(x).padStart(4, " ")}  y ${String(y).padStart(4, " ")}`;
    prepare();
    if (ctx) {
      try {
        const d = ctx.getImageData(Math.min(x, ctx.canvas.width - 1), Math.min(y, ctx.canvas.height - 1), 1, 1).data;
        const col = `#${[d[0], d[1], d[2]].map((n) => n.toString(16).padStart(2, "0")).join("")}`;
        swatch.style.background = col;
        hex.textContent = col;
      } catch { /* tainted or unavailable */ }
    }
  });

  let zoom = 1;
  const zbtns = [["Fit", 1], ["2×", 2], ["3×", 3]].map(([label, z]) =>
    h("button", { type: "button", "aria-pressed": String(z === 1), onclick: () => setZoom(z) }, label));
  function setZoom(z) {
    zoom = z;
    plate.style.setProperty("--zoom", String(z));
    grid.classList.toggle("zoomed", z !== 1);
    zbtns.forEach((b, i) => b.setAttribute("aria-pressed", String([1, 2, 3][i] === z)));
  }
  const foot = h("div", { class: "vfoot" }, readout,
    h("span", {}, `${W} × ${H} px`),
    h("div", { class: "zoomer", role: "group", "aria-label": "Zoom" }, zbtns));

  const el = h("figure", { class: "viewer" }, grid, foot);

  function setBoxes(boxes) {
    boxLayer.replaceChildren();
    for (const b of boxes || []) {
      const [x0, y0, x1, y1] = b.bbox;
      const d = h("div", { class: `box ${b.role}` }, h("b", {}, b.role === "fault" ? `Fault · ${b.title}` : `Evidence · ${b.title}`));
      Object.assign(d.style, { left: `${(100 * x0) / W}%`, top: `${(100 * y0) / H}%`, width: `${(100 * (x1 - x0)) / W}%`, height: `${(100 * (y1 - y0)) / H}%` });
      boxLayer.append(d);
    }
  }
  return { el, setBoxes, clearBoxes: () => boxLayer.replaceChildren(), setZoom, get zoom() { return zoom; } };
}
