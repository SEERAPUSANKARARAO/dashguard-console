// DashGuard Console: router, state and views. Vanilla ES modules, no build step, no network beyond this server.
import { h, icon, pct, pct0, ciText, plural, copyText, toast } from "./ui.js";
import { accRow, accTrack, axisRow, miniBars, heatTable } from "./charts.js";
import { viewer } from "./viewer.js";

const NAV = [["overview", "Overview"], ["specimens", "Specimens"], ["models", "Models"], ["proof", "Proof"], ["reproduce", "Reproduce"]];
const COND = { image: "Image", text_layer: "Text layer only", question_only: "Question only" };
const COND_COLOR = { image: "var(--s-image)", text_layer: "var(--s-text)", question_only: "var(--s-question)" };
const PIXEL_ONLY = ["label_geometry_mismatch", "legend_swap"];
const store = {
  get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};

const state = {
  runs: [], root: "runs", run: store.get("dg.run", "full"), spoilers: store.get("dg.spoilers", "0") === "1",
  revealed: new Set(), listIds: null,
  list: { run: null, filters: { family: [], difficulty: [], domain: [], probe: [], fault: [], variant: [] }, q: "", items: [], total: 0 },
  scope: "image", matrix: "fault",
};
let cleanups = [];
let token = 0;
const main = document.getElementById("view");

async function api(path) {
  const r = await fetch(path, { headers: { Accept: "application/json" } });
  if (!r.ok) {
    const body = await r.json().catch(() => ({}));
    throw Object.assign(new Error(body.detail || r.statusText), { status: r.status });
  }
  return r.json();
}
const run = () => state.runs.find((r) => r.id === state.run);
const label = (s) => String(s).replace(/_/g, " ");
const statusText = { ok: "Verified", partial: "Partial", missing: "Not run", fail: "Failed" };
const statusIcon = { ok: "check", partial: "half", missing: "none", fail: "cross" };
const status = (s, text) => h("span", { class: `status ${s}` }, icon(statusIcon[s]), text || statusText[s]);

function head(eyebrow, title, lede) {
  return h("header", { class: "page-head" }, h("p", { class: "eyebrow" }, eyebrow), h("h1", {}, title), lede ? h("p", { class: "lede" }, lede) : null);
}
function section(title, lede, ...body) {
  return h("section", { class: "section" },
    h("div", { class: "section-head" }, h("h2", {}, title), lede ? h("p", {}, lede) : null), ...body);
}
function notice(kind, ...kids) {
  return h("div", { class: `notice ${kind === "warn" ? "" : kind}` }, icon(kind === "warn" ? "warn" : "info"), h("div", {}, kids));
}
function cmd(text, note) {
  return h("div", { class: "cmd" }, h("pre", {}, note ? h("i", {}, `# ${note}\n`) : null, text),
    h("button", { class: "btn small", type: "button", "aria-label": "Copy command", onclick: () => copyText(text, "Command copied") }, icon("copy"), "Copy"));
}

// ---------------------------------------------------------------------- rail
function renderRail() {
  const nav = document.getElementById("nav");
  nav.replaceChildren(...NAV.map(([id, text]) => h("a", { href: `#/${id}`, "data-id": id }, icon(id), text)));
  const runs = document.getElementById("runs");
  runs.replaceChildren(...state.runs.map((r) => h("button", { class: "run-btn", type: "button", role: "radio",
    "aria-checked": String(r.id === state.run), onclick: () => selectRun(r.id) }, h("span", {}, r.label), h("small", {}, `${r.n_tasks} tasks`))));
  const r = run();
  document.getElementById("run-meta").textContent = r ? `seed ${r.seed ?? "?"}\ntasks #${r.tasks_sha || "?"}` : "";
  document.getElementById("run-meta").style.whiteSpace = "pre-line";
  syncSwitch();
}
function syncSwitch() {
  const b = document.getElementById("spoilers");
  b.setAttribute("aria-checked", String(state.spoilers));
  document.getElementById("spoilers-text").textContent = state.spoilers ? "Shown" : "Hidden";
}
function selectRun(id) {
  state.run = id; store.set("dg.run", id); state.listIds = null; state.revealed.clear();
  renderRail(); route();
}
function markNav(name) {
  document.querySelectorAll("#nav a").forEach((a) => (a.dataset.id === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
}

// ---------------------------------------------------------------------- overview
const LEDGER_LINK = {
  "Dataset built": ["#/specimens", "Browse specimens"], "Independent validation": ["#/proof", "Open proof"],
  "Mutation testing": ["#/proof", "Open proof"], "Reproducibility": ["#/proof", "Open proof"], "Human review": ["#/proof", "Open proof"],
  "No-model baselines": ["#/models", "Open models"], "Model runs": ["#/models", "Open models"], "Vision versus text-only": ["#/models", "Open models"],
};

function heroBlock(r, task) {
  const v = viewer({ run: r, task, eager: true });
  const out = h("div", { "aria-live": "polite" });
  let open = false, data = null;
  const btn = h("button", { class: "btn primary small", type: "button" }, "Reveal the fault");
  btn.addEventListener("click", async () => {
    if (!open) {
      btn.disabled = true;
      try {
        data ||= await api(`/api/runs/${r}/tasks/${task.id}?reveal=true`);
      } catch (e) { toast(`Could not load the answer key: ${e.message}`); btn.disabled = false; return; }
      v.setBoxes(data.boxes);
      out.replaceChildren(notice("info", h("p", {}, h("b", {}, data.fault ? `${data.fault.type}. ` : ""), data.answer), h("p", { class: "muted" }, data.evidence_text)));
      btn.textContent = "Hide the fault"; open = true; btn.disabled = false;
    } else {
      v.clearBoxes(); out.replaceChildren(); btn.textContent = "Reveal the fault"; open = false;
    }
  });
  return h("div", {}, v.el,
    h("div", { class: "caption-row" },
      h("p", {}, "Specimen ", h("span", { class: "mono" }, task.id), ". One panel is wrong. Hover the image for pixel coordinates and colour."), btn), out);
}

async function viewOverview() {
  const r = state.run;
  const o = await api(`/api/runs/${r}/overview`);
  const heroTask = o.hero ? await api(`/api/runs/${r}/tasks/${o.hero.task_id}`) : null;
  const models = o.headline.models;
  const partial = models.filter((m) => m.n_tasks && m.n_scored < m.n_tasks);
  const humanReview = o.checklist.find((c) => c.name === "Human review");

  const hero = h("div", { class: "hero" },
    h("div", { class: "hero-copy" },
      h("p", { class: "eyebrow" }, "DashGuard Bench · Visual Task Factory"),
      h("h1", {}, "A dashboard can load fine and still show the wrong thing."),
      h("p", { class: "lede" }, "Each specimen is a rendered operations dashboard with exactly one planted fault, or none. A model has to say whether it is faulty, what kind of fault it is, and which panel. Every answer is known by construction, and the facts that sit in the picture are measured a second time."),
      h("div", { class: "btn-row" }, h("a", { class: "btn primary", href: "#/specimens" }, "Browse specimens"), h("a", { class: "btn", href: "#/proof" }, "See the proof")),
      h("p", { class: "hero-note" }, "Try it: find the fault before you reveal it. The answer key stays hidden elsewhere in the console until you ask for it.")),
    heroTask ? heroBlock(r, heroTask) : null);

  const ledger = section("Evidence ledger", "What has been checked for this dataset, and where to verify it yourself.",
    h("ul", { class: "sheet ledger" }, o.checklist.map((c) => {
      const [href, text] = LEDGER_LINK[c.name] || ["#/proof", "Open proof"];
      return h("li", {}, status(c.state), h("span", { class: "name" }, c.name), h("span", { class: "detail" }, c.detail), h("a", { class: "verify", href }, `${text} →`));
    })));

  const top = models[0];
  const rows = models.map((m) => accRow({ name: m.name, sub: m.provider, cell: m.overall, color: "var(--s-image)",
    partial: m.n_tasks && m.n_scored < m.n_tasks ? `partial ${m.n_scored}/${m.n_tasks}` : null }));
  if (o.headline.best_baseline != null) {
    rows.push(accRow({ name: "Best no-model baseline", sub: "always says consistent", base: true, cell: { rate: o.headline.best_baseline, n: o.counts.audit + o.counts.probe } }));
  }
  const results = section("Results at a glance", "Accuracy on the image condition, with 95% Wilson intervals. Hatched bars are baselines that never see a model.",
    o.headline.ceiling ? notice("warn", h("p", {}, h("b", {}, "Ceiling effect. "), `The best models score ${pct(top.overall.rate, 0)} or close to it on this tier, so it cannot tell them apart. Read the intervals, not the order.`)) : null,
    models.length ? h("div", { class: "sheet pad" }, h("div", { class: "bars" }, rows, axisRow())) : notice("info", "No model has been evaluated on this dataset yet."),
    h("div", {}, h("a", { class: "btn", href: "#/models" }, "Full leaderboard and breakdowns →")));

  const c = o.counts;
  const dataset = section("What is in this dataset", "Balanced by fault family, domain, theme and difficulty so a colour or layout shortcut cannot win.",
    h("dl", { class: "facts" }, [["Tasks", c.tasks], ["Images", c.images], ["Scenarios", c.scenarios], ["Audit", c.audit], ["Probes", c.probe]]
      .map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))),
    h("div", { class: "cols-3" }, Object.entries(o.balance).map(([k, v]) => h("div", { class: "sheet pad" }, miniBars(k, v)))));

  const cav = [];
  cav.push("The images are synthetic dashboards. Nothing here claims the results transfer to real screenshots.");
  if (o.headline.ceiling) cav.push("The top models are at the ceiling on this tier, so differences between them are not resolved.");
  if (partial.length) cav.push(`${plural(partial.length, "run")} covered only part of the task set (${partial.map((m) => m.name).join(", ")}). Partial runs are flagged and should not be ranked against full runs.`);
  if (humanReview && humanReview.state !== "ok") cav.push("The sampled human review has not been completed yet: " + humanReview.detail);
  cav.push("Each model answered each task once, and the Claude Code route cannot set a temperature.");
  const caveats = section("Read this before you trust a number", null, h("ul", { class: "findings" }, h("li", {}, cav[0]), cav.slice(1).map((t) => h("li", {}, t))));

  return h("div", { class: "page" }, hero, ledger, results, dataset, caveats);
}

// ---------------------------------------------------------------------- specimens: list
function chipGroup(title, counts, key, keyMap) {
  const L = state.list;
  return h("div", { class: "fgroup", role: "group", "aria-label": title }, h("span", {}, title),
    Object.entries(counts).map(([text, n]) => {
      const val = keyMap ? keyMap[text] : text;
      const on = L.filters[key].includes(val);
      return h("button", { class: "chip", type: "button", "aria-pressed": String(on), "data-key": key, "data-val": val }, text, h("small", {}, n));
    }));
}

async function viewList() {
  const r = state.run, L = state.list;
  if (L.run !== r) Object.assign(L, { run: r, filters: { family: [], difficulty: [], domain: [], probe: [], fault: [], variant: [] }, q: "", items: [], total: 0 });
  if (!state.spoilers) { L.filters.fault = []; L.filters.variant = []; }
  const filters = h("section", { class: "sheet filters", "aria-label": "Filters" });
  const grid = h("div", { class: "cards" });
  const more = h("button", { class: "btn more", type: "button" }, "Show more");
  const count = h("p", { class: "muted", "aria-live": "polite" });
  let facets = null;

  const query = (offset) => {
    const p = new URLSearchParams();
    Object.entries(L.filters).forEach(([k, arr]) => arr.forEach((v) => p.append(k, v)));
    if (L.q) p.set("q", L.q);
    p.set("offset", offset); p.set("limit", "24");
    if (state.spoilers) p.set("spoilers", "true");
    return api(`/api/runs/${r}/tasks?${p}`);
  };
  const card = (it) => h("a", { class: "card", href: `#/specimens/${it.id}` },
    h("img", { src: `/media/${r}/${it.id}.jpg`, alt: "", width: 520, height: 325, loading: "lazy", decoding: "async" }),
    h("div", { class: "card-body" }, h("span", { class: "card-id" }, it.id),
      h("div", { class: "card-tags" }, h("span", { class: "tag" }, it.family === "audit" ? "Audit" : "Probe"), h("span", { class: "tag" }, `D${it.difficulty}`),
        h("span", { class: "tag" }, it.domain), it.probe ? h("span", { class: "tag" }, it.probe) : null,
        it.fault ? h("span", { class: it.fault.startsWith("Clean") ? "tag" : "tag fault" }, it.fault) : null)));
  function drawFilters() {
    const f = facets;
    const search = h("input", { class: "search", type: "search", placeholder: "Find by id", "aria-label": "Find a specimen by id", value: L.q });
    let t; search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { L.q = search.value.trim(); reload(); }, 200); });
    filters.replaceChildren(...[
      chipGroup("Family", f.family, "family"), chipGroup("Difficulty", f.difficulty, "difficulty"), chipGroup("Domain", f.domain, "domain"),
      Object.keys(f.probe).length ? chipGroup("Question type", f.probe, "probe", f.probe_keys) : null,
      state.spoilers && f.fault ? chipGroup("Fault", f.fault, "fault", f.fault_keys) : null,
      state.spoilers && f.variant ? chipGroup("Variant", f.variant, "variant") : null,
      h("div", { class: "fgroup" }, h("span", {}, "Search"), search,
        Object.values(L.filters).some((a) => a.length) || L.q ? h("button", { class: "btn small", type: "button", onclick: () => { Object.keys(L.filters).forEach((k) => (L.filters[k] = [])); L.q = ""; reload(); } }, "Clear filters") : null)].filter(Boolean));
    filters.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => {
      const arr = L.filters[b.dataset.key], v = b.dataset.val, i = arr.indexOf(v);
      if (i < 0) arr.push(v); else arr.splice(i, 1);
      reload();
    }));
  }
  function drawGrid() {
    grid.replaceChildren(...L.items.map(card));
    count.textContent = `${L.items.length} of ${L.total} specimens`;
    more.hidden = L.items.length >= L.total;
    if (!L.items.length) grid.replaceChildren(h("div", { class: "sheet empty-state", style: { gridColumn: "1 / -1" } }, h("h2", {}, "No specimens match"), h("p", { class: "muted" }, "Remove a filter to see more.")));
  }
  async function reload() {
    const d = await query(0);
    L.items = d.items; L.total = d.total; state.listIds = d.ids; facets = d.facets;
    drawFilters(); drawGrid();
  }
  more.addEventListener("click", async () => {
    more.disabled = true;
    try { const d = await query(L.items.length); L.items = L.items.concat(d.items); drawGrid(); } finally { more.disabled = false; }
  });
  await reload();
  return h("div", { class: "page" },
    head("Specimens", "Browse the dashboards", "Each specimen is one image plus the question a model receives. Open one, look for the fault, then reveal the answer key."),
    filters, count, grid, h("div", { class: "btn-row", style: { justifyContent: "center" } }, more));
}

// ---------------------------------------------------------------------- specimens: detail
function keyOpen(t) {
  return h("div", { class: "key-open" },
    h("div", { class: "meta-row" }, t.fault ? h("span", { class: "tag fault" }, t.fault.type) : h("span", { class: "tag" }, t.family === "audit" ? "No fault planted" : "Probe"),
      h("span", { class: "tag" }, `variant: ${label(t.variant)}`)),
    h("p", { class: "answer" }, t.answer), h("p", { class: "evidence" }, h("b", {}, "Evidence in the image: "), t.evidence_text));
}
function validationPanel(t) {
  return h("section", { class: "panel" }, h("header", {}, h("h3", {}, "Validation checks")),
    t.validation.length ? h("ul", { class: "checks" }, t.validation.map((c) => h("li", {}, c.passed ? status("ok", "Pass") : status(c.severity === "warn" ? "partial" : "fail", c.severity === "warn" ? "Warn" : "Fail"),
      h("span", {}, label(c.check)), c.detail ? h("small", {}, c.detail) : null))) : h("div", { class: "muted" }, "No validation report for this task."));
}
function modelsPanel(t) {
  const ok = (m) => (m.correct === true ? h("span", { class: "verdict ok" }, "Correct") : m.correct === false ? h("span", { class: "verdict bad" }, "Wrong") : h("span", { class: "verdict na" }, "No score"));
  return h("section", { class: "panel" }, h("header", {}, h("h3", {}, "Model responses")),
    t.models.length ? h("ul", { class: "runs-list" }, t.models.map((m) => h("li", {}, ok(m),
      h("span", {}, m.run, m.kind === "baseline" ? h("span", { class: "tag base", style: { marginLeft: ".4rem" } }, "baseline") : null, m.score != null ? h("small", { class: "num muted", style: { marginLeft: ".5rem" } }, `score ${m.score.toFixed(2)}`) : null),
      h("details", { class: "resp" }, h("summary", {}, m.error ? "Error" : `Response${m.error_category ? ` · ${label(m.error_category)}` : ""}`),
        h("pre", {}, m.error || m.raw_text || "(none)"), m.parsed ? h("pre", {}, JSON.stringify(m.parsed, null, 1)) : null)))) : h("div", { class: "muted" }, "No scored runs for this dataset yet."));
}

async function viewDetail(id) {
  const r = state.run;
  const want = state.spoilers || state.revealed.has(id);
  let t = await api(`/api/runs/${r}/tasks/${id}${want ? "?reveal=true" : ""}`);
  const v = viewer({ run: r, task: t, eager: true });
  const ids = state.listIds && state.listIds.includes(id) ? state.listIds : null;
  const at = ids ? ids.indexOf(id) : t.index;
  const prev = ids ? ids[at - 1] : t.prev, next = ids ? ids[at + 1] : t.next;
  const total = ids ? ids.length : t.total;

  const keyBody = h("div");
  const leftExtras = h("div", { style: { display: "flex", flexDirection: "column", gap: "1rem", marginTop: "1rem" } });
  const extras = h("div", { style: { display: "flex", flexDirection: "column", gap: "1rem" } });
  const toggle = h("button", { class: "btn small", type: "button" });
  const keyPanel = h("section", { class: "panel" }, h("header", {}, h("h3", {}, "Answer key"), toggle), keyBody);

  // The evidence class and capability tags of an audit are fault-type hints: the server only sends them
  // with the answer key, so they appear here after the reveal (probes always carry them).
  const skillTags = h("span", { style: { display: "contents" } });
  function paintSkillTags() {
    const evidenceTitle = { text: "Answerable from the printed text", visual: "Needs the pixels", mixed: "Needs both text and pixels" }[t.evidence];
    skillTags.replaceChildren(...(t.evidence ? [h("span", { class: "tag", title: evidenceTitle }, `evidence: ${t.evidence}`)] : []),
      ...(t.capabilities || []).map((c) => h("span", { class: "tag" }, c)));
  }

  function paint() {
    paintSkillTags();
    if (t.revealed) {
      v.setBoxes(t.boxes); keyBody.replaceChildren(keyOpen(t));
      leftExtras.replaceChildren(validationPanel(t)); extras.replaceChildren(modelsPanel(t));
      toggle.textContent = "Hide"; toggle.hidden = state.spoilers;
    } else {
      v.clearBoxes();
      keyBody.replaceChildren(h("div", { class: "key-hidden" }, h("p", { class: "muted" }, "Look for the fault first. The key shows the reference answer, the evidence and how each model did."),
        h("button", { class: "btn primary", type: "button", onclick: flip }, "Reveal answer key  (R)")));
      leftExtras.replaceChildren(); extras.replaceChildren(); toggle.hidden = true;
    }
  }
  async function flip() {
    if (t.revealed && !state.spoilers) { state.revealed.delete(id); t = await api(`/api/runs/${r}/tasks/${id}`); }
    else if (!t.revealed) { state.revealed.add(id); t = await api(`/api/runs/${r}/tasks/${id}?reveal=true`); }
    paint();
  }
  toggle.addEventListener("click", flip);
  paint();

  const go = (to) => to && (location.hash = `#/specimens/${to}`);
  const onKey = (e) => {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "r" || e.key === "R") flip();
    else if (e.key === "ArrowLeft") go(prev); else if (e.key === "ArrowRight") go(next);
  };
  document.addEventListener("keydown", onKey);
  cleanups.push(() => document.removeEventListener("keydown", onKey));

  const nav = h("div", { class: "crumbs" }, h("a", { class: "btn small", href: "#/specimens" }, "← All specimens"), h("span", { class: "spacer" }),
    h("span", { class: "muted num" }, `${at + 1} of ${total}`),
    h("a", { class: "btn small", href: prev ? `#/specimens/${prev}` : null, "aria-disabled": String(!prev), "aria-label": "Previous specimen" }, "←"),
    h("a", { class: "btn small", href: next ? `#/specimens/${next}` : null, "aria-disabled": String(!next), "aria-label": "Next specimen" }, "→"));
  const meta = h("div", { class: "meta-row" }, h("span", { class: "tag" }, t.family === "audit" ? "Audit" : `Probe · ${t.probe}`), h("span", { class: "tag" }, `Difficulty ${t.difficulty}`),
    h("span", { class: "tag" }, t.domain), h("span", { class: "tag" }, `${t.theme} theme`), skillTags);

  return h("div", { class: "page" }, nav,
    h("div", { class: "specimen-grid" },
      h("div", {}, v.el, h("div", { class: "caption-row" }, h("p", {}, "Specimen ", h("span", { class: "mono" }, t.id)), h("a", { class: "btn small", href: `/media/${r}/${id}.png`, download: `${id}.png` }, icon("down"), "Download image")), leftExtras),
      h("div", { class: "inspector" }, meta,
        h("section", { class: "panel" }, h("header", {}, h("h3", {}, "Question sent to the model"),
          h("button", { class: "btn small", type: "button", onclick: () => copyText(t.question, "Question copied") }, icon("copy"), "Copy")), h("div", {}, h("div", { class: "question" }, t.question))),
        keyPanel, extras)));
}

// ---------------------------------------------------------------------- models
async function viewModels() {
  const r = state.run;
  const m = await api(`/api/runs/${r}/models`);
  const box = h("div", { class: "page" });
  const shown = () => m.runs.filter((x) => state.scope === "all" || x.condition === "image");
  const real = m.runs.filter((x) => x.kind === "model" && x.condition === "image");
  const top = real.length ? Math.max(...real.map((x) => (x.overall ? x.overall.rate : 0))) : 0;
  const partial = m.runs.filter((x) => x.kind === "model" && x.n_tasks && x.n_scored < x.n_tasks);
  const errored = m.runs.filter((x) => x.api_error && x.api_error.k > 0);

  const lbHost = h("div", { class: "sheet scroll" });
  function drawBoard() {
    const rows = shown(), models = rows.filter((x) => x.kind !== "baseline"), bases = rows.filter((x) => x.kind === "baseline");
    const tr = (x) => h("tr", {},
      h("td", {}, h("b", {}, x.name), h("div", { class: "muted mono", style: { fontSize: ".7rem" } }, x.provider)),
      h("td", {}, h("span", { class: "tag" }, COND[x.condition] || x.condition), x.mock ? h("span", { class: "tag mock", style: { marginLeft: ".3rem" } }, "mock") : null),
      h("td", { class: "r num" }, `${x.n_scored}${x.n_tasks ? `/${x.n_tasks}` : ""}`, x.n_tasks && x.n_scored < x.n_tasks ? h("div", {}, h("span", { class: "tag partial" }, "partial")) : null,
        x.api_error && x.api_error.k > 0 ? h("div", {}, h("span", { class: "tag mock", title: "Calls that failed; scored as wrong" }, `${x.api_error.k} API errors`)) : null),
      h("td", { style: { minWidth: "15rem" } }, h("div", { style: { display: "grid", gridTemplateColumns: "1fr 8.2rem", gap: ".7rem", alignItems: "center" } },
        accTrack(x.overall, { base: x.kind === "baseline", partial: x.n_tasks && x.n_scored < x.n_tasks, color: COND_COLOR[x.condition] }),
        h("span", { class: "num" }, h("b", {}, x.overall ? pct(x.overall.rate) : "n/a"), x.overall && ciText(x.overall) ? h("small", { class: "muted", style: { display: "block", fontSize: ".66rem" } }, `${ciText(x.overall)}`) : null))),
      h("td", { class: "r num" }, x.audit ? pct0(x.audit.rate) : "–"), h("td", { class: "r num" }, x.probe ? pct0(x.probe.rate) : "–"),
      h("td", { class: "r num" }, x.f1 != null ? x.f1.toFixed(2) : "–"),
      h("td", { class: "r num" }, x.false_alarm ? `${pct0(x.false_alarm.rate)}` : "–", x.false_alarm ? h("small", { class: "muted", style: { display: "block", fontSize: ".66rem" } }, `n=${x.false_alarm.n}`) : null));
    lbHost.replaceChildren(h("table", { class: "log" },
      h("thead", {}, h("tr", {}, h("th", {}, "Model"), h("th", {}, "Condition"), h("th", { class: "r" }, "Scored"), h("th", {}, "Accuracy · 95% interval"), h("th", { class: "r", title: "Accuracy on audit tasks" }, "Audit"),
        h("th", { class: "r", title: "Accuracy on single-capability probe questions" }, "Probe"), h("th", { class: "r", title: "Detection macro-F1 (consistent vs faulty)" }, "Det. F1"),
        h("th", { class: "r", title: "Share of clean dashboards wrongly flagged as faulty" }, "False alarms"))),
      h("tbody", {}, models.map(tr), bases.length ? h("tr", { class: "sep" }, h("td", { colspan: 7 }, "No-model baselines")) : null, bases.map(tr))));
  }
  drawBoard();
  const scope = h("div", { class: "seg", role: "group", "aria-label": "Leaderboard scope" },
    [["image", "Image condition"], ["all", "All conditions"]].map(([k, text]) => h("button", { type: "button", "aria-pressed": String(state.scope === k), onclick: (e) => {
      state.scope = k; scope.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); drawBoard(); } }, text)));

  const leaderboard = section("Leaderboard", "Models are ranked by overall accuracy. Baselines never see a model. Exports are in Reproduce.",
    top >= 0.99 ? notice("warn", h("p", {}, h("b", {}, "Ceiling effect. "), "The top models are at or near 100% on this dataset, so it cannot separate them. Treat the order as unresolved and compare the intervals.")) : null,
    errored.length ? notice("warn", h("p", {}, h("b", {}, "API errors in the data. "), `${errored.map((x) => `${x.label} (${x.api_error.k} of ${x.api_error.n})`).join(", ")} contain tasks where the model never answered because the call failed. Those rows are scored as wrong, so these accuracies are understated until the failed tasks are re-run.`)) : null,
    partial.length ? notice("warn", h("p", {}, h("b", {}, "Partial runs. "), `${partial.map((x) => `${x.name} (${x.n_scored} of ${x.n_tasks})`).join(", ")} did not score every task. Do not rank them against full runs.`)) : null,
    scope, lbHost);

  const heatHost = h("div", { class: "sheet pad" });
  const matrixNote = { fault: "Rows are fault families; the last row is the clean control. Each cell prints its accuracy and task count.",
    probe: "Single-capability questions about one dashboard.", capability: "Each task can carry several capability tags." };
  const note = h("p", { class: "muted" });
  function drawHeat() { heatHost.replaceChildren(heatTable(m.matrices[state.matrix])); note.textContent = matrixNote[state.matrix]; }
  drawHeat();
  const mseg = h("div", { class: "seg", role: "group", "aria-label": "Breakdown" },
    [["fault", "By fault type"], ["probe", "By question type"], ["capability", "By capability"]].map(([k, text]) => h("button", { type: "button", "aria-pressed": String(state.matrix === k), onclick: (e) => {
      state.matrix = k; mseg.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget))); drawHeat(); } }, text)));
  const misses = section("Where models miss", "Accuracy by category on the image condition. Darker is more accurate; hatched cells have no tasks.", mseg, note, heatHost);

  // vision necessity
  const multi = m.conditions.entities.filter((e) => Object.keys(e.conditions).length > 1);
  const legend = h("div", { class: "legend" }, Object.entries(COND).map(([k, t]) => h("span", {}, h("i", { style: { background: COND_COLOR[k] } }), t)));
  const condCards = multi.map((e) => h("div", { class: "sheet cond-card" }, h("h4", {}, e.name),
    Object.keys(COND).map((c) => {
      const cell = e.conditions[c];
      return h("div", { class: "cond-row" }, h("span", {}, COND[c]), cell ? accTrack(cell, { color: COND_COLOR[c] }) : h("div", { class: "track" }),
        h("span", { class: "num" }, cell ? h("b", {}, pct(cell.rate)) : h("span", { class: "muted" }, "not run"), cell && ciText(cell) ? h("small", { class: "muted", style: { display: "block", fontSize: ".66rem" } }, ciText(cell)) : null));
    })));
  const pix = [];
  for (const e of multi) for (const c of ["text_layer", "question_only"]) {
    if (!e.conditions[c]) continue;
    const agg = (cond) => PIXEL_ONLY.reduce((a, k) => { const x = (e.by_fault[k] || {})[cond]; return x && x.k != null ? { k: a.k + x.k, n: a.n + x.n } : a; }, { k: 0, n: 0 });
    const without = agg(c), withImg = agg("image");
    if (without.n) pix.push([e.name, COND[c], without, withImg]);
  }
  const vision = section("Does the task need vision?", "The same model answers with the image, with only the text printed on the dashboard, and with the question alone. A gap proves the answer is in the pixels.",
    multi.length ? h("div", {}, legend, h("div", { class: "cols-2", style: { marginTop: ".9rem" } }, condCards)) : notice("info", "Only the image condition has been run for these models."),
    pix.length ? h("div", { class: "sheet scroll" }, h("table", { class: "log" }, h("caption", { class: "sr" }, "Faults only the pixels reveal"),
      h("thead", {}, h("tr", {}, h("th", {}, "Faults only the image can reveal"), h("th", {}, "Condition"), h("th", { class: "r" }, "Without the image"), h("th", { class: "r" }, "With the image"))),
      h("tbody", {}, pix.map(([n, c, a, b]) => h("tr", {}, h("td", {}, h("b", {}, n), h("div", { class: "muted", style: { fontSize: ".72rem" } }, "bar height vs printed label, legend colour swap")), h("td", {}, h("span", { class: "tag" }, c)),
        h("td", { class: "r num" }, h("b", {}, `${a.k} of ${a.n}`)), h("td", { class: "r num" }, b.n ? `${b.k} of ${b.n}` : "–")))))) : null);

  const groups = {};
  m.findings.forEach((f) => (groups[f.group] ||= []).push(f.text));
  const findings = section("What the data says", "Generated from the metrics with their sample sizes. No language model wrote these sentences. Open a group to read it.",
    h("div", { class: "findings" }, Object.entries(groups).map(([g, items], i) => h("details", { class: "sheet fdetails", open: i === 0 }, h("summary", {}, h("b", {}, g), h("span", { class: "muted" }, ` · ${plural(items.length, "statement")}`)),
      h("ul", {}, items.map((t) => h("li", {}, t)))))));

  box.append(head("Models", "How the models did", "Detect, classify and localise: a task counts as correct only when the detection is right and, for a faulty dashboard, the fault type and the panel are both right."),
    leaderboard, misses, vision, findings);
  return box;
}

// ---------------------------------------------------------------------- proof
async function viewProof() {
  const r = state.run;
  const p = await api(`/api/runs/${r}/proof`);
  const v = p.validation, mu = p.mutation, rp = p.repro, rv = p.review;
  const rows = [];
  rows.push([v.n_total ? (v.n_pass === v.n_total ? "ok" : "fail") : "missing", "Independent validation",
    v.n_total ? `${v.n_pass} of ${v.n_total} generated tasks pass every error-level check; ${v.rejected.length} were rejected before shipping.` : "No validation reports found.",
    "Bar heights, light colours and legend swatches are re-measured from the PNG; printed text is compared with the renderer's own record (not OCR). The measuring code never imports the generator."]);
  rows.push([mu ? (mu.n_caught === mu.n_mutants && !mu.survivors ? "ok" : "fail") : "missing", "Mutation testing",
    mu ? `${mu.n_caught} of ${mu.n_mutants} deliberately corrupted tasks were rejected, across ${mu.n_kinds} kinds of corruption; ${mu.survivors} survived.` : "validation_mutation.json not found.",
    "If the validator were weak, corrupted answers, images or fault records would slip through."]);
  rows.push([rp ? (rp.identical && !rp.image_hash_mismatches ? "ok" : "fail") : "missing", "Reproducibility",
    rp ? `Two builds from seed ${rp.seed} are ${rp.identical ? "identical" : "different"}; ${rp.image_hash_mismatches} of ${rp.n_images} image hashes differ. Tasks hash ${(rp.tasks_sha256 || "").slice(0, 12)}.` : "repro.json not found.",
    "The tasks are a function of the seed. Images are identical on the same pinned software stack; other stacks give the same tasks but slightly different pixels."]);
  rows.push([rv ? (rv.n_reviewed ? "ok" : "partial") : "missing", "Human review",
    rv ? `${rv.n_reviewed} of ${rv.n_rows} sampled tasks have a verdict.` : "No human_review/review.csv.",
    rv && !rv.n_reviewed ? "Pending: the team checks each sampled task and fills the answer_correct column." : "A person checks that the question is clear and the answer is right."]);

  const certificate = section("Claims and the evidence for them", "Each row states what is claimed, what was measured, and how to run the check again.",
    h("ul", { class: "sheet ledger" }, rows.map(([s, name, detail, why]) => h("li", {}, status(s), h("span", { class: "name" }, name),
      h("span", { class: "detail" }, detail, h("div", { class: "muted", style: { marginTop: ".2rem" } }, why)), h("a", { class: "verify", href: "#/reproduce" }, "How to re-run →")))));

  const checks = section("What the validator checks", "Pass rate of each check over every generated task, with a 95% interval.",
    h("div", { class: "sheet pad" }, v.checks.length ? h("div", { class: "bars" }, v.checks.map((c) => accRow({ name: label(c.name), sub: `${c.passed} of ${c.n} pass${c.warn ? ` · ${c.warn} warn` : ""}`, cell: { rate: c.rate, n: c.n, lo: c.ci_low, hi: c.ci_high }, color: "var(--pass)" })), axisRow()) : h("p", { class: "muted" }, "No validation reports.")));

  const allCaught = mu && mu.by_kind.every((k) => k.caught === k.n);
  const kinds = mu ? section("Mutation testing by kind of corruption", `${mu.n_kinds} kinds. A caught mutant is one the validator refused.`,
    h("details", { class: "sheet fdetails" }, h("summary", {}, h("b", {}, allCaught ? `All ${mu.n_kinds} kinds caught` : "Some corruptions survived"), h("span", { class: "muted" }, " · open the list")),
      h("div", { class: "scroll" }, h("table", { class: "log" }, h("thead", {}, h("tr", {}, h("th", {}, "Corruption"), h("th", { class: "r" }, "Caught"), h("th", {}, ""))),
        h("tbody", {}, mu.by_kind.map((k) => h("tr", {}, h("td", {}, label(k.kind)), h("td", { class: "r num" }, `${k.caught} of ${k.n}`),
          h("td", { style: { width: "40%" } }, accTrack({ rate: k.n ? k.caught / k.n : 0, n: k.n }, { color: k.caught === k.n ? "var(--pass)" : "var(--fail)" }))))))))) : null;

  const integrity = section("Integrity rules", null, h("ul", { class: "findings" }, p.integrity.map((t) => h("li", {}, t))));
  const mf = p.manifest;
  const env = section("Build record", "Enough to rebuild this dataset and compare it with the one you are looking at.",
    h("div", { class: "sheet pad" }, h("dl", { class: "mono", style: { display: "grid", gridTemplateColumns: "10rem 1fr", gap: ".35rem 1rem", fontSize: ".76rem" } },
      [["tier", mf.tier], ["seed", mf.seed], ["tasks sha256", mf.tasks_sha256], ["dashguard", mf.dashguard_version], ...Object.entries(mf.versions || {})]
        .flatMap(([k, val]) => [h("dt", { class: "muted" }, k), h("dd", { style: { overflowWrap: "anywhere" } }, String(val ?? "?"))]))));
  return h("div", { class: "page" }, head("Proof", "Why the answers can be trusted", "A benchmark is only as good as its answer key. Here is how this one is built, checked and attacked."),
    certificate, checks, kinds, integrity, env);
}

// ---------------------------------------------------------------------- reproduce
async function viewReproduce() {
  const r = run();
  const dir = `runs/${r.id}`, tier = r.tier === "hard" ? " --tier hard" : "";
  const dl = (what, fmt, text) => h("a", { class: "btn small", href: `/api/runs/${r.id}/export/${what}?fmt=${fmt}${what === "tasks" && state.spoilers ? "&spoilers=true" : ""}`, download: "" }, icon("down"), text);
  return h("div", { class: "page" }, head("Reproduce", "Run it yourself", `The commands below use the dataset you have selected (${r.label.toLowerCase()}, seed ${r.seed}). Everything is deterministic and needs no browser.`),
    h("div", { class: "steps" },
      h("div", { class: "step" }, h("h3", {}, "Rebuild"), h("div", { class: "stack" }, h("p", {}, "Generate the images, questions and answer keys from the seed, then validate every task."),
        cmd(`python3 -m dashguard build --out ${dir}${tier}`))),
      h("div", { class: "step" }, h("h3", {}, "Check"), h("div", { class: "stack" }, h("p", {}, "Corrupt tasks on purpose and confirm the validator rejects them, then rebuild from the seed and compare every hash."),
        cmd(`python3 -m dashguard mutation --out ${dir}\npython3 -m dashguard repro --out ${dir}`))),
      h("div", { class: "step" }, h("h3", {}, "Evaluate"), h("div", { class: "stack" }, h("p", {}, "Run any model over the blind pack. Put keys in .env (it is git-ignored) or export them. Models see only the image and question."),
        cmd(`python3 -m dashguard baselines --out ${dir}\npython3 -m dashguard eval --out ${dir} --provider gemini --model <model-id>`, "providers: anthropic, openai, gemini, groq, openrouter, claude_cli"))),
      h("div", { class: "step" }, h("h3", {}, "Report"), h("div", { class: "stack" }, h("p", {}, "Rebuild the static HTML report, or open this console again."),
        cmd(`python3 -m dashguard report --out ${dir}\npython3 -m dashguard serve --runs runs`))),
      h("div", { class: "step" }, h("h3", {}, "Docker"), h("div", { class: "stack" }, h("p", {}, "The same pipeline in the standard container, running as your own user."),
        cmd('docker build -t dashguard .\ndocker run --rm --user "$(id -u):$(id -g)" -v "$PWD/runs:/app/runs" dashguard'))),
      h("div", { class: "step" }, h("h3", {}, "Export"), h("div", { class: "stack" }, h("p", {}, state.spoilers ? "Task exports include fault types because the answer key is shown." : "Task exports leave out fault types while the answer key is hidden."),
        h("div", { class: "btn-row" }, dl("leaderboard", "csv", "Leaderboard CSV"), dl("leaderboard", "json", "Leaderboard JSON"), dl("tasks", "csv", "Task list CSV"))))));
}

// ---------------------------------------------------------------------- boot and routing
function errorView(e) {
  const missing = e.status === 404;
  return h("div", { class: "page" }, head("Error", missing ? "That is not in this dataset" : "Something went wrong"),
    h("div", { class: "notice err" }, icon("warn"), h("div", {}, h("p", {}, e.message || "Request failed."),
      h("p", {}, missing ? "Pick another dataset in the left rail, or go back to the overview." : "Check that the server is still running and reload the page."))),
    h("div", { class: "btn-row" }, h("a", { class: "btn", href: "#/overview" }, "Go to overview")));
}

async function route() {
  const my = ++token;
  cleanups.forEach((f) => f()); cleanups = [];
  const [name, arg] = (location.hash.replace(/^#\/?/, "") || "overview").split("/");
  const views = { overview: viewOverview, specimens: arg ? viewDetail : viewList, models: viewModels, proof: viewProof, reproduce: viewReproduce };
  const view = views[name] || viewOverview;
  markNav(views[name] ? name : "overview");
  main.replaceChildren(h("div", { class: "page" }, h("div", { class: "skeleton", style: { minHeight: "14rem" } })));
  try {
    const node = await view(arg);
    if (my !== token) return;
    main.replaceChildren(node);
    window.scrollTo(0, 0);
    document.title = `${NAV.find(([id]) => id === name)?.[1] || "Overview"} · DashGuard Console`;
  } catch (e) {
    if (my !== token) return;
    main.replaceChildren(errorView(e));
  }
}

async function boot() {
  document.getElementById("spoilers").addEventListener("click", () => {
    state.spoilers = !state.spoilers; store.set("dg.spoilers", state.spoilers ? "1" : "0"); syncSwitch(); route();
  });
  try {
    const health = await api("/api/health");
    state.root = health.root || "runs";
    state.runs = await api("/api/runs");
  } catch (e) { main.replaceChildren(errorView(e)); return; }
  renderRail();
  if (!state.runs.length) {
    main.replaceChildren(h("div", { class: "page" }, head("Console", "No datasets found", `There is no run with a dataset in ${state.root}.`),
      h("div", { class: "stack", style: { display: "flex", flexDirection: "column", gap: ".6rem" } }, h("p", {}, "Build a small one in under a minute, then reload this page:"), cmd("python3 -m dashguard build --out runs/demo --smoke"))));
    return;
  }
  if (!run()) { state.run = state.runs[0].id; renderRail(); }
  window.addEventListener("hashchange", route);
  route();
}
boot();
