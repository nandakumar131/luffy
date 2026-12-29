"""What Luffy is doing right now, for progress displays.

The agent calls :func:`set` at each step ("thinking", "reading cli.py",
"git diff", ...). Two kinds of listeners see it:

* in-process callbacks (the CLI spinner), registered with :func:`subscribe`;
* a status file, when ``LUFFY_STATUS_FILE`` is set (the shell's Alt-Enter
  spinner reads it, because Luffy runs in a separate process there).

Both are best effort: a progress display must never break an answer.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

_listeners: list[Callable[[str], None]] = []


def subscribe(callback: Callable[[str], None]) -> Callable[[], None]:
    """Register a callback; returns a function that removes it."""
    _listeners.append(callback)

    def unsubscribe() -> None:
        if callback in _listeners:
            _listeners.remove(callback)

    return unsubscribe


def set(text: str) -> None:  # noqa: A001 - reads naturally as status.set(...)
    text = " ".join(text.split())[:80]
    for callback in list(_listeners):
        try:
            callback(text)
        except Exception:
            pass

    path = os.environ.get("LUFFY_STATUS_FILE")
    if path:
        try:
            tmp = f"{path}.tmp"
            Path(tmp).write_text(text, encoding="utf-8")
            os.replace(tmp, path)  # atomic: a reader never sees half a line
        except OSError:
            pass


def _short(value: Any, limit: int = 28) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def describe_call(name: str, arguments: dict[str, Any]) -> str:
    """A short, human phrase for a tool call, e.g. ``reading cli.py``."""
    if name == "read_file":
        return f"reading {os.path.basename(str(arguments.get('path') or '')) or 'a file'}"
    if name == "list_files":
        target = os.path.basename(str(arguments.get("path") or "").rstrip("/")) or "the project"
        return f"listing {target}"
    if name == "search_code":
        return f"searching the code for '{_short(arguments.get('pattern'))}'"
    if name == "search_notes":
        return "searching your notes"
    if name == "git":
        return f"git {arguments.get('command') or 'read'}"
    if name == "luffy_info":
        return "checking my own setup"
    if name == "read_manual":
        return f"reading the manual for {_short(arguments.get('command'))}"
    if name == "list_notes":
        return "looking through your saved notes"
    if name == "save_note":
        topic = str(arguments.get("file") or "").strip()
        return f"saving a note to {_short(topic)}" if topic else "saving a note"
    if name == "add_todo":
        return "adding a todo"
    return f"running {name}"
