"""Minimal ``.env`` loader (stdlib only, no new dependency).

Used by ``python3 -m dashguard`` so model API keys can live in a git-ignored ``./.env``.
Values already present in the process environment always win, and values are never printed
or logged. It is deliberately NOT called from ``cli.main`` so the test suite never reads a
developer's real keys.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import List, Union

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value.split(" #", 1)[0].rstrip()  # strip an inline comment on unquoted values


def load_dotenv(path: Union[str, Path] = ".env") -> List[str]:
    """Load KEY=VALUE lines into ``os.environ`` without overriding existing variables.

    Returns the names that were set (never the values). A missing file is not an error.
    """
    p = Path(path)
    if not p.is_file():
        return []
    set_names: List[str] = []
    for raw in p.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = _LINE.match(raw)
        if not m:
            continue
        name, value = m.group(1), _unquote(m.group(2))
        if value and name not in os.environ:
            os.environ[name] = value
            set_names.append(name)
    return set_names
