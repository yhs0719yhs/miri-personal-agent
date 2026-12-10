"""Small file helpers shared by tools and the CLI.

The agent works on a *workspace*: a directory that holds the user's profile,
preferences, program snapshots, inbox events, watch state, action log, drafts and
outbox. Every run gets its own copy so a demo run never damages the sample data.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def read_yaml(path: Path) -> dict[str, Any]:
    import yaml

    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def write_yaml(path: Path, data: dict[str, Any]) -> None:
    import yaml

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def clone_workspace(template: Path, target: Path) -> Path:
    """Copy the sample workspace into a fresh run directory."""
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(template, target)
    for name in ("drafts", "outbox/sent"):
        (target / name).mkdir(parents=True, exist_ok=True)
    return target


_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of a tool message.

    Built-in ``read_file`` prefixes a file with a line-count header
    (``@@ lines 1-3 of 3 @@``), so the payload is located instead of assumed.
    """
    match = _JSON_BLOCK.search(text)
    if not match:
        raise ValueError(f"no JSON object in tool output: {text[:200]}")
    return json.loads(match.group(0))


def parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)
