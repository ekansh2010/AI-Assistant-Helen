"""
Helen Workspace: a local MCP server (stdio) with notes, to-dos and a PC status check.

Helen starts it automatically (see mcp_setup.py), but it is a standard MCP server, so any
MCP client can use it too, e.g. `mcp dev Helen_code/helen_mcp_server.py` or Claude Desktop.

Data lives in Helen_code/data/workspace.json (override with HELEN_DATA_DIR).
stdout carries the MCP protocol, so this file must never print(); log to stderr only.
"""
import json
import logging
import os
import platform
import shutil
import sys
import threading
from datetime import datetime
from pathlib import Path

from mcp.server.fastmcp import FastMCP

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[helen-mcp] %(message)s")
logger = logging.getLogger("helen-mcp")

DATA_DIR = Path(os.getenv("HELEN_DATA_DIR") or Path(__file__).parent / "data")
STORE = DATA_DIR / "workspace.json"
_lock = threading.Lock()

mcp = FastMCP("helen-workspace")


def _load() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"notes": [], "tasks": []}


def _save(data: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STORE)  # atomic on the same volume


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@mcp.tool()
def add_note(text: str, tag: str = "") -> str:
    """Save a note for the user (an idea, a number, something to look at later). Optional short tag like 'work'."""
    text = text.strip()
    if not text:
        return "Nothing to save: the note was empty."
    with _lock:
        data = _load()
        data["notes"].append({"id": len(data["notes"]) + 1, "text": text, "tag": tag.strip().lower(), "created": _now()})
        _save(data)
    return f"Saved note {len(data['notes'])}."


@mcp.tool()
def search_notes(query: str = "", limit: int = 5) -> str:
    """Find the user's saved notes. Empty query returns the most recent notes."""
    notes = _load()["notes"]
    words = [w for w in query.lower().split() if len(w) > 2]
    if words:
        scored = [(sum(w in (n["text"] + " " + n["tag"]).lower() for w in words), n) for n in notes]
        notes = [n for s, n in sorted(scored, key=lambda x: -x[0]) if s > 0]
    else:
        notes = list(reversed(notes))
    notes = notes[: max(1, min(limit, 20))]
    if not notes:
        return "No matching notes."
    return "\n".join(f"Note {n['id']} ({n['created'][:10]}{', ' + n['tag'] if n['tag'] else ''}): {n['text']}" for n in notes)


@mcp.tool()
def add_task(title: str, due: str = "") -> str:
    """Add a to-do item. `due` is free text such as 'tomorrow' or '2026-12-10'."""
    title = title.strip()
    if not title:
        return "Nothing to add: the task was empty."
    with _lock:
        data = _load()
        task_id = max((t["id"] for t in data["tasks"]), default=0) + 1
        data["tasks"].append({"id": task_id, "title": title, "due": due.strip(), "done": False, "created": _now()})
        _save(data)
    return f"Added task {task_id}: {title}" + (f", due {due}." if due else ".")


@mcp.tool()
def list_tasks(include_done: bool = False) -> str:
    """List the user's to-do items (open ones by default)."""
    tasks = [t for t in _load()["tasks"] if include_done or not t["done"]]
    if not tasks:
        return "The to-do list is empty."
    return "\n".join(
        f"Task {t['id']}: {t['title']}" + (f" (due {t['due']})" if t["due"] else "") + (" [done]" if t["done"] else "")
        for t in tasks
    )


@mcp.tool()
def complete_task(task: str) -> str:
    """Mark a to-do as done. `task` can be its number or a few words from its title."""
    with _lock:
        data = _load()
        open_tasks = [t for t in data["tasks"] if not t["done"]]
        match = None
        if task.strip().isdigit():
            match = next((t for t in open_tasks if t["id"] == int(task)), None)
        if match is None:
            needle = task.lower().strip()
            match = next((t for t in open_tasks if needle and needle in t["title"].lower()), None)
        if match is None:
            return f"No open task matches '{task}'."
        match["done"] = True
        match["completed"] = _now()
        _save(data)
    return f"Marked task {match['id']} as done: {match['title']}."


@mcp.tool()
def system_status() -> str:
    """Report the computer's OS, free disk space and (on laptops) battery level."""
    parts = [f"{platform.system()} {platform.release()}"]
    disk = shutil.disk_usage(Path.home().anchor or "/")
    parts.append(f"{disk.free / 1e9:.0f} GB free of {disk.total / 1e9:.0f} GB on the main drive")
    battery = _battery()
    if battery:
        parts.append(battery)
    return ". ".join(parts) + "."


def _battery() -> str:
    if sys.platform != "win32":
        return ""
    import ctypes

    class _Power(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte),
                    ("saver", ctypes.c_byte), ("life", ctypes.c_ulong), ("full", ctypes.c_ulong)]

    status = _Power()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)) or status.percent in (-1, 255):
        return ""
    return f"battery at {status.percent} percent, {'charging' if status.ac == 1 else 'on battery'}"


if __name__ == "__main__":
    logger.info(f"Helen workspace MCP server starting (data: {STORE})")
    mcp.run()  # stdio transport
