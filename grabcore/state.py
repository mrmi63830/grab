"""Persistent state: download history and chunk maps."""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from .util import HISTORY_PATH, app_dir


# --------------------------------------------------------------------------
# history
# --------------------------------------------------------------------------
def load_history() -> list[dict]:
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def save_history(items: list[dict]) -> None:
    app_dir()
    tmp = HISTORY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[-300:], indent=2), encoding="utf-8")
    tmp.replace(HISTORY_PATH)


def new_id() -> str:
    return uuid.uuid4().hex[:8]


def add_entry(entry: dict) -> dict:
    items = load_history()
    entry.setdefault("id", new_id())
    entry["created"] = time.time()
    entry["updated"] = time.time()
    items.append(entry)
    save_history(items)
    return entry


def update_entry(entry_id: str, **fields) -> None:
    items = load_history()
    for item in items:
        if item.get("id") == entry_id:
            item.update(fields)
            item["updated"] = time.time()
            break
    save_history(items)


def get_entry(entry_id: str) -> dict | None:
    for item in load_history():
        if item.get("id") == entry_id:
            return item
    return None


def find_by_url(url: str) -> list[dict]:
    return [item for item in load_history() if item.get("url") == url]


def delete_entry(entry_id: str) -> None:
    items = [item for item in load_history() if item.get("id") != entry_id]
    save_history(items)


def find_reusable(url: str, format_ids: list[str]) -> dict | None:
    """Return an unfinished entry for the same url + same formats, if any."""
    wanted = set(format_ids)
    for item in reversed(load_history()):
        if item.get("url") != url:
            continue
        if item.get("status") not in ("downloading", "incomplete", "error"):
            continue
        have = {str(p.get("format_id")) for p in item.get("streams") or []}
        if have == wanted:
            return item
    return None


# --------------------------------------------------------------------------
# chunk state (one JSON per stream file)
# --------------------------------------------------------------------------
def state_path_for(file_path: Path) -> Path:
    return file_path.with_name(file_path.name + ".grabjson")


def load_state(file_path: Path) -> dict | None:
    sp = state_path_for(file_path)
    try:
        data = json.loads(sp.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("total"):
            return data
    except Exception:
        pass
    return None


def save_state(file_path: Path, data: dict) -> None:
    sp = state_path_for(file_path)
    tmp = sp.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, sp)
    except Exception:
        pass


def drop_state(file_path: Path) -> None:
    try:
        state_path_for(file_path).unlink(missing_ok=True)
    except Exception:
        pass
