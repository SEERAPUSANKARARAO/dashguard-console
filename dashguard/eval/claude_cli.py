"""``claude_cli`` provider: evaluate Claude models through a headless Claude Code process.

Why: the hackathon provides a Claude Code subscription, and this works without an API key.
Isolation (so the evaluated model sees only what an API model would see):

* every call runs in a FRESH temporary directory that contains only ``dashboard.png`` (image conditions)
  or nothing at all (``question_only`` / ``text_layer``): no dataset, no hidden files, no project docs;
* a minimal custom system prompt replaces Claude Code's default one; no MCP servers, no skills, no
  user/project settings, no session persistence;
* tools: ``Read`` only (to look at the image) for image conditions, no tools otherwise.

Limits (documented in the technical report): temperature cannot be set (recorded as -1, provider
default); the Claude Code harness adds its own framing around the prompt; the model sees the image
through the Read tool rather than as a raw API image block.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from dashguard.eval.providers import (
    UNSET_TEMPERATURE,
    Provider,
    ProviderConfigError,
    ProviderError,
    ProviderRequest,
    ProviderResult,
    call_with_retries,
)

SYSTEM_PROMPT = (
    "You are a careful evaluator. Answer exactly in the format the user requests, with no extra text."
)
IMAGE_INSTRUCTION = (
    "\n\nThe dashboard image is the file dashboard.png in the current directory. "
    "Open it with the Read tool and examine it carefully, then reply with ONLY the JSON object "
    "requested above."
)
_EMPTY_MCP = '{"mcpServers":{}}'


def find_claude_binary(explicit: Optional[str] = None) -> Optional[str]:
    """Prefer an explicit path, then DASHGUARD_CLAUDE_BIN, then Claude Code's own binary, then PATH."""
    for cand in (explicit, os.environ.get("DASHGUARD_CLAUDE_BIN"), os.environ.get("CLAUDE_CODE_EXECPATH")):
        if cand and Path(cand).is_file():
            return cand
    return shutil.which("claude")


class _Transient(RuntimeError):
    """Retryable failure (timeout, overload, rate limit)."""


class ClaudeCLIProvider(Provider):
    name = "claude_cli"
    is_mock = False
    temperature = UNSET_TEMPERATURE  # cannot be set through the CLI

    def __init__(self, claude_bin: Optional[str] = None, timeout: float = 300.0, max_attempts: int = 3, **_: Any):
        self.claude_bin = claude_bin
        self.timeout = timeout
        self.max_attempts = max_attempts
        self._bin: Optional[str] = None

    def prepare(self) -> None:
        self._bin = find_claude_binary(self.claude_bin)
        if not self._bin:
            raise ProviderConfigError(
                "claude_cli provider needs the Claude Code binary: set DASHGUARD_CLAUDE_BIN or put `claude` on PATH"
            )

    def describe(self) -> dict[str, Any]:
        return {
            **super().describe(),
            "binary": self._bin or self.claude_bin,
            "system_prompt": SYSTEM_PROMPT,
            "image_instruction": IMAGE_INSTRUCTION.strip(),
            "isolation": "fresh temp dir per call; Read tool only; no MCP/skills/settings",
        }

    # ------------------------------------------------------------------ #
    def _command(self, prompt: str, model: str, with_image: bool, mcp_path: Path) -> list[str]:
        assert self._bin
        cmd = [
            self._bin, "-p", prompt, "--model", model,
            "--system-prompt", SYSTEM_PROMPT,
            "--no-session-persistence", "--disable-slash-commands",
            "--strict-mcp-config", "--mcp-config", str(mcp_path),
            "--setting-sources", "local",
            "--output-format", "json",
        ]
        if with_image:
            cmd += ["--tools", "Read", "--allowedTools", "Read"]
        else:
            cmd += ["--tools", ""]
        return cmd

    def _run_once(self, request: ProviderRequest, model: str) -> ProviderResult:
        with tempfile.TemporaryDirectory(prefix="dg_eval_") as td:
            tdp = Path(td)
            with_image = request.image is not None
            prompt = request.prompt
            if with_image:
                (tdp / "dashboard.png").write_bytes(request.image)  # type: ignore[arg-type]
                prompt += IMAGE_INSTRUCTION
            mcp_path = tdp.parent / f"{tdp.name}.mcp.json"
            mcp_path.write_text(_EMPTY_MCP)
            try:
                proc = subprocess.run(
                    self._command(prompt, model, with_image, mcp_path),
                    cwd=td, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=self.timeout,
                )
            except subprocess.TimeoutExpired as e:
                raise _Transient(f"claude CLI timed out after {self.timeout}s") from e
            finally:
                mcp_path.unlink(missing_ok=True)
        out = (proc.stdout or "").strip()
        try:
            d = json.loads(out)
        except json.JSONDecodeError as e:
            raise ProviderError(f"claude CLI returned non-JSON (rc={proc.returncode}): {out[:200]} {proc.stderr[:200]}") from e
        text = str(d.get("result") or "")
        if d.get("is_error"):
            low = text.lower()
            if any(k in low for k in ("overloaded", "rate limit", "429", "529", "timeout", "temporarily")):
                raise _Transient(text[:300])
            raise ProviderError(f"claude CLI error: {text[:300]}")
        if not text.strip():
            raise ProviderError("claude CLI returned an empty result")
        usage = d.get("usage") or {}
        in_tok = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        resolved = [k for k in (d.get("modelUsage") or {}) if k == model or k.startswith(model)]
        return ProviderResult(
            text=text,
            input_tokens=in_tok or None,
            output_tokens=int(usage.get("output_tokens") or 0) or None,
            temperature=UNSET_TEMPERATURE,
            meta={"resolved_model": resolved[0] if resolved else None, "cost_usd": d.get("total_cost_usd"),
                  "num_turns": d.get("num_turns")},
        )

    def complete(self, request: ProviderRequest, model: str) -> ProviderResult:
        if self._bin is None:
            self.prepare()
        return call_with_retries(
            lambda: self._run_once(request, model),
            max_attempts=self.max_attempts, min_wait=3.0, max_wait=30.0,
            is_retryable=lambda e: isinstance(e, _Transient),
        )
