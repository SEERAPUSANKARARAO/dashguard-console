"""A tiny document model rendered to self-contained HTML and plain Markdown from the same blocks.

Blocks carry the numbers once; ``render_html`` and ``render_md`` only format them, so report.md and
index.html can never disagree. Text supports ``**bold**``, ``code`` and ``[text](url)`` only.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Optional

from dashguard.report.charts import Chart, css_variables

# --------------------------------------------------------------------------- #
# blocks
# --------------------------------------------------------------------------- #


@dataclass
class Para:
    text: str
    lede: bool = False


@dataclass
class SubHead:
    text: str


@dataclass
class Bullets:
    items: list[str]


@dataclass
class Tile:
    label: str
    value: str
    sub: str = ""


@dataclass
class Tiles:
    items: list[Tile]


@dataclass
class CheckItem:
    name: str
    state: str  # "ok" | "partial" | "missing"
    detail: str


@dataclass
class Checklist:
    items: list[CheckItem]


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]]
    caption: str = ""
    num_cols: tuple[int, ...] = ()  # right-aligned columns
    note: str = ""


@dataclass
class Figure:
    chart: Chart
    title: str
    shows: str  # what is plotted
    proves: str  # what the figure demonstrates (plain English)
    table: Optional[Table] = None  # accessible data view
    filename: str = ""


@dataclass
class Callout:
    text: str
    title: str = ""
    kind: str = "note"  # note | warn


@dataclass
class NotRun:
    """A section whose evidence does not exist yet: drawn like the blank panel the benchmark studies."""

    title: str
    what: str
    command: str = ""


@dataclass
class Card:
    title: str
    tags: list[str]
    image_uri: str = ""
    image_alt: str = ""
    image_rel: str = ""
    rows: list[tuple[str, str]] = field(default_factory=list)
    exact_question: str = ""
    answers: list[tuple[str, str, str]] = field(default_factory=list)  # (model, "correct"/"wrong", text)


@dataclass
class Gallery:
    cards: list[Card]


@dataclass
class Code:
    text: str


@dataclass
class RawHtml:
    html: str
    md: str = ""


@dataclass
class MockBox:
    title: str
    blocks: list


@dataclass
class Section:
    id: str
    title: str
    eyebrow: str = ""
    blocks: list = field(default_factory=list)


@dataclass
class Doc:
    title: str
    subtitle: str
    meta: list[str]
    sections: list[Section]
    footer: str = ""


# --------------------------------------------------------------------------- #
# inline text
# --------------------------------------------------------------------------- #
_INLINE = re.compile(r"\*\*(.+?)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?://[^)\s]+)\)")


def inline_html(s: str) -> str:
    out, pos = [], 0
    for m in _INLINE.finditer(s):
        out.append(html.escape(s[pos:m.start()]))
        if m.group(1) is not None:
            out.append(f"<strong>{html.escape(m.group(1))}</strong>")
        elif m.group(2) is not None:
            out.append(f"<code>{html.escape(m.group(2))}</code>")
        else:
            out.append(f'<a href="{html.escape(m.group(4), quote=True)}" rel="noopener">{html.escape(m.group(3))}</a>')
        pos = m.end()
    out.append(html.escape(s[pos:]))
    return "".join(out)


def _esc(s: str) -> str:
    return html.escape(str(s))


# --------------------------------------------------------------------------- #
# CSS
# --------------------------------------------------------------------------- #
_PAGE_LIGHT = ("--page:#f7f7f6;--surface:var(--dg-surface);--ink:var(--dg-ink);--ink2:var(--dg-ink2);"
               "--line:#e2e2e0;--soft:#f0f0ee;--accent:var(--dg-s1);--good:#006c10;--warnc:#8a5a00;"
               "--warnbg:#fff6df;--okbg:#e9f6ec;--hatch:#d9d9d6;")
_PAGE_DARK = ("--page:#0e0e0e;--surface:var(--dg-surface);--ink:var(--dg-ink);--ink2:var(--dg-ink2);"
              "--line:#2c2c2c;--soft:#202020;--accent:var(--dg-s1);--good:#53c556;--warnc:#f2b84b;"
              "--warnbg:#2a2312;--okbg:#14261a;--hatch:#333333;")

_RULES = """
*{box-sizing:border-box}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--page);color:var(--ink);font:15.5px/1.62 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;font-feature-settings:"ss01"}
code,.mono,.eyebrow,.chip,th,.tile .l,.proves .k,.state{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"DejaVu Sans Mono",monospace}
a{color:var(--accent);text-underline-offset:2px}
a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:3px}
.skip{position:absolute;left:-999px;top:0;background:var(--surface);padding:8px 12px;z-index:10}
.skip:focus{left:8px;top:8px}
.layout{display:grid;grid-template-columns:208px minmax(0,1fr);gap:0 40px;max-width:1240px;margin:0 auto;padding:0 28px}
.rail{position:sticky;top:0;align-self:start;height:100vh;overflow:auto;padding:28px 0 28px;font-size:13px}
.rail .brand{display:flex;gap:10px;align-items:center;font-weight:700;letter-spacing:-.01em;margin-bottom:22px;font-size:14px}
.rail .mark{width:26px;height:20px;border:1.5px solid var(--ink);border-radius:3px;position:relative;flex:none}
.rail .mark:before{content:"";position:absolute;left:3px;top:3px;width:8px;height:3px;background:var(--ink)}
.rail .mark:after{content:"";position:absolute;inset:8px 3px 3px 3px;background:repeating-linear-gradient(135deg,transparent 0 3px,var(--ink2) 3px 4px)}
.rail ol{list-style:none;margin:0;padding:0}
.rail li a{display:block;padding:5px 0 5px 12px;border-left:2px solid var(--line);color:var(--ink2);text-decoration:none}
.rail li a:hover{color:var(--ink);border-left-color:var(--accent)}
main{min-width:0;padding:44px 0 80px;max-width:960px}
.masthead{padding-bottom:26px;border-bottom:1px solid var(--line);margin-bottom:8px}
.eyebrow{font-size:11.5px;letter-spacing:.09em;text-transform:uppercase;color:var(--ink2);margin:0 0 10px}
h1{font-size:clamp(1.9rem,3.6vw,2.7rem);line-height:1.08;letter-spacing:-.025em;margin:0 0 14px;font-weight:720}
h2{font-size:1.55rem;letter-spacing:-.018em;line-height:1.2;margin:0 0 14px;font-weight:680}
h3{font-size:1.04rem;margin:26px 0 10px;font-weight:650;letter-spacing:-.005em}
section{padding:42px 0 6px;border-bottom:1px solid var(--line)}
section:last-of-type{border-bottom:0}
section>.eyebrow{margin-bottom:6px}
p{margin:0 0 13px;max-width:72ch}
p.lede{font-size:1.12rem;line-height:1.55;max-width:66ch;color:var(--ink)}
.meta{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12px;color:var(--ink2);margin-top:14px}
.meta span{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
ul.b{margin:0 0 14px;padding-left:1.15em;max-width:74ch}ul.b li{margin:0 0 6px}
code{font-size:.86em;background:var(--soft);padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
pre{background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:12px 14px;overflow:auto;font-size:12.5px;line-height:1.5;margin:0 0 16px}
pre code{background:none;padding:0}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:10px;margin:18px 0 8px}
.tile{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:12px 14px 12px}
.tile .l{font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;color:var(--ink2)}
.tile .v{font-size:1.85rem;font-weight:700;letter-spacing:-.02em;line-height:1.15;margin:3px 0 1px;font-variant-numeric:tabular-nums}
.tile .s{font-size:12px;color:var(--ink2);line-height:1.35}
.check{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:0;border:1px solid var(--line);border-radius:8px;background:var(--surface);overflow:hidden;margin:16px 0 10px}
.check .it{display:grid;grid-template-columns:18px 1fr;gap:3px 10px;padding:11px 14px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);margin:0 -1px -1px 0}
.check .it .nm{font-weight:620;font-size:13.5px}
.check .it .dt{grid-column:2;font-size:12px;color:var(--ink2);line-height:1.4}
.light{width:14px;height:14px;border-radius:50%;margin-top:4px;border:2px solid var(--ink2);position:relative}
.light.ok{background:var(--dg-s6);border-color:var(--dg-s6)}
.light.partial{background:var(--dg-s4);border-color:var(--dg-s4)}
.light.missing{background:transparent;border-color:var(--ink2);border-style:dashed}
.state{font-size:10px;letter-spacing:.07em;text-transform:uppercase;margin-left:6px;color:var(--ink2);font-weight:600}
.state.ok{color:var(--good)}.state.partial{color:var(--warnc)}
table{border-collapse:collapse;width:100%;font-size:13.5px;font-variant-numeric:tabular-nums}
th{font-size:10.5px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink2);text-align:left;font-weight:600;padding:8px 10px;border-bottom:1.5px solid var(--ink)}
td{padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}
td.n,th.n{text-align:right}
td.n{white-space:nowrap}
td:first-child{min-width:9em}
tbody tr:hover td{background:var(--soft)}
.tbl{overflow-x:auto;margin:6px 0 18px;background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:2px 6px 6px}
.tbl .cap{font-size:12.5px;color:var(--ink2);padding:8px 10px 0}
.tbl .note{font-size:12px;color:var(--ink2);padding:6px 10px 2px}
figure.fig{margin:22px 0;background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:16px 18px 14px}
figure.fig h3{margin:0 0 4px}
figure.fig .shows{font-size:13.5px;color:var(--ink2);margin:0 0 12px;max-width:80ch}
.plot{overflow-x:auto}
.plot svg{display:block;width:100%;height:auto;min-width:600px}
.proves{margin:12px 0 4px;padding:9px 12px;border-left:3px solid var(--accent);background:var(--soft);border-radius:0 6px 6px 0;font-size:14px}
.proves .k{display:block;font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);margin-bottom:2px;font-weight:600}
details.dt{margin-top:10px}
details.dt summary{cursor:pointer;font-size:12.5px;color:var(--ink2);padding:2px 0}
details.dt .tbl{margin-top:8px}
.callout{border:1px solid var(--line);border-left:3px solid var(--accent);background:var(--surface);border-radius:0 8px 8px 0;padding:10px 14px;margin:14px 0;font-size:14px;max-width:80ch}
.callout.warn{border-left-color:var(--dg-s4);background:var(--warnbg)}
.callout .t{font-weight:650;margin-bottom:2px}
.callout p{margin:0 0 6px}.callout p:last-child{margin:0}
.notrun{margin:16px 0;border:1.5px solid var(--ink2);border-radius:8px;background:var(--surface);overflow:hidden;max-width:80ch}
.notrun .bar{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:7px 12px;border-bottom:1.5px solid var(--ink2);font-weight:620;font-size:13.5px}
.notrun .bar .state{margin:0;border:1px solid var(--ink2);padding:1px 7px;border-radius:99px}
.notrun .body{padding:14px 14px 12px;background:repeating-linear-gradient(135deg,transparent 0 9px,var(--hatch) 9px 10px);font-size:13.5px}
.notrun .body p{margin:0 0 8px;background:var(--surface);display:inline-block;padding:2px 6px;border-radius:4px}
.notrun .body code{display:inline-block;background:var(--surface);border:1px solid var(--line)}
.mock{margin:20px 0;border:2px solid var(--dg-s4);border-radius:10px;overflow:hidden;background:var(--surface)}
.mock .hd{background:repeating-linear-gradient(135deg,var(--warnbg) 0 12px,transparent 12px 24px);border-bottom:2px solid var(--dg-s4);padding:11px 16px;font-weight:700;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px;letter-spacing:.02em}
.mock .bd{padding:10px 16px 6px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,430px),1fr));gap:16px;margin:16px 0}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;overflow:hidden;display:flex;flex-direction:column}
.card img{display:block;width:100%;height:auto;background:var(--soft);border-bottom:1px solid var(--line)}
.card .in{padding:12px 14px 12px;font-size:13.5px}
.card h4{margin:0 0 8px;font-size:14.5px;letter-spacing:-.005em}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 10px}
.chip{font-size:10px;border:1px solid var(--line);border-radius:99px;padding:0 7px;color:var(--ink2);background:var(--soft)}
.card dl{margin:0}.card dt{font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;color:var(--ink2);margin-top:8px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.card dd{margin:1px 0 0}
.card ul.ans{list-style:none;margin:2px 0 0;padding:0}
.card ul.ans li{display:grid;grid-template-columns:auto 1fr;gap:2px 8px;padding:3px 0;border-top:1px solid var(--line);font-size:12.5px}
.card .vd{font-weight:650;font-size:11px;font-family:ui-monospace,monospace;text-transform:uppercase;letter-spacing:.05em}
.card .vd.correct{color:var(--good)}.card .vd.wrong{color:var(--warnc)}
.card details summary{cursor:pointer;color:var(--ink2);font-size:12px;margin-top:8px}
.lanes{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:14px 0 8px}
.lane{border:1px solid var(--line);border-radius:10px;background:var(--surface);padding:12px 14px}
.lane h4{margin:0 0 8px;font-size:13px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;text-transform:uppercase;letter-spacing:.06em;color:var(--ink2)}
.lane ol{margin:0;padding-left:1.2em;font-size:13.5px}.lane li{margin:0 0 5px}
.lane.alt{border-style:dashed}
.joint{grid-column:1/-1;text-align:center;font-size:13.5px;padding:8px;border:1px solid var(--ink);border-radius:8px;background:var(--surface)}
footer{padding:26px 0 0;font-size:12px;color:var(--ink2);border-top:1px solid var(--line)}
@media (max-width:1060px){.layout{grid-template-columns:minmax(0,1fr);padding:0 18px}.rail{display:none}main{padding-top:28px}.lanes{grid-template-columns:1fr}}
@media print{.rail{display:none}.layout{display:block}body{background:#fff}figure.fig,.card,.tile{break-inside:avoid}}
"""


def page_css() -> str:
    return (css_variables()
            + f":root{{{_PAGE_LIGHT}}}\n"
            + f"@media (prefers-color-scheme: dark){{:root:where(:not([data-theme=\"light\"])){{{_PAGE_DARK}}}}}\n"
            + f":root[data-theme=\"dark\"]{{{_PAGE_DARK}}}\n"
            + ":root{color-scheme:light dark}\n:root[data-theme=\"light\"]{color-scheme:light}\n"
            + ":root[data-theme=\"dark\"]{color-scheme:dark}\n"
            + _RULES)


# --------------------------------------------------------------------------- #
# HTML rendering
# --------------------------------------------------------------------------- #
_STATE_WORD = {"ok": "present", "partial": "partial", "missing": "not run yet"}


def _table_html(t: Table) -> str:
    th = "".join(f'<th class="{"n" if i in t.num_cols else ""}">{_esc(h)}</th>' for i, h in enumerate(t.headers))
    body = "".join(
        "<tr>" + "".join(
            f'<td class="{"n" if i in t.num_cols else ""}">{inline_html(str(v))}</td>' for i, v in enumerate(r)
        ) + "</tr>" for r in t.rows)
    cap = f'<div class="cap">{inline_html(t.caption)}</div>' if t.caption else ""
    note = f'<div class="note">{inline_html(t.note)}</div>' if t.note else ""
    return f'<div class="tbl">{cap}<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>{note}</div>'


def _block_html(b) -> str:
    if isinstance(b, Para):
        return f'<p class="{"lede" if b.lede else ""}">{inline_html(b.text)}</p>'
    if isinstance(b, SubHead):
        return f"<h3>{_esc(b.text)}</h3>"
    if isinstance(b, Bullets):
        return '<ul class="b">' + "".join(f"<li>{inline_html(i)}</li>" for i in b.items) + "</ul>"
    if isinstance(b, Tiles):
        return '<div class="tiles">' + "".join(
            f'<div class="tile"><div class="l">{_esc(t.label)}</div><div class="v">{_esc(t.value)}</div>'
            f'<div class="s">{inline_html(t.sub)}</div></div>' for t in b.items) + "</div>"
    if isinstance(b, Checklist):
        return '<div class="check" role="list">' + "".join(
            f'<div class="it" role="listitem"><span class="light {i.state}" aria-hidden="true"></span>'
            f'<div class="nm">{_esc(i.name)}<span class="state {i.state}">{_STATE_WORD[i.state]}</span></div>'
            f'<div class="dt">{inline_html(i.detail)}</div></div>' for i in b.items) + "</div>"
    if isinstance(b, Table):
        return _table_html(b)
    if isinstance(b, Figure):
        tbl = ""
        if b.table:
            tbl = f'<details class="dt"><summary>Data table for this figure</summary>{_table_html(b.table)}</details>'
        return (f'<figure class="fig"><h3>{_esc(b.title)}</h3><p class="shows">{inline_html(b.shows)}</p>'
                f'<div class="plot">{b.chart.svg}</div>'
                f'<div class="proves"><span class="k">What this proves</span>{inline_html(b.proves)}</div>{tbl}</figure>')
    if isinstance(b, Callout):
        t = f'<div class="t">{_esc(b.title)}</div>' if b.title else ""
        return f'<div class="callout {b.kind}">{t}<p>{inline_html(b.text)}</p></div>'
    if isinstance(b, NotRun):
        cmd = f"<p>Run:</p> <code>{_esc(b.command)}</code>" if b.command else ""
        return (f'<div class="notrun" role="note"><div class="bar"><span>{_esc(b.title)}</span>'
                f'<span class="state">Not run yet</span></div>'
                f'<div class="body"><p>{inline_html(b.what)}</p><br>{cmd}</div></div>')
    if isinstance(b, Gallery):
        return '<div class="cards">' + "".join(_card_html(c) for c in b.cards) + "</div>"
    if isinstance(b, Code):
        return f"<pre><code>{_esc(b.text)}</code></pre>"
    if isinstance(b, RawHtml):
        return b.html
    if isinstance(b, MockBox):
        return (f'<div class="mock" role="note"><div class="hd">{_esc(b.title)}</div><div class="bd">'
                + "".join(_block_html(x) for x in b.blocks) + "</div></div>")
    raise TypeError(f"unknown block {type(b)!r}")


def _card_html(c: Card) -> str:
    img = f'<img src="{c.image_uri}" alt="{_esc(c.image_alt)}" loading="lazy">' if c.image_uri else ""
    chips = "".join(f'<span class="chip">{_esc(t)}</span>' for t in c.tags)
    rows = "".join(f"<dt>{_esc(k)}</dt><dd>{inline_html(v)}</dd>" for k, v in c.rows)
    ans = ""
    if c.answers:
        ans = ("<dt>Model answers (real runs)</dt><dd><ul class=\"ans\">" + "".join(
            f'<li><span class="vd {_esc(v)}">{_esc(v)}</span><span><strong>{_esc(m)}</strong>: {inline_html(t)}</span></li>'
            for m, v, t in c.answers) + "</ul></dd>")
    exact = (f"<details><summary>Exact question sent to the model</summary><p>{_esc(c.exact_question)}</p></details>"
             if c.exact_question else "")
    return (f'<article class="card">{img}<div class="in"><h4>{_esc(c.title)}</h4><div class="chips">{chips}</div>'
            f"<dl>{rows}{ans}</dl>{exact}</div></article>")


def render_html(doc: Doc) -> str:
    nav = "".join(f'<li><a href="#{s.id}">{_esc(s.title)}</a></li>' for s in doc.sections)
    secs = "".join(
        f'<section id="{s.id}">' + (f'<p class="eyebrow">{_esc(s.eyebrow)}</p>' if s.eyebrow else "")
        + f"<h2>{_esc(s.title)}</h2>" + "".join(_block_html(b) for b in s.blocks) + "</section>"
        for s in doc.sections)
    meta = "".join(f"<span>{_esc(m)}</span>" for m in doc.meta)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_esc(doc.title)}</title><style>{page_css()}</style></head><body>"
        '<a class="skip" href="#main">Skip to content</a><div class="layout">'
        f'<nav class="rail" aria-label="Sections"><div class="brand"><span class="mark"></span>DashGuard Bench</div>'
        f"<ol>{nav}</ol></nav><main id=\"main\"><header class=\"masthead\"><p class=\"eyebrow\">Evaluation report</p>"
        f"<h1>{_esc(doc.title)}</h1><p class=\"lede\">{inline_html(doc.subtitle)}</p><div class=\"meta\">{meta}</div></header>"
        f"{secs}<footer>{inline_html(doc.footer)}</footer></main></div></body></html>"
    )


# --------------------------------------------------------------------------- #
# Markdown rendering
# --------------------------------------------------------------------------- #
def _md_cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _table_md(t: Table) -> str:
    out = []
    if t.caption:
        out.append(f"*{t.caption}*\n")
    out.append("| " + " | ".join(_md_cell(h) for h in t.headers) + " |")
    out.append("|" + "|".join("---:" if i in t.num_cols else "---" for i in range(len(t.headers))) + "|")
    out += ["| " + " | ".join(_md_cell(v) for v in r) + " |" for r in t.rows]
    if t.note:
        out.append(f"\n*{t.note}*")
    return "\n".join(out) + "\n"


def _block_md(b) -> str:
    if isinstance(b, Para):
        return b.text + "\n"
    if isinstance(b, SubHead):
        return f"### {b.text}\n"
    if isinstance(b, Bullets):
        return "\n".join(f"- {i}" for i in b.items) + "\n"
    if isinstance(b, Tiles):
        return "\n".join(f"- **{t.label}**: {t.value}" + (f" ({t.sub})" if t.sub else "") for t in b.items) + "\n"
    if isinstance(b, Checklist):
        mark = {"ok": "present", "partial": "partial", "missing": "NOT RUN YET"}
        return "\n".join(f"- **{i.name}** [{mark[i.state]}]: {i.detail}" for i in b.items) + "\n"
    if isinstance(b, Table):
        return _table_md(b)
    if isinstance(b, Figure):
        s = f"#### {b.title}\n\n![{b.chart.alt[:200]}](figures/{b.filename or b.chart.name + '.svg'})\n\n"
        s += f"{b.shows}\n\n**What this proves:** {b.proves}\n"
        if b.table:
            s += "\n" + _table_md(b.table)
        return s
    if isinstance(b, Callout):
        return f"> **{b.title}** {b.text}\n" if b.title else f"> {b.text}\n"
    if isinstance(b, NotRun):
        return f"> **NOT RUN YET: {b.title}.** {b.what}" + (f" Run: `{b.command}`" if b.command else "") + "\n"
    if isinstance(b, Gallery):
        return "\n".join(_card_md(c) for c in b.cards)
    if isinstance(b, Code):
        return "```\n" + b.text + "\n```\n"
    if isinstance(b, RawHtml):
        return (b.md + "\n") if b.md else ""
    if isinstance(b, MockBox):
        inner = "\n".join(_block_md(x) for x in b.blocks)
        return f"> **{b.title}**\n\n{inner}"
    raise TypeError(f"unknown block {type(b)!r}")


def _card_md(c: Card) -> str:
    s = f"#### {c.title}\n\n" + (f"Tags: {', '.join(c.tags)}\n\n" if c.tags else "")
    if c.image_rel:
        s += f"Image: `{c.image_rel}`\n\n"
    s += "\n".join(f"- **{k}:** {v}" for k, v in c.rows) + "\n"
    if c.answers:
        s += "- **Model answers (real runs):** " + "; ".join(f"{m} [{v}] {t}" for m, v, t in c.answers) + "\n"
    return s


def render_md(doc: Doc) -> str:
    out = [f"# {doc.title}\n", doc.subtitle + "\n", " | ".join(doc.meta) + "\n"]
    for s in doc.sections:
        out.append(f"## {s.title}\n")
        out += [_block_md(b) for b in s.blocks]
    if doc.footer:
        out.append("---\n" + doc.footer + "\n")
    return "\n".join(out)
