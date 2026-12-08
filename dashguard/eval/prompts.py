"""Prompt construction for evaluated models.

A prompt is built ONLY from a ``BlindItem`` (never from a ``Task``): the task
question, an optional condition preamble and a fixed JSON response-format block.
The image itself is attached by the provider, not embedded in the text.

Conditions
----------
* ``image``          the model gets the dashboard image plus the prompt text.
* ``question_only``  no image, no text layer (blindness baseline).
* ``text_layer``     no image; the printed-text dump of the dashboard is in the prompt.
"""
from __future__ import annotations

import hashlib
import json

from dashguard.models import AnswerKind, BlindItem, FaultType

PROMPT_VERSION = "v1"
CONDITIONS: tuple[str, ...] = ("image", "question_only", "text_layer")

FAULT_TYPE_VALUES: tuple[str, ...] = tuple(f.value for f in FaultType)  # incl. "none"

_PREAMBLE = {
    "image": "",
    "question_only": (
        "No image is attached to this message, so you cannot see the dashboard. Answer the "
        "question below as well as you can without it. If the answer cannot be determined, "
        "give your best guess in the required format."
    ),
    "text_layer": (
        "No image is attached. Instead you are given the TEXT LAYER of the dashboard: every "
        "string printed on it, grouped by panel in reading order. The text layer contains no "
        "shapes, bar heights, line positions or colours. Wherever the question refers to the "
        "image or the dashboard, use this text layer. If something cannot be determined from "
        "text alone, give your best guess in the required format."
    ),
}

_TEXT_LAYER_BEGIN = "=== DASHBOARD TEXT LAYER (begin) ==="
_TEXT_LAYER_END = "=== DASHBOARD TEXT LAYER (end) ==="

_JSON_ONLY = (
    "Reply with exactly one JSON object and nothing else: no markdown fences, no text before "
    "or after it."
)

_AUDIT_FORMAT = (
    "RESPONSE FORMAT\n"
    + _JSON_ONLY
    + "\n"
    '{"consistent": <true|false>, "fault_type": "<' + "|".join(FAULT_TYPE_VALUES) + '>", '
    '"faulty_widget": "<exact printed panel title, or null>", '
    '"faulty_element": "<bar category, series, table row or status item name, or null>", '
    '"explanation": "<one or two sentences>"}\n'
    "Rules:\n"
    '- "consistent" is true only if you found no defect. Then "fault_type" must be "none" and '
    '"faulty_widget" and "faulty_element" must be null.\n'
    '- If "consistent" is false, "fault_type" must be exactly one of: '
    + ", ".join(v for v in FAULT_TYPE_VALUES if v != "none")
    + ".\n"
    '- "faulty_widget" must be the panel title exactly as printed on the dashboard.\n'
    '- "faulty_element" is null when the defect is not tied to one named element.'
)

_PROBE_FORMATS: dict[AnswerKind, str] = {
    AnswerKind.NUMBER: (
        'RESPONSE FORMAT\n' + _JSON_ONLY + '\n{"answer": <number>}\n'
        "The answer must be a plain number: digits with an optional decimal point, no units, "
        "thousands separators or percent sign."
    ),
    AnswerKind.COUNT: (
        'RESPONSE FORMAT\n' + _JSON_ONLY + '\n{"answer": <integer>}\n'
        "The answer must be a whole number written with digits."
    ),
    AnswerKind.BOOL: (
        'RESPONSE FORMAT\n' + _JSON_ONLY + '\n{"answer": <true|false>}\n'
        "The answer must be the JSON literal true or false."
    ),
    AnswerKind.TEXT: (
        'RESPONSE FORMAT\n' + _JSON_ONLY + '\n{"answer": "<short answer text>"}\n'
        "Keep the answer short and exactly as printed on the dashboard where applicable."
    ),
}


def _choice_format(options: list[str]) -> str:
    listed = "\n".join(f"- {o}" for o in options)
    return (
        "RESPONSE FORMAT\n" + _JSON_ONLY + '\n{"answer": "<one of the options>"}\n'
        "The answer must be exactly one of these options, spelled exactly as listed:\n" + listed
    )


def response_format_block(item: BlindItem) -> str:
    """The fixed, answer-kind specific response instructions (no task-specific truth)."""
    if item.answer_kind == AnswerKind.AUDIT:
        return _AUDIT_FORMAT
    if item.answer_kind == AnswerKind.CHOICE:
        if not item.options:
            raise ValueError(f"CHOICE item {item.task_id!r} has no options")
        return _choice_format(list(item.options))
    return _PROBE_FORMATS[item.answer_kind]


def build_prompt(item: BlindItem, condition: str = "image") -> str:
    """Return the exact text sent to the model for ``item`` under ``condition``."""
    if not isinstance(item, BlindItem):
        raise TypeError(
            f"build_prompt needs a BlindItem, got {type(item).__name__}: evaluated models must "
            "never be built from a Task."
        )
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition {condition!r}; expected one of {CONDITIONS}")
    parts: list[str] = []
    if _PREAMBLE[condition]:
        parts.append(_PREAMBLE[condition])
    if condition == "text_layer":
        text_layer = getattr(item, "text_layer", None)
        if not text_layer or not str(text_layer).strip():
            raise ValueError(
                f"item {item.task_id!r} has no text_layer; use a pack from export_text_layer_pack"
            )
        parts.append(f"{_TEXT_LAYER_BEGIN}\n{str(text_layer).strip()}\n{_TEXT_LAYER_END}")
    parts.append("QUESTION\n" + item.question.strip())
    parts.append(response_format_block(item))
    return "\n\n".join(parts)


def prompt_sha256(prompt: str) -> str:
    """SHA-256 of the exact prompt text (hex)."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def template_fingerprint() -> str:
    """SHA-256 over every fixed piece of the prompt template (version pinning for run metadata)."""
    pieces = {
        "version": PROMPT_VERSION,
        "preamble": _PREAMBLE,
        "text_layer_markers": [_TEXT_LAYER_BEGIN, _TEXT_LAYER_END],
        "audit": _AUDIT_FORMAT,
        "probes": {k.value: v for k, v in _PROBE_FORMATS.items()},
        "choice": _choice_format(["<option>"]),
    }
    return hashlib.sha256(json.dumps(pieces, sort_keys=True).encode("utf-8")).hexdigest()
