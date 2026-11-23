import asyncio
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Optional

from livekit.agents import function_tool

try:
    from rapidfuzz import fuzz, process
except ImportError:  # pragma: no cover - listed in requirements.txt
    process = None

try:
    import pygetwindow as gw
except Exception:  # not installed or unsupported platform
    gw = None

logger = logging.getLogger(__name__)

HOME = os.path.expanduser("~")

# Opened via the Windows shell (ShellExecute), which also resolves registered "App Paths",
# so apps like chrome/winword work even when they are not on PATH.
COMMON_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "msedge": "msedge.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "spotify": "spotify:",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
}

COMMON_FOLDERS = {
    name: os.path.join(HOME, name.capitalize())
    for name in ("desktop", "documents", "downloads", "music", "videos", "pictures")
}
COMMON_FOLDERS.update({"user folder": HOME, "home": HOME})

DRIVES = {
    alias: f"{letter.upper()}:\\"
    for letter in "cdef"
    for alias in (f"{letter} drive", f"{letter}:", f"{letter}:/", f"{letter}:\\")
}

EXCLUDE_DIRS = {
    "node_modules", "venv", ".venv", "__pycache__", "site-packages", ".git", ".next",
    "AppData", "Program Files", "Program Files (x86)", "Windows", "$Recycle.Bin",
}
MAX_FILES_PER_ROOT = 5000
INDEX_TTL_SECONDS = 600
FUZZY_MIN_SCORE = 75

# Only plain names may be handed to the shell as a last resort (no &, |, >, quotes, etc.).
SAFE_NAME = re.compile(r"^[\w .+-]{1,64}$")


def _index_roots() -> List[str]:
    roots = [os.path.join(HOME, d) for d in ("Desktop", "Documents", "Downloads", "Music", "Videos", "Pictures")]
    onedrive = os.environ.get("OneDrive")
    if onedrive:
        roots += [os.path.join(onedrive, d) for d in ("Desktop", "Documents", "Pictures")]
    seen, result = set(), []
    for r in roots:
        key = os.path.normcase(os.path.realpath(r))
        if key not in seen and os.path.isdir(r):
            seen.add(key)
            result.append(r)
    return result


def _build_index_sync(roots: List[str]) -> Dict[str, str]:
    """Blocking directory walk -> {lowercase file name: full path}. Run in a worker thread."""
    index: Dict[str, str] = {}
    for root_dir in roots:
        count = 0
        for root, dirs, files in os.walk(root_dir):
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
            for f in files:
                if f.startswith(("~", ".")):
                    continue
                index.setdefault(f.lower(), os.path.join(root, f))
                count += 1
            if count >= MAX_FILES_PER_ROOT:
                break
    return index


_index: Optional[Dict[str, str]] = None
_index_built_at = 0.0
_index_lock: Optional[asyncio.Lock] = None
_refresh_task: Optional[asyncio.Task] = None
_background_tasks: set = set()


async def _rebuild_index() -> Dict[str, str]:
    global _index, _index_built_at
    started = time.perf_counter()
    new_index = await asyncio.to_thread(_build_index_sync, _index_roots())
    _index, _index_built_at = new_index, time.monotonic()
    logger.info(f"Indexed {len(new_index)} files in {time.perf_counter() - started:.2f}s")
    return new_index


async def get_index() -> Dict[str, str]:
    """Returns the file index. Builds it on first use; afterwards refreshes stale indexes in the background."""
    global _index_lock, _refresh_task
    if _index is None:
        if _index_lock is None:
            _index_lock = asyncio.Lock()
        async with _index_lock:
            if _index is None:
                return await _rebuild_index()
    if time.monotonic() - _index_built_at > INDEX_TTL_SECONDS and (_refresh_task is None or _refresh_task.done()):
        _refresh_task = asyncio.create_task(_rebuild_index())
    return _index


def search_file(query: str, index: Dict[str, str]) -> Optional[str]:
    if not index:
        return None
    if query in index:
        return index[query]
    if process is None:
        logger.error("rapidfuzz is not installed; fuzzy file search is unavailable.")
        return None
    match = process.extractOne(query, index.keys(), scorer=fuzz.WRatio, score_cutoff=FUZZY_MIN_SCORE)
    if match:
        name, score, _ = match
        logger.info(f"Matched '{query}' to '{name}' (score {score:.0f})")
        return index[name]
    return None


def _focus_window_sync(title_keyword: str) -> None:
    if not gw:
        return
    title_keyword = title_keyword.lower()
    try:
        for window in gw.getAllWindows():
            if title_keyword in window.title.lower():
                if window.isMinimized:
                    window.restore()
                window.activate()
                return
    except Exception as e:
        logger.debug(f"Could not focus window: {e}")


async def _focus_later(title_keyword: str) -> None:
    await asyncio.sleep(1.5)  # give the app time to create its window
    await asyncio.to_thread(_focus_window_sync, title_keyword)


def _open_path(target: str) -> None:
    if os.name == "nt":
        os.startfile(target)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])


def clean_name(name: str) -> str:
    cleaned = name.lower().strip().strip("\"'")
    for prefix in ("open ", "run ", "launch ", "start ", "play "):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
    if cleaned.startswith("the "):
        cleaned = cleaned[4:]
    return cleaned


@function_tool
async def Play_file(name: str) -> str:
    """
    Opens an application, folder, drive, or file on the user's computer by name.

    Use this when the user wants to open an app (Notepad, Calculator, Chrome, Paint, Spotify),
    a folder (Downloads, Desktop, Documents), a drive (C drive, D drive), or a file
    (for example "project report.pdf" or a song name).

    Args:
        name: Name of the app, folder, drive or file to open.
    """
    cleaned = clean_name(name)
    logger.info(f"Play_file: {name!r} -> {cleaned!r}")
    if not cleaned:
        return "Please tell me what to open."

    try:
        # 1. Known applications
        if cleaned in COMMON_APPS:
            _open_path(COMMON_APPS[cleaned])
            return f"Opened {name}."

        # 2. Known folders and drives
        folder = COMMON_FOLDERS.get(cleaned) or DRIVES.get(cleaned)
        if folder:
            if not os.path.exists(folder):
                return f"{name} is not available on this computer."
            _open_path(folder)
            return f"Opened {name}."

        # 3. Executables on PATH
        exe_path = shutil.which(cleaned) or shutil.which(cleaned.replace(" ", ""))
        if exe_path:
            subprocess.Popen([exe_path])
            return f"Opened {name}."

        # 4. Files in the user's folders (cached index, fuzzy matched)
        path = search_file(cleaned, await get_index())
        if path:
            _open_path(path)
            task = asyncio.create_task(_focus_later(os.path.splitext(os.path.basename(path))[0]))
            _background_tasks.add(task)
            task.add_done_callback(_background_tasks.discard)
            return f"Opened file {os.path.basename(path)}."

        # 5. Last resort: let Windows resolve a registered app name (no shell, plain names only)
        if os.name == "nt" and SAFE_NAME.match(cleaned):
            try:
                _open_path(cleaned.replace(" ", "") + ".exe" if "." not in cleaned else cleaned)
                return f"Opened {name}."
            except OSError:
                pass
    except Exception as e:
        logger.error(f"Failed to open {name!r}: {e}")
        return f"I couldn't open {name}: {e}"

    return f"I couldn't find any application, folder or file named {name}."
