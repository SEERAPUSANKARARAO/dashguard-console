"""Tolerant extraction and normalisation of model answers.

``parse_answer(raw, item)`` returns a normalised dict or ``None`` (parse failure).

Normalised shapes
-----------------
AUDIT   ``{"consistent": bool, "fault_type": str | None, "faulty_widget": str | None,
          "faulty_element": str | None, "explanation": str}``
NUMBER  ``{"answer": float}``       COUNT  ``{"answer": int}``
BOOL    ``{"answer": bool}``        TEXT   ``{"answer": str}``
CHOICE  ``{"answer": <one of item.options, canonical spelling>}``

Tolerated noise: markdown code fences, prose before/after the JSON, several JSON objects
(the last one that carries the expected keys wins), trailing commas, single quotes,
Python literals (True/False/None), unquoted keys, smart quotes, numbers written with
thousands separators / units / percent signs / number words, yes/no for booleans,
case/punctuation-insensitive matching of choices to the listed options.
"""
from __future__ import annotations

import ast
import json
import math
import re
import unicodedata
from typing import Any, Optional

from dashguard.models import AnswerKind, BlindItem, FaultType

_FAULT_VALUES = tuple(f.value for f in FaultType)

# --------------------------------------------------------------------------- #
# Text normalisation shared with scoring
# --------------------------------------------------------------------------- #
_NON_ALNUM = re.compile(r"[\W_]+", re.UNICODE)


def norm_text(s: Any) -> str:
    """Casefolded, punctuation/quote/whitespace-insensitive form used for all string matching."""
    if s is None:
        return ""
    t = unicodedata.normalize("NFKC", str(s)).casefold()
    return _NON_ALNUM.sub(" ", t).strip()


# --------------------------------------------------------------------------- #
# JSON extraction
# --------------------------------------------------------------------------- #
_SMART = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"})
_FENCE = re.compile(r"```[ \t]*[A-Za-z0-9_+-]*[ \t]*\n?(.*?)```", re.DOTALL)


def _strip_fences(text: str) -> str:
    m = list(_FENCE.finditer(text))
    return m[-1].group(1).strip() if m else text.strip()


def _balanced_objects(text: str) -> list[tuple[int, str]]:
    """Top-level ``{...}`` spans (string-aware) as (start_pos, substring)."""
    out: list[tuple[int, str]] = []
    depth = 0
    start = -1
    in_str: Optional[str] = None
    esc = False
    prev = ""  # previous non-space char outside strings
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == in_str:
                in_str = None
                prev = ch
            continue
        if ch == '"' or (ch == "'" and prev in ("{", "[", ",", ":")):
            if depth > 0:
                in_str = ch
            continue
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                out.append((start, text[start : i + 1]))
                start = -1
        if not ch.isspace():
            prev = ch
    return out


def _split_strings(s: str) -> list[tuple[bool, str]]:
    """Split into (is_double_quoted_string, chunk) pieces."""
    parts: list[tuple[bool, str]] = []
    buf: list[str] = []
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            if buf:
                parts.append((False, "".join(buf)))
                buf = []
            j = i + 1
            while j < n:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == '"':
                    break
                j += 1
            parts.append((True, s[i : j + 1]))
            i = j + 1
        else:
            buf.append(ch)
            i += 1
    if buf:
        parts.append((False, "".join(buf)))
    return parts


_THOUSANDS = re.compile(r"(:\s*)(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?=\s*[,}\]])")
_UNQUOTED_VALUE = re.compile(r"(:\s*)([^\s\"{\[,}\]][^,}\]]*?)(\s*)(?=[,}\]]|$)")
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")
_BARE_KEY = re.compile(r"([{,]\s*)([A-Za-z_][\w\- ]*?)(\s*:)")
_JSON_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?$")
_PY_LITERALS = {"True": "true", "False": "false", "None": "null"}


def _repair_segment(seg: str) -> str:
    seg = _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(",", ""), seg)

    def quote_value(m: re.Match) -> str:
        val = m.group(2).strip()
        if val in ("true", "false", "null") or _JSON_NUMBER.match(val):
            return m.group(0)
        if val in _PY_LITERALS:
            return m.group(1) + _PY_LITERALS[val] + m.group(3)
        return m.group(1) + json.dumps(val) + m.group(3)

    seg = _UNQUOTED_VALUE.sub(quote_value, seg)
    seg = _TRAILING_COMMA.sub(r"\1", seg)
    seg = _BARE_KEY.sub(lambda m: m.group(1) + json.dumps(m.group(2).strip()) + m.group(3), seg)
    return seg


def _repair_json(s: str) -> str:
    s = s.translate(_SMART)
    pieces = _split_strings(s)
    # Repair each non-string segment while keeping string chunks intact. Segments are
    # joined with placeholders first so patterns that straddle a string (":" + value) work.
    placeholders: list[str] = []
    joined: list[str] = []
    for is_str, chunk in pieces:
        if is_str:
            joined.append(f'"\u0000{len(placeholders)}\u0000"')  # still looks like a JSON string
            placeholders.append(chunk)
        else:
            joined.append(chunk)
    text = _repair_segment("".join(joined))
    return re.sub('"\u0000(\\d+)\u0000"', lambda m: placeholders[int(m.group(1))], text)


def _loads_lenient(s: str) -> Any:
    s = s.strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except ValueError:
        pass
    try:
        return json.loads(_repair_json(s))
    except ValueError:
        pass
    py = re.sub(r"\btrue\b", "True", s.translate(_SMART))
    py = re.sub(r"\bfalse\b", "False", py)
    py = re.sub(r"\bnull\b", "None", py)
    try:
        return ast.literal_eval(py)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None


def extract_json_object(raw: str, expected_keys: tuple[str, ...] = ()) -> Optional[dict]:
    """Find the JSON object in ``raw``. Prefers the last object carrying one of ``expected_keys``."""
    if not raw or not str(raw).strip():
        return None
    text = str(raw)
    whole = _loads_lenient(_strip_fences(text))
    if isinstance(whole, list) and len(whole) == 1 and isinstance(whole[0], dict):
        whole = whole[0]
    if isinstance(whole, dict) and (not expected_keys or _has_any(whole, expected_keys)):
        return whole
    found: list[tuple[int, dict]] = []
    for pos, chunk in _balanced_objects(text):
        obj = _loads_lenient(chunk)
        if isinstance(obj, dict):
            found.append((pos, obj))
    keyed = [o for _, o in found if not expected_keys or _has_any(o, expected_keys)]
    if keyed:
        return keyed[-1]
    if isinstance(whole, dict):
        return whole
    return found[-1][1] if found else None


def _lower_keys(obj: dict) -> dict:
    return {str(k).strip().lower().replace(" ", "_").replace("-", "_"): v for k, v in obj.items()}


def _has_any(obj: dict, keys: tuple[str, ...]) -> bool:
    lk = _lower_keys(obj)
    if any(k in lk for k in keys):
        return True
    # unwrap {"result": {...}} style wrappers
    return any(isinstance(v, dict) and _has_any(v, keys) for v in lk.values())


def _unwrap(obj: dict, keys: tuple[str, ...]) -> dict:
    lk = _lower_keys(obj)
    if any(k in lk for k in keys):
        return lk
    for v in lk.values():
        if isinstance(v, dict) and _has_any(v, keys):
            return _unwrap(v, keys)
    return lk


# --------------------------------------------------------------------------- #
# Scalar normalisers
# --------------------------------------------------------------------------- #
_TRUE_WORDS = {"yes", "true", "y", "t", "1", "correct", "yep", "yeah", "consistent", "ok", "affirmative"}
_FALSE_WORDS = {
    "no", "false", "n", "f", "0", "incorrect", "nope", "inconsistent", "faulty", "not",
    "negative", "wrong",
}


def to_bool(v: Any) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        toks = re.findall(r"[a-z]+|\d+", unicodedata.normalize("NFKC", v).lower())
        if toks:
            if toks[0] in _TRUE_WORDS:
                return True
            if toks[0] in _FALSE_WORDS:
                return False
    return None


_NUM_WORDS = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen twenty".split()
    )
}
_NUM_WORDS.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
                   "eighty": 80, "ninety": 90, "hundred": 100, "none": 0, "no": 0})
_NUM_THOUSANDS = re.compile(r"[-+]?\d{1,3}(?:[,   ]\d{3})+(?:\.\d+)?")
_NUM_DECIMAL_COMMA = re.compile(r"[-+]?\d+,\d{1,2}(?![\d,])")
_NUM_PLAIN = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def to_number(v: Any) -> Optional[float]:
    """Parse a number from int/float or messy text ("1,250 units", "12.5%", "$3.2", "twelve")."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else None
    if not isinstance(v, str):
        return None
    s = unicodedata.normalize("NFKC", v).strip()
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    if not s:
        return None
    word = s.lower().strip(" .!\"'")
    if word in _NUM_WORDS:
        return float(_NUM_WORDS[word])
    for pat, fix in (
        (_NUM_THOUSANDS, lambda t: re.sub(r"[,   ]", "", t)),
        (_NUM_DECIMAL_COMMA, lambda t: t.replace(",", ".")),
        (_NUM_PLAIN, lambda t: t),
    ):
        m = pat.search(s)
        if m:
            try:
                x = float(fix(m.group(0)))
            except ValueError:
                continue
            return x if math.isfinite(x) else None
    return None


def to_count(v: Any) -> Optional[int]:
    x = to_number(v)
    if x is None or abs(x - round(x)) > 1e-9:
        return None
    return int(round(x))


def match_choice(v: Any, options: list[str]) -> Optional[str]:
    """Map ``v`` to one of ``options`` (case/punctuation-insensitive, unique containment)."""
    if v is None or isinstance(v, (dict, list)):
        return None
    key = norm_text(v)
    if not key:
        return None
    by_key = {norm_text(o): o for o in options}
    if key in by_key:
        return by_key[key]

    def word_in(needle: str, hay: str) -> bool:
        return bool(needle) and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay) is not None

    hits = [o for o in options if word_in(norm_text(o), key)]
    if len(hits) > 1:  # prefer the longest if the others are fragments of it
        longest = max(hits, key=lambda o: len(norm_text(o)))
        if all(norm_text(o) in norm_text(longest) for o in hits):
            hits = [longest]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        rev = [o for o in options if word_in(key, norm_text(o))]
        if len(rev) == 1:
            return rev[0]
    return None


_NULLISH = {"", "null", "none", "n/a", "na", "nil", "-", "--", "unknown", "not applicable"}


def _opt_str(v: Any) -> Optional[str]:
    if isinstance(v, list):
        v = v[0] if v else None
    if v is None or isinstance(v, (dict, bool)):
        return None
    s = str(v).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'`":  # a value wrapped in one pair of quotes
        s = s[1:-1].strip()
    return None if s.lower() in _NULLISH else s


def norm_fault_type(v: Any) -> Optional[str]:
    """Normalise a fault-type label to a FaultType value; unknown labels are kept (cleaned)."""
    if isinstance(v, list):
        v = v[0] if v else None
    if v is None or isinstance(v, (dict, bool)):
        return None
    s = re.sub(r"[\s\-]+", "_", str(v).strip().strip("\"'`").strip().lower())
    if s in _FAULT_VALUES:
        return s
    if s in {"", "null", "no_fault", "no_defect", "no_defects", "clean", "consistent", "n/a", "na", "nil"}:
        return "none" if s else None
    hits = [f for f in _FAULT_VALUES if f != "none" and f in s]
    if len(hits) == 1:
        return hits[0]
    return s


# --------------------------------------------------------------------------- #
# Kind-specific normalisation
# --------------------------------------------------------------------------- #
_AUDIT_KEYS = ("consistent", "is_consistent", "fault_type", "faulty_widget", "faulty_element")
_CONSISTENT_ALIASES = ("consistent", "is_consistent", "isconsistent", "dashboard_consistent")
_FAULT_ALIASES = ("fault_type", "faulttype", "fault", "defect_type", "defect", "fault_class")
_WIDGET_ALIASES = ("faulty_widget", "widget", "faulty_panel", "panel", "widget_title", "faulty_panel_title")
_ELEMENT_ALIASES = ("faulty_element", "element", "faulty_item", "item")
_ANSWER_ALIASES = ("answer", "final_answer", "value", "result", "ans", "number", "count", "choice")


def _first(d: dict, names: tuple[str, ...]) -> Any:
    for n in names:
        if n in d:
            return d[n]
    return None


def _norm_audit(obj: dict) -> Optional[dict]:
    d = _unwrap(obj, _AUDIT_KEYS)
    consistent = to_bool(_first(d, _CONSISTENT_ALIASES))
    ft = norm_fault_type(_first(d, _FAULT_ALIASES))
    if consistent is None:
        if ft is None:
            return None
        consistent = ft == "none"
    if consistent and ft is None:
        ft = "none"
    expl = _first(d, ("explanation", "reason", "rationale", "reasoning"))
    return {
        "consistent": consistent,
        "fault_type": ft,
        "faulty_widget": _opt_str(_first(d, _WIDGET_ALIASES)),
        "faulty_element": _opt_str(_first(d, _ELEMENT_ALIASES)),
        "explanation": "" if expl is None else str(expl).strip(),
    }


def _normalise_value(value: Any, item: BlindItem) -> Optional[dict]:
    kind = item.answer_kind
    if kind == AnswerKind.NUMBER:
        x = to_number(value)
        return None if x is None else {"answer": x}
    if kind == AnswerKind.COUNT:
        c = to_count(value)
        return None if c is None else {"answer": c}
    if kind == AnswerKind.BOOL:
        b = to_bool(value)
        return None if b is None else {"answer": b}
    if kind == AnswerKind.CHOICE:
        m = match_choice(value, list(item.options or []))
        return None if m is None else {"answer": m}
    if kind == AnswerKind.TEXT:
        if value is None or isinstance(value, (dict, list)):
            return None
        return {"answer": str(value).strip()}
    return None


def normalise_payload(obj: Any, item: BlindItem) -> Optional[dict]:
    """Normalise an already-decoded dict for ``item`` (used for ``ModelResponse.parsed``)."""
    if not isinstance(obj, dict):
        return None
    if item.answer_kind == AnswerKind.AUDIT:
        return _norm_audit(obj)
    d = _unwrap(obj, _ANSWER_ALIASES)
    value = _first(d, _ANSWER_ALIASES)
    if value is None and len(d) == 1:
        value = next(iter(d.values()))
    return _normalise_value(value, item)


_ANSWER_LINE = re.compile(r"(?is)\banswer\b\W{0,3}\s*(?:is|=|:)\s*(.+)")


def _fallback_value(raw: str) -> Optional[str]:
    """Non-JSON replies: 'Answer: 42' or a short bare value. Never used for AUDIT."""
    text = _strip_fences(raw)
    m = _ANSWER_LINE.search(text)
    if m:
        line = m.group(1).strip().splitlines()[0].strip()
        return line.strip("*_`\"' ").rstrip(".") or None
    one = text.strip().strip("*_`\"' ").rstrip(".")
    if one and "\n" not in one and len(one) <= 80:
        return one
    return None


def parse_answer(raw: str, item: BlindItem) -> Optional[dict]:
    """Parse a raw model reply for ``item``; ``None`` means the reply is unusable."""
    if raw is None or not str(raw).strip():
        return None
    kind = item.answer_kind
    expected = _AUDIT_KEYS if kind == AnswerKind.AUDIT else _ANSWER_ALIASES
    obj = extract_json_object(str(raw), expected)
    if obj is not None:
        parsed = normalise_payload(obj, item)
        if parsed is not None:
            return parsed
        if _has_any(obj, expected):
            return None  # an answer key was present but its value is unusable: do not guess
    if kind == AnswerKind.AUDIT:
        return None
    value = _fallback_value(str(raw))
    return None if value is None else _normalise_value(value, item)
