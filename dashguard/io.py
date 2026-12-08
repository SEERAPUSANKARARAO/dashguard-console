"""Tiny JSONL helpers shared by all modules."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator, Type, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


def write_jsonl(path: str | Path, items: Iterable[BaseModel]) -> int:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with p.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(it.model_dump_json() + "\n")
            n += 1
    return n


def read_jsonl(path: str | Path, cls: Type[T]) -> Iterator[T]:
    with Path(path).open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield cls.model_validate_json(line)


def dump_json(path: str | Path, obj) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(obj, BaseModel):
        p.write_text(obj.model_dump_json(indent=2), encoding="utf-8")
    else:
        p.write_text(json.dumps(obj, indent=2, sort_keys=True), encoding="utf-8")
