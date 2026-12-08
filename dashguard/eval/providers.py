"""Model providers.

A provider turns a ``ProviderRequest`` (built only from a ``BlindItem``, the prompt text and
optional image bytes) into raw reply text. Real providers (anthropic, openai, gemini) import their
SDK lazily, read keys from env vars, retry transient failures with tenacity and apply a per-call
timeout. ``file`` replays answers collected out of band. ``mock`` is a synthetic responder for
tests and demos: it is the ONLY component that may read hidden ground truth (it must, to simulate
an accuracy profile) and it always sets ``is_mock=True``.

``get_provider(name, **kw)`` is the factory; baselines are named ``baseline:<name>``
(see ``dashguard.eval.baselines``).
"""
from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Union

import numpy as np

from dashguard.io import read_jsonl
from dashguard.models import AnswerKind, AuditTruth, BlindItem, FaultType, Task

DEFAULT_MAX_TOKENS = 8192  # generous: reasoning models spend output budget on thinking
DEFAULT_TIMEOUT_S = 180.0
UNSET_TEMPERATURE = -1.0  # recorded when the model/API refuses a temperature parameter


class ProviderError(RuntimeError):
    """A call failed (recorded as ``ModelResponse.error``; never aborts a run)."""


class ProviderConfigError(ProviderError):
    """Missing SDK, key or file: a configuration problem that aborts the run up front."""


@dataclass(frozen=True)
class ProviderRequest:
    """Everything a provider may see. Built from a BlindItem only (never a Task)."""

    item: BlindItem
    prompt: str
    condition: str = "image"
    image: Optional[bytes] = None
    media_type: str = "image/png"


@dataclass
class ProviderResult:
    text: str
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    temperature: Optional[float] = None  # value actually sent; None -> provider.temperature
    meta: dict[str, Any] = field(default_factory=dict)


class Provider(ABC):
    name: str = "provider"
    is_mock: bool = False
    temperature: float = 0.0
    max_tokens: int = DEFAULT_MAX_TOKENS

    def prepare(self) -> None:
        """Validate configuration (SDK, key, files). Raise ProviderConfigError if unusable."""

    @abstractmethod
    def complete(self, request: ProviderRequest, model: str) -> ProviderResult: ...

    def describe(self) -> dict[str, Any]:
        """Non-secret settings recorded in run_meta.json."""
        return {"name": self.name, "temperature": self.temperature, "max_tokens": self.max_tokens}


# --------------------------------------------------------------------------- #
# Retry helpers (tenacity)
# --------------------------------------------------------------------------- #
_TRANSIENT_NAME_HINTS = (
    "timeout", "connection", "ratelimit", "overloaded", "unavailable", "internalserver",
    "toomanyrequests", "serviceunavailable",
)


_HINT_RES = (
    re.compile(r"retry-after['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)", re.I),
    re.compile(r"(?:retry|try again) (?:in|after)\s*(\d+(?:\.\d+)?)\s*(ms|s)?", re.I),
)
MAX_HINT_WAIT_S = 130.0


def retry_after_hint(exc: BaseException) -> Optional[float]:
    """Seconds the server asked us to wait ("Retry-After" header or "retry in 47.7s" text), if any."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        value = headers.get("retry-after") if headers is not None else None
        if value is not None:
            return min(float(value), MAX_HINT_WAIT_S)
    except (TypeError, ValueError, AttributeError):
        pass
    text = str(exc)
    for rx in _HINT_RES:
        m = rx.search(text)
        if m:
            secs = float(m.group(1))
            if len(m.groups()) > 1 and (m.group(2) or "").lower() == "ms":
                secs /= 1000.0
            return min(secs, MAX_HINT_WAIT_S)
    return None


def is_transient_error(exc: BaseException) -> bool:
    """True for failures worth retrying: timeouts, connection errors, 408/409/425/429/5xx.

    A 402 is retried only when it is OpenRouter's transient "in-flight budget" refusal; a real
    out-of-credits 402 fails fast.
    """
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    if code is None:
        code = getattr(exc, "code", None)
    if isinstance(code, int):
        if code == 402:
            return "in_flight" in str(exc).lower().replace("-", "_")
        return code in (408, 409, 425, 429) or code >= 500
    name = type(exc).__name__.lower()
    return any(h in name for h in _TRANSIENT_NAME_HINTS)


def call_with_retries(
    fn: Callable[[], Any],
    *,
    max_attempts: int = 5,
    min_wait: float = 2.0,
    max_wait: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
    is_retryable: Callable[[BaseException], bool] = is_transient_error,
) -> Any:
    """Run ``fn`` with exponential backoff + jitter on transient errors (tenacity).

    When the server states how long to wait (rate limits on free tiers), wait at least that long.
    """
    from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_random_exponential

    backoff = wait_random_exponential(multiplier=min_wait, max=max_wait)

    def _wait(state) -> float:
        base = backoff(state)
        exc = state.outcome.exception() if state.outcome is not None else None
        hint = retry_after_hint(exc) if exc is not None else None
        return max(base, hint + 1.0) if hint is not None else base

    retrying = Retrying(
        stop=stop_after_attempt(max(1, max_attempts)),
        wait=_wait,
        retry=retry_if_exception(is_retryable),
        sleep=sleep,
        reraise=True,
    )
    return retrying(fn)


def _rejects_temperature(exc: BaseException) -> bool:
    msg = str(exc).lower()
    if "temperature" not in msg and "sampling" not in msg:
        return False
    code = getattr(exc, "status_code", None)
    name = type(exc).__name__.lower()
    return isinstance(exc, TypeError) or code in (400, 422) or "badrequest" in name or "invalid" in name


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode("ascii")


# --------------------------------------------------------------------------- #
# Real providers
# --------------------------------------------------------------------------- #
class _SDKProvider(Provider):
    """Shared plumbing: lazy client, retries, timeout, temperature fallback."""

    env_var = ""
    sdk_module = ""
    pip_name = ""

    def __init__(
        self,
        *,
        client: Any = None,
        api_key: Optional[str] = None,
        temperature: Optional[float] = 0.0,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        timeout: float = DEFAULT_TIMEOUT_S,
        max_attempts: int = 5,
        min_wait: float = 2.0,
        max_wait: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        lazy: bool = False,
        **client_kwargs: Any,
    ):
        self._client = client
        self._api_key = api_key
        self._client_kwargs = client_kwargs
        self._send_temperature = temperature is not None
        self.temperature = 0.0 if temperature is None else float(temperature)
        self.max_tokens = int(max_tokens)
        self.timeout = float(timeout)
        self.max_attempts = int(max_attempts)
        self.min_wait = float(min_wait)
        self.max_wait = float(max_wait)
        self._sleep = sleep
        self._lock = threading.Lock()
        if not lazy:
            self.prepare()

    # -- configuration ------------------------------------------------------ #
    def _resolve_key(self) -> Optional[str]:
        return self._api_key or os.environ.get(self.env_var) or None

    def _make_client(self, api_key: str) -> Any:  # pragma: no cover - needs the real SDK
        raise NotImplementedError

    def prepare(self) -> None:
        self._get_client()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is not None:
                return self._client
            key = self._resolve_key()
            if not key and not self._keyless_ok():
                raise ProviderConfigError(
                    f"{self.name}: no API key. Set the {self.env_var} environment variable "
                    f"(or pass api_key=...)."
                )
            try:
                importlib.import_module(self.sdk_module)
            except ImportError as e:
                raise ProviderConfigError(
                    f"{self.name}: the '{self.pip_name}' package is not installed "
                    f"(pip install {self.pip_name}). Original error: {e}"
                ) from e
            self._client = self._make_client(key or "")
            return self._client

    def _keyless_ok(self) -> bool:
        return False

    # -- calling ------------------------------------------------------------ #
    @abstractmethod
    def _call(self, client: Any, request: ProviderRequest, model: str) -> ProviderResult: ...

    def complete(self, request: ProviderRequest, model: str) -> ProviderResult:
        client = self._get_client()
        return call_with_retries(
            lambda: self._call(client, request, model),
            max_attempts=self.max_attempts,
            min_wait=self.min_wait,
            max_wait=self.max_wait,
            sleep=self._sleep,
        )

    def _create(self, fn: Callable[..., Any], kwargs: dict[str, Any]) -> tuple[Any, float]:
        """Call ``fn(**kwargs)`` with temperature; drop it for models/SDKs that refuse it."""
        if self._send_temperature:
            try:
                return fn(**kwargs, temperature=self.temperature), self.temperature
            except Exception as e:  # noqa: BLE001
                if not _rejects_temperature(e):
                    raise
                self._send_temperature = False
        return fn(**kwargs), UNSET_TEMPERATURE

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d.update(timeout_s=self.timeout, max_attempts=self.max_attempts,
                 temperature_sent=self._send_temperature)
        return d


def _tok(usage: Any, *names: str) -> Optional[int]:
    for n in names:
        v = getattr(usage, n, None)
        if isinstance(v, int):
            return v
    return None


class AnthropicProvider(_SDKProvider):
    """Anthropic Messages API, image as a base64 content block (placed before the text).

    Newer Claude models and SDK versions no longer accept ``temperature``; the first rejection
    switches it off for the rest of the run and responses record ``temperature = -1``.
    Optional ``effort`` ("low".."max") is sent as ``output_config.effort``; ``thinking`` as given.
    """

    name = "anthropic"
    env_var = "ANTHROPIC_API_KEY"
    sdk_module = "anthropic"
    pip_name = "anthropic"

    def __init__(self, *, effort: Optional[str] = None, thinking: Optional[dict] = None, **kw: Any):
        self.effort = effort
        self.thinking = thinking
        super().__init__(**kw)

    def _keyless_ok(self) -> bool:  # SDK also accepts ANTHROPIC_AUTH_TOKEN
        return bool(os.environ.get("ANTHROPIC_AUTH_TOKEN"))

    def _make_client(self, api_key: str) -> Any:  # pragma: no cover - needs the real SDK
        import anthropic

        return anthropic.Anthropic(api_key=api_key or None, max_retries=0, **self._client_kwargs)

    def _call(self, client: Any, request: ProviderRequest, model: str) -> ProviderResult:
        content: list[dict[str, Any]] = []
        if request.image is not None:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": request.media_type, "data": _b64(request.image)}})
        content.append({"type": "text", "text": request.prompt})
        kwargs: dict[str, Any] = dict(
            model=model, max_tokens=self.max_tokens, timeout=self.timeout,
            messages=[{"role": "user", "content": content}],
        )
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        if self.thinking:
            kwargs["thinking"] = self.thinking
        resp, temp = self._create(client.messages.create, kwargs)
        text = "".join(
            getattr(b, "text", "") or "" for b in resp.content if getattr(b, "type", None) == "text"
        )
        if not text.strip():
            raise ProviderError(f"empty response (stop_reason={getattr(resp, 'stop_reason', None)})")
        usage = getattr(resp, "usage", None)
        return ProviderResult(text, _tok(usage, "input_tokens"), _tok(usage, "output_tokens"), temp,
                              {"stop_reason": getattr(resp, "stop_reason", None)})

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "effort": self.effort, "thinking": self.thinking}


class OpenAIProvider(_SDKProvider):
    """OpenAI vision through the official SDK.

    ``api="responses"`` (default) uses the Responses API with an ``input_image`` data URI;
    ``api="chat"`` uses Chat Completions with an ``image_url`` data URI. ``base_url`` (or the SDK's
    OPENAI_BASE_URL) targets OpenAI-compatible servers. The model id is never interpreted.
    """

    name = "openai"
    env_var = "OPENAI_API_KEY"
    sdk_module = "openai"
    pip_name = "openai"
    max_tokens_param = "max_completion_tokens"  # Chat Completions name of the output-token cap

    def __init__(self, *, api: str = "responses", image_detail: Optional[str] = "high",
                 base_url: Optional[str] = None, **kw: Any):
        if api not in ("responses", "chat"):
            raise ValueError("api must be 'responses' or 'chat'")
        self.api = api
        self.image_detail = image_detail
        self.base_url = base_url
        super().__init__(**kw)

    def _keyless_ok(self) -> bool:  # local OpenAI-compatible servers often need no key
        return bool(self.base_url or os.environ.get("OPENAI_BASE_URL"))

    def _make_client(self, api_key: str) -> Any:  # pragma: no cover - needs the real SDK
        import openai

        kw = dict(self._client_kwargs)
        if self.base_url:
            kw["base_url"] = self.base_url
        return openai.OpenAI(api_key=api_key or "EMPTY", max_retries=0, **kw)

    def _call(self, client: Any, request: ProviderRequest, model: str) -> ProviderResult:
        data_uri = (
            f"data:{request.media_type};base64,{_b64(request.image)}" if request.image is not None else None
        )
        if self.api == "responses":
            parts: list[dict[str, Any]] = []
            if data_uri:
                parts.append({"type": "input_image", "image_url": data_uri, "detail": self.image_detail})
            parts.append({"type": "input_text", "text": request.prompt})
            kwargs: dict[str, Any] = dict(
                model=model, input=[{"role": "user", "content": parts}],
                max_output_tokens=self.max_tokens, timeout=self.timeout,
            )
            resp, temp = self._create(client.responses.create, kwargs)
            text = getattr(resp, "output_text", "") or ""
            usage = getattr(resp, "usage", None)
            tokens = (_tok(usage, "input_tokens"), _tok(usage, "output_tokens"))
            status = getattr(resp, "status", None)
        else:
            cparts: list[dict[str, Any]] = []
            if data_uri:
                img: dict[str, Any] = {"url": data_uri}
                if self.image_detail:  # some OpenAI-compatible hosts do not accept the field
                    img["detail"] = self.image_detail
                cparts.append({"type": "image_url", "image_url": img})
            cparts.append({"type": "text", "text": request.prompt})
            kwargs = dict(model=model, messages=[{"role": "user", "content": cparts}], timeout=self.timeout)
            kwargs[self.max_tokens_param] = self.max_tokens
            resp, temp = self._create(client.chat.completions.create, kwargs)
            choice = resp.choices[0]
            text = getattr(choice.message, "content", "") or ""
            usage = getattr(resp, "usage", None)
            tokens = (_tok(usage, "prompt_tokens"), _tok(usage, "completion_tokens"))
            status = getattr(choice, "finish_reason", None)
        if not text.strip():
            raise ProviderError(f"empty response (status={status})")
        return ProviderResult(text, tokens[0], tokens[1], temp, {"status": status})

    def describe(self) -> dict[str, Any]:
        d = {**super().describe(), "api": self.api, "image_detail": self.image_detail}
        if self.base_url:
            d["base_url"] = self.base_url
        return d


class _ChatCompatibleProvider(OpenAIProvider):
    """A hosted service that speaks the OpenAI Chat Completions protocol (Groq, OpenRouter).

    It is reported under its own name (never as ``openai``), always needs its own API key, uses Chat
    Completions and does not send the OpenAI-only ``detail`` image field. The model id is passed through
    untouched, so the caller must choose a vision-capable model offered by the service for image runs.
    """

    default_base_url = ""

    def __init__(self, *, base_url: Optional[str] = None, api: str = "chat", image_detail: Optional[str] = None,
                 **kw: Any):
        super().__init__(api=api, image_detail=image_detail, base_url=base_url or self.default_base_url, **kw)

    def _keyless_ok(self) -> bool:  # a hosted service always needs its own key
        return False


class GroqProvider(_ChatCompatibleProvider):
    """Groq (OpenAI-compatible endpoint). Key: GROQ_API_KEY."""

    name = "groq"
    env_var = "GROQ_API_KEY"
    default_base_url = "https://api.groq.com/openai/v1"


class OpenRouterProvider(_ChatCompatibleProvider):
    """OpenRouter (OpenAI-compatible endpoint, many vendors' models). Key: OPENROUTER_API_KEY."""

    name = "openrouter"
    env_var = "OPENROUTER_API_KEY"
    default_base_url = "https://openrouter.ai/api/v1"
    max_tokens_param = "max_tokens"  # OpenRouter's documented name for the output-token cap


class GeminiProvider(_SDKProvider):
    """Google Gemini through ``google-genai`` (dict-form contents/config, inline image bytes)."""

    name = "gemini"
    env_var = "GEMINI_API_KEY"
    sdk_module = "google.genai"
    pip_name = "google-genai"

    def _resolve_key(self) -> Optional[str]:
        return super()._resolve_key() or os.environ.get("GOOGLE_API_KEY") or None

    def _make_client(self, api_key: str) -> Any:  # pragma: no cover - needs the real SDK
        from google import genai

        return genai.Client(api_key=api_key, **self._client_kwargs)

    def _call(self, client: Any, request: ProviderRequest, model: str) -> ProviderResult:
        parts: list[dict[str, Any]] = []
        if request.image is not None:
            parts.append({"inline_data": {"mime_type": request.media_type, "data": request.image}})
        parts.append({"text": request.prompt})
        config: dict[str, Any] = {
            "max_output_tokens": self.max_tokens,
            "http_options": {"timeout": int(self.timeout * 1000)},
        }

        def generate(**kw: Any):
            cfg = dict(config)
            if "temperature" in kw:
                cfg["temperature"] = kw.pop("temperature")
            return client.models.generate_content(config=cfg, **kw)

        resp, temp = self._create(
            generate, dict(model=model, contents=[{"role": "user", "parts": parts}])
        )
        text = getattr(resp, "text", None) or ""
        if not text.strip():
            cands = getattr(resp, "candidates", None) or []
            reason = getattr(cands[0], "finish_reason", None) if cands else "no candidates"
            raise ProviderError(f"empty response (finish_reason={reason})")
        usage = getattr(resp, "usage_metadata", None)
        out_tokens = (getattr(usage, "candidates_token_count", None) or 0) + (
            getattr(usage, "thoughts_token_count", None) or 0
        )
        in_tokens = getattr(usage, "prompt_token_count", None)
        return ProviderResult(text, in_tokens, out_tokens if usage is not None else None, temp)


# --------------------------------------------------------------------------- #
# file provider (answers collected out of band, e.g. from Claude Code runs)
# --------------------------------------------------------------------------- #
_RAW_KEYS = ("raw_text", "raw", "response", "text", "output", "answer_text")


def load_answers_file(path: Union[str, Path]) -> dict[str, dict[str, Any]]:
    """Read ``{task_id, raw_text}`` JSONL (later lines win). Raises ProviderConfigError if invalid."""
    p = Path(path)
    if not p.exists():
        raise ProviderConfigError(f"answers file not found: {p}")
    out: dict[str, dict[str, Any]] = {}
    for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError as e:
            raise ProviderConfigError(f"{p}:{n}: invalid JSON ({e})") from e
        if not isinstance(rec, dict) or "task_id" not in rec:
            raise ProviderConfigError(f"{p}:{n}: expected an object with 'task_id'")
        raw = next((rec[k] for k in _RAW_KEYS if k in rec), None)
        if raw is None:
            raise ProviderConfigError(f"{p}:{n}: no raw_text field for task {rec['task_id']!r}")
        if not isinstance(raw, str):
            raw = json.dumps(raw)  # allow already-structured answers
        out[str(rec["task_id"])] = {**rec, "raw_text": raw}
    return out


class FileProvider(Provider):
    """Replays answers from a JSONL file; use it to import runs done outside this process."""

    name = "file"

    def __init__(self, path: Union[str, Path], **_: Any):
        self.path = Path(path)
        self.answers = load_answers_file(self.path)

    def complete(self, request: ProviderRequest, model: str) -> ProviderResult:
        rec = self.answers.get(request.item.task_id)
        if rec is None:
            raise ProviderError(f"no imported answer for task {request.item.task_id!r} in {self.path}")
        it, ot = rec.get("input_tokens"), rec.get("output_tokens")
        return ProviderResult(
            rec["raw_text"], it if isinstance(it, int) else None, ot if isinstance(ot, int) else None,
            None, {"source": str(self.path)},
        )

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "path": str(self.path), "n_answers": len(self.answers)}


# --------------------------------------------------------------------------- #
# mock provider (tests and demos ONLY; always is_mock=True)
# --------------------------------------------------------------------------- #
# Accuracy profiles: keys are probe types, fault types, "clean", visual dependence
# ("text"/"visual"/"mixed"), family ("audit"/"probe") or "default". Looked up in that order.
MOCK_PROFILES: dict[str, dict[str, float]] = {
    # good at reading text, poor at geometry/colour (mimics a typical VLM weakness profile)
    "text_strong": {
        "read_kpi": 0.95, "table_lookup": 0.92, "table_argmax": 0.85, "bar_read_value": 0.30,
        "bar_argmax": 0.55, "bar_compare": 0.60, "line_peak": 0.50, "line_series_colour": 0.45,
        "status_count": 0.55, "status_colour_of": 0.70, "count_panels": 0.80,
        "value_mismatch": 0.85, "blank_panel": 0.70, "label_geometry_mismatch": 0.25,
        "status_threshold_mismatch": 0.30, "legend_swap": 0.20, "clean": 0.85, "default": 0.60,
    },
    "perfect": {"default": 1.0},
    "always_wrong": {"default": 0.0},
    "coin_flip": {"default": 0.5},
}
# Multiplier applied when no image is given (a mock "model" that really is blind).
_BLIND_FACTOR = {
    "question_only": {"text": 0.3, "mixed": 0.2, "visual": 0.1},
    "text_layer": {"text": 1.0, "mixed": 0.7, "visual": 0.15},
}


def _task_rng(seed: int, task_id: str) -> np.random.Generator:
    h = int(hashlib.sha256(f"{seed}|{task_id}".encode()).hexdigest()[:12], 16)
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, h])


def _truth_of(task: Task) -> AuditTruth:
    return AuditTruth.model_validate(task.answer.value)


class MockProvider(Provider):
    """Deterministic synthetic responder. Never use its output as a model result.

    ``truth``: tasks (list[Task] or a tasks.jsonl path) the mock may peek at to be right or wrong
    with the configured probability. Without truth it answers at random in the correct format.
    """

    name = "mock"
    is_mock = True

    def __init__(
        self,
        truth: Union[None, str, Path, Iterable[Task]] = None,
        profile: Union[str, dict[str, float]] = "text_strong",
        seed: int = 0,
        format_error_rate: float = 0.02,
        **_: Any,
    ):
        if isinstance(truth, (str, Path)):
            truth = list(read_jsonl(truth, Task))
        self.tasks: dict[str, Task] = {t.task_id: t for t in (truth or [])}
        if isinstance(profile, str):
            if profile not in MOCK_PROFILES:
                raise ValueError(f"unknown mock profile {profile!r}; have {sorted(MOCK_PROFILES)}")
            self.profile_name = profile
            self.profile = dict(MOCK_PROFILES[profile])
        else:
            self.profile_name = "custom"
            self.profile = {"default": 0.5, **profile}
        self.seed = int(seed)
        self.format_error_rate = float(format_error_rate)

    # -- accuracy ------------------------------------------------------------ #
    def accuracy_for(self, task: Task, condition: str = "image") -> float:
        keys: list[str] = []
        if task.family == "probe" and task.probe_type:
            keys.append(task.probe_type)
        if task.family == "audit":
            ft = _truth_of(task).fault_type
            keys.append("clean" if ft == FaultType.NONE else ft.value)
        keys += [task.visual_dependence, task.family, "default"]
        acc = next((self.profile[k] for k in keys if k in self.profile), 0.5)
        factor = _BLIND_FACTOR.get(condition)
        if factor:
            acc *= factor.get(task.visual_dependence, 0.2)
        return float(min(1.0, max(0.0, acc)))

    # -- answers ------------------------------------------------------------- #
    def complete(self, request: ProviderRequest, model: str) -> ProviderResult:
        item = request.item
        rng = _task_rng(self.seed, item.task_id)
        task = self.tasks.get(item.task_id)
        if rng.random() < self.format_error_rate:
            text = ("I am unable to determine a definite response from this dashboard because the "
                    "relevant details are not legible enough to commit to a single verdict.")
        else:
            payload = self._payload(item, task, rng, request.condition)
            text = self._decorate(json.dumps(payload), rng)
        return ProviderResult(text, max(1, len(request.prompt) // 4), max(1, len(text) // 4), 0.0,
                              {"mock_profile": self.profile_name})

    @staticmethod
    def _decorate(js: str, rng: np.random.Generator) -> str:
        style = int(rng.integers(0, 4))
        if style == 1:
            return f"```json\n{js}\n```"
        if style == 2:
            return f"Looking at the dashboard carefully, here is my answer.\n{js}\nLet me know if you need more."
        return js

    def _payload(self, item: BlindItem, task: Optional[Task], rng: np.random.Generator, condition: str) -> dict:
        if task is None:
            return _random_payload(item, rng)
        correct = bool(rng.random() < self.accuracy_for(task, condition))
        if item.answer_kind == AnswerKind.AUDIT:
            return _audit_payload(_truth_of(task), correct, rng)
        return _probe_payload(task, correct, rng)

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "is_mock": True, "profile": self.profile_name,
                "seed": self.seed, "format_error_rate": self.format_error_rate}


def _audit_json(consistent: bool, ft: str, widget: Optional[str], element: Optional[str]) -> dict:
    return {"consistent": consistent, "fault_type": ft, "faulty_widget": widget,
            "faulty_element": element, "explanation": "Synthetic mock explanation."}


_FAULTS = [f.value for f in FaultType if f is not FaultType.NONE]


def _audit_payload(truth: AuditTruth, correct: bool, rng: np.random.Generator) -> dict:
    if truth.consistent:
        if correct:
            return _audit_json(True, "none", None, None)
        return _audit_json(False, str(rng.choice(_FAULTS)), "Some Panel", None)  # false alarm
    if correct:
        element = truth.faulty_element
        if element and rng.random() < 0.15:
            element = "Other"
        return _audit_json(False, truth.fault_type.value, truth.faulty_widget, element)
    mode = int(rng.integers(0, 3))
    if mode == 0:  # missed fault
        return _audit_json(True, "none", None, None)
    if mode == 1:  # wrong class
        others = [f for f in _FAULTS if f != truth.fault_type.value]
        return _audit_json(False, str(rng.choice(others)), truth.faulty_widget, truth.faulty_element)
    return _audit_json(False, truth.fault_type.value, "Wrong Panel", truth.faulty_element)  # wrong widget


def _probe_payload(task: Task, correct: bool, rng: np.random.Generator) -> dict:
    a = task.answer
    kind, value = a.kind, a.value
    if kind == AnswerKind.NUMBER:
        v = float(value)
        if not correct:
            scale = max(abs(v), 1.0)
            tol = max(a.tolerance_abs or 0.0, (a.tolerance_rel or 0.0) * abs(v))
            v = v + (1 if rng.random() < 0.5 else -1) * (tol + 0.3 * scale)
        elif rng.random() < 0.3:
            return {"answer": f"{v:,.2f}".rstrip("0").rstrip(".")}  # exercise string numbers
        return {"answer": round(v, 4)}
    if kind == AnswerKind.COUNT:
        v = int(value)
        return {"answer": v if correct else v + int(rng.choice([-2, -1, 1, 2]))}
    if kind == AnswerKind.BOOL:
        return {"answer": bool(value) if correct else (not bool(value))}
    if kind == AnswerKind.CHOICE:
        opts = list(a.options or [])
        if correct:
            return {"answer": str(value)}
        others = [o for o in opts if o != str(value) and o not in a.accepted] or ["unknown"]
        return {"answer": str(rng.choice(others))}
    return {"answer": str(value) if correct else "unknown"}


def _random_payload(item: BlindItem, rng: np.random.Generator) -> dict:
    k = item.answer_kind
    if k == AnswerKind.AUDIT:
        if rng.random() < 0.5:
            return _audit_json(True, "none", None, None)
        return _audit_json(False, str(rng.choice(_FAULTS)), None, None)
    if k == AnswerKind.NUMBER:
        return {"answer": round(float(rng.uniform(0, 1000)), 1)}
    if k == AnswerKind.COUNT:
        return {"answer": int(rng.integers(0, 6))}
    if k == AnswerKind.BOOL:
        return {"answer": bool(rng.random() < 0.5)}
    if k == AnswerKind.CHOICE and item.options:
        return {"answer": str(rng.choice(item.options))}
    return {"answer": "unknown"}


# --------------------------------------------------------------------------- #
# factory
# --------------------------------------------------------------------------- #
def get_provider(name: str, **kw: Any) -> Provider:
    """Build a provider by name: anthropic | openai | gemini | groq | openrouter | claude_cli | file | mock | baseline:<name>."""
    key = name.strip().lower()
    if key == "anthropic":
        return AnthropicProvider(**kw)
    if key == "openai":
        return OpenAIProvider(**kw)
    if key in ("gemini", "google"):
        return GeminiProvider(**kw)
    if key == "groq":
        return GroqProvider(**kw)
    if key == "openrouter":
        return OpenRouterProvider(**kw)
    if key in ("claude_cli", "claude-cli"):
        from dashguard.eval.claude_cli import ClaudeCLIProvider

        return ClaudeCLIProvider(**kw)
    if key == "file":
        if "path" not in kw:
            raise ProviderConfigError("the 'file' provider needs path=<answers.jsonl>")
        return FileProvider(**kw)
    if key == "mock":
        return MockProvider(**kw)
    if key.startswith("baseline:") or key in ("always_consistent", "always_faulty_majority_class",
                                               "uniform_random"):
        from dashguard.eval.baselines import get_baseline

        return get_baseline(key.split(":", 1)[-1], **kw)
    raise ValueError(
        f"unknown provider {name!r}; expected anthropic, openai, gemini, claude_cli, file, mock or "
        "baseline:<always_consistent|always_faulty_majority_class|uniform_random>"
    )
