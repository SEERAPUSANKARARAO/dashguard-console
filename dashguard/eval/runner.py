"""Evaluation runner: blind pack -> provider -> ``responses.jsonl`` (resumable, concurrent).

The runner only ever touches ``BlindItem`` data (question, image, options and, for the text-layer
condition, the printed-text dump). Hidden truth never enters this module.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import struct
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

from pydantic import ValidationError

from dashguard.eval.prompts import (
    CONDITIONS,
    PROMPT_VERSION,
    build_prompt,
    prompt_sha256,
    template_fingerprint,
)
from dashguard.eval.parsing import parse_answer
from dashguard.eval.providers import Provider, ProviderRequest, get_provider
from dashguard.eval.textlayer import (  # noqa: F401  (re-exported: part of the runner contract)
    TextLayerItem,
    export_text_layer_pack,
    load_text_layer_pack,
)
from dashguard.io import dump_json
from dashguard.models import BlindItem, ModelResponse

log = logging.getLogger(__name__)

_MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def run_dir_name(provider: str, model: str, condition: str) -> str:
    """``<provider>__<model>__<condition>`` with filesystem-safe characters."""
    safe = lambda s: "".join(c if c.isalnum() or c in "-._" else "-" for c in s)  # noqa: E731
    return f"{safe(provider)}__{safe(model)}__{safe(condition)}"


def png_size(data: bytes) -> Optional[tuple[int, int]]:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_jsonl_tolerant(path: Path, cls: type) -> list:
    """Read a JSONL file, skipping blank/corrupt lines (e.g. a line cut off by a crash)."""
    out: list = []
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(cls.model_validate_json(line))
            except (ValidationError, ValueError):
                log.warning("skipping unreadable line %d of %s", n, path)
    return out


def load_items(
    blind_dir: Union[str, Path],
    condition: str = "image",
    text_layer_pack: Union[None, str, Path] = None,
) -> list[BlindItem]:
    """Read ``blind_dir/questions.jsonl``. For ``text_layer`` every item must carry a text layer,
    either inline (pack from ``export_text_layer_pack``) or joined from ``text_layer_pack``."""
    if condition not in CONDITIONS:
        raise ValueError(f"unknown condition {condition!r}; expected one of {CONDITIONS}")
    qpath = Path(blind_dir) / "questions.jsonl"
    if not qpath.exists():
        raise FileNotFoundError(f"{qpath} not found (expected a blind pack: questions.jsonl + images/)")
    layers = load_text_layer_pack(text_layer_pack) if text_layer_pack else {}
    items: list[BlindItem] = []
    with qpath.open(encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if "text_layer" not in rec and rec.get("task_id") in layers:
                rec["text_layer"] = layers[rec["task_id"]]
            items.append(TextLayerItem.model_validate(rec) if "text_layer" in rec
                         else BlindItem.model_validate(rec))
    if condition == "text_layer":
        bad = [i.task_id for i in items if not getattr(i, "text_layer", "")]
        if bad:
            raise ValueError(
                f"condition 'text_layer' needs a text-layer pack: {len(bad)} item(s) have no text "
                f"layer (e.g. {bad[0]!r}). Run export_text_layer_pack(dataset_dir, out_dir) and "
                "pass out_dir as blind_dir (or as text_layer_pack=)."
            )
    return items


# --------------------------------------------------------------------------- #
# One item
# --------------------------------------------------------------------------- #
def _respond(item: BlindItem, prov: Provider, model: str, condition: str, blind_dir: Path) -> ModelResponse:
    fields: dict[str, Any] = dict(
        task_id=item.task_id, provider=prov.name, model_id=model, condition=condition,
        is_mock=prov.is_mock, prompt_version=PROMPT_VERSION, temperature=prov.temperature,
        max_tokens=prov.max_tokens,
    )
    raw, error, latency, in_tok, out_tok = "", None, None, None, None
    try:
        prompt = build_prompt(item, condition)
        fields["prompt_sha256"] = prompt_sha256(prompt)
        image: Optional[bytes] = None
        media = "image/png"
        if condition == "image":
            path = blind_dir / item.image
            if not item.image or not path.is_file():
                raise FileNotFoundError(f"image not found: {path}")
            image = path.read_bytes()
            media = _MEDIA_TYPES.get(path.suffix.lower(), "image/png")
            fields["image_sha256"] = hashlib.sha256(image).hexdigest()
        request = ProviderRequest(item=item, prompt=prompt, condition=condition, image=image,
                                  media_type=media)
        t0 = time.perf_counter()
        result = prov.complete(request, model)
        latency = round(time.perf_counter() - t0, 4)
        raw, in_tok, out_tok = result.text or "", result.input_tokens, result.output_tokens
        if result.temperature is not None:
            fields["temperature"] = result.temperature
    except Exception as e:  # noqa: BLE001  one failed call must never kill the run
        error = f"{type(e).__name__}: {e}"
        log.warning("task %s failed: %s", item.task_id, error)
    parsed = parse_answer(raw, item) if raw else None
    return ModelResponse(
        raw_text=raw, parsed=parsed, parse_ok=parsed is not None, latency_s=latency,
        input_tokens=in_tok, output_tokens=out_tok, timestamp=_now(), error=error, **fields,
    )


# --------------------------------------------------------------------------- #
# Run
# --------------------------------------------------------------------------- #
def _atomic_write(path: Path, responses: list[ModelResponse]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for r in responses:
                f.write(r.model_dump_json() + "\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def run_eval(
    blind_dir: Union[str, Path],
    provider: Union[str, Provider],
    model: str,
    out_dir: Union[str, Path],
    condition: str = "image",
    limit: Optional[int] = None,
    concurrency: int = 4,
    resume: bool = True,
    *,
    text_layer_pack: Union[None, str, Path] = None,
    provider_kwargs: Optional[dict[str, Any]] = None,
    show_progress: bool = True,
) -> Path:
    """Evaluate ``model`` on the blind pack and write ``out_dir/responses.jsonl`` (+ run_meta.json).

    * ``resume=True`` keeps successful responses already in ``out_dir`` and re-runs only missing or
      errored tasks; responses of a different (provider, model, condition) in that directory raise.
      ``resume=False`` starts the file afresh.
    * Per-call failures are recorded in ``ModelResponse.error``; configuration errors (missing SDK,
      key or file) raise before any call is made.
    * Returns the path of ``responses.jsonl``.
    """
    blind_dir, out_dir = Path(blind_dir), Path(out_dir)
    prov = get_provider(provider, **(provider_kwargs or {})) if isinstance(provider, str) else provider
    items = load_items(blind_dir, condition, text_layer_pack)
    if limit is not None:
        items = items[: max(0, int(limit))]
    prov.prepare()
    out_dir.mkdir(parents=True, exist_ok=True)
    resp_path = out_dir / "responses.jsonl"

    done: dict[str, ModelResponse] = {}
    if resume and resp_path.exists():
        existing = read_jsonl_tolerant(resp_path, ModelResponse)
        mine = (prov.name, model, condition, prov.is_mock)
        foreign = {(r.provider, r.model_id, r.condition, r.is_mock) for r in existing} - {mine}
        if foreign:
            raise ValueError(
                f"{resp_path} already holds responses of another run {sorted(foreign)}; "
                "use a separate out_dir per (provider, model, condition)"
            )
        done = {r.task_id: r for r in existing if r.error is None}  # last write wins
    _atomic_write(resp_path, list(done.values()))
    todo = [it for it in items if it.task_id not in done]
    log.info("%s/%s/%s: %d items, %d already done, %d to run", prov.name, model, condition,
             len(items), len(items) - len(todo), len(todo))

    meta_path = out_dir / "run_meta.json"
    first_started = _now()
    if meta_path.exists():
        try:
            first_started = json.loads(meta_path.read_text()).get("first_started_at", first_started)
        except ValueError:
            pass
    image_size = None
    if condition == "image" and items:
        p = blind_dir / items[0].image
        if p.is_file():
            image_size = png_size(p.read_bytes()[:32])
    meta = {
        "provider": prov.name, "model_id": model, "condition": condition, "is_mock": prov.is_mock,
        "prompt_version": PROMPT_VERSION, "prompt_template_sha256": template_fingerprint(),
        "temperature_requested": prov.temperature, "max_tokens": prov.max_tokens,
        "provider_settings": prov.describe(), "concurrency": concurrency,
        "image_size": list(image_size) if image_size else None, "blind_dir": str(blind_dir),
        "n_items": len(items), "first_started_at": first_started, "last_started_at": _now(),
        "python": platform.python_version(),
    }
    dump_json(meta_path, {**meta, "finished_at": None})

    if todo:
        _execute(todo, prov, model, condition, blind_dir, resp_path, concurrency, show_progress)

    order = {it.task_id: i for i, it in enumerate(items)}
    final = read_jsonl_tolerant(resp_path, ModelResponse)
    final.sort(key=lambda r: order.get(r.task_id, len(order)))
    _atomic_write(resp_path, final)
    dump_json(meta_path, {**meta, "finished_at": _now(),
                          "n_responses": len(final), "n_errors": sum(r.error is not None for r in final),
                          "n_parse_failures": sum(not r.parse_ok and r.error is None for r in final)})
    return resp_path


def _execute(todo: list[BlindItem], prov: Provider, model: str, condition: str, blind_dir: Path,
             resp_path: Path, concurrency: int, show_progress: bool) -> None:
    from tqdm import tqdm

    bar = tqdm(total=len(todo), desc=f"{prov.name}/{model}/{condition}", disable=not show_progress)
    with resp_path.open("a", encoding="utf-8") as out:

        def emit(r: ModelResponse) -> None:
            out.write(r.model_dump_json() + "\n")
            out.flush()
            bar.update(1)

        try:
            if concurrency <= 1:
                for it in todo:
                    emit(_respond(it, prov, model, condition, blind_dir))
            else:
                ex = ThreadPoolExecutor(max_workers=int(concurrency))
                try:
                    futures = [ex.submit(_respond, it, prov, model, condition, blind_dir) for it in todo]
                    for fut in as_completed(futures):
                        emit(fut.result())
                except BaseException:
                    ex.shutdown(wait=False, cancel_futures=True)  # Ctrl-C: keep what is on disk
                    raise
                else:
                    ex.shutdown(wait=True)
        finally:
            bar.close()


# --------------------------------------------------------------------------- #
# Out-of-band runs (the 'file' provider)
# --------------------------------------------------------------------------- #
def export_prompt_pack(
    blind_dir: Union[str, Path],
    out_path: Union[str, Path],
    condition: str = "image",
    text_layer_pack: Union[None, str, Path] = None,
) -> Path:
    """Write ``{task_id, condition, image, prompt, prompt_sha256}`` JSONL so someone (or Claude
    Code) can answer the tasks outside this process; import the answers with ``import_answers``."""
    items = load_items(blind_dir, condition, text_layer_pack)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for it in items:
            prompt = build_prompt(it, condition)
            f.write(json.dumps({
                "task_id": it.task_id,
                "condition": condition,
                "image": str(Path(blind_dir) / it.image) if condition == "image" else None,
                "prompt": prompt,
                "prompt_sha256": prompt_sha256(prompt),
            }) + "\n")
    return out_path


def import_answers(
    answers_jsonl: Union[str, Path],
    blind_dir: Union[str, Path],
    model: str,
    out_dir: Union[str, Path],
    condition: str = "image",
    **kw: Any,
) -> Path:
    """Turn out-of-band answers (``{task_id, raw_text}`` JSONL) into ``responses.jsonl``.

    Provider name is ``file``; ``model`` names the model that produced the answers."""
    kw.setdefault("concurrency", 1)
    kw.setdefault("show_progress", False)
    return run_eval(blind_dir, get_provider("file", path=answers_jsonl), model, out_dir,
                    condition=condition, **kw)
