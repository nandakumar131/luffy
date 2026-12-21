"""save_note and add_todo: Luffy's only write actions, confined to one folder.

* Writes go to a single folder of the notes vault (``<vault>/luffy`` unless
  ``[notes] write_dir`` says otherwise) and nowhere else. The vault itself must
  already exist, so a mistyped vault path never creates a stray directory.
* Everything is append-only: existing lines are never edited or removed, and
  symlinks are refused.
* ``Notes.md`` collects notes under a timestamped heading. ``Todo.md`` collects
  tasks as ``- [ ] text #today ⏫``, the format the ``todo`` script and the
  Obsidian Tasks plugin read, so they show up in ``todo today`` and ``lookout``.
* Both are marked in the model's instructions as "only when the user asks".
"""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import re
from pathlib import Path
from typing import Any

from ..config import NotesConfig

TOOL_NAMES = ("save_note", "add_todo")

MAX_NOTE = 4000
MAX_TODO = 300

NOTE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "save_note",
        "description": (
            "Save a note to the user's notes vault (the luffy folder). Use it "
            "ONLY when the user explicitly asks to remember, note down or save "
            "something. Write the note as the user would want to read it later, "
            "self-contained, without 'the user said'. It is append-only."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The note text (Markdown is fine)."},
                "title": {"type": "string", "description": "Optional short title."},
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}

TODO_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "add_todo",
        "description": (
            "Add a task to the user's todo list in the notes vault. Use it ONLY "
            "when the user explicitly asks to add a todo or a reminder task. "
            "One short line, imperative, self-contained."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The task, one line."},
                "when": {
                    "type": "string",
                    "enum": ["today", "review", "later"],
                    "description": "today for today's list, review for something to review, later (default) for no tag.",
                },
                "urgent": {"type": "boolean", "description": "Mark as urgent (high priority)."},
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}


def _fail(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def _tilde(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home) else text


def _clean(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()


class VaultTools:
    def __init__(self, config: NotesConfig) -> None:
        self.cfg = config

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [NOTE_TOOL, TODO_TOOL]

    # -- location ------------------------------------------------------------

    def target_dir(self) -> tuple[Path | None, str | None]:
        """The folder writes go to (created on use), or (None, why not)."""
        if self.cfg.write_dir:
            folder = Path(self.cfg.write_dir).expanduser()
            if not folder.parent.is_dir():
                return None, f"{_tilde(folder.parent)} does not exist; fix [notes] write_dir"
            return folder, None
        if not self.cfg.paths:
            return None, "no notes folder is configured ([notes] paths)"
        vault = Path(self.cfg.paths[0]).expanduser()
        if not vault.is_dir():
            return None, f"the notes folder {_tilde(vault)} does not exist; fix [notes] paths"
        return vault / "luffy", None

    def _file(self, name: str) -> tuple[Path | None, str | None]:
        folder, why = self.target_dir()
        if folder is None:
            return None, why
        if folder.is_symlink():
            return None, "the luffy folder is a symlink; refusing to write through it"
        folder.mkdir(exist_ok=True)
        path = folder / name
        if path.is_symlink():
            return None, f"{name} is a symlink; refusing to write through it"
        return path, None

    @staticmethod
    def _append(path: Path, header: str, chunk: str) -> None:
        new = not path.exists()
        with open(path, "a", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            if new:
                handle.write(header)
            handle.write(chunk)

    # -- tools ---------------------------------------------------------------

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if not self.cfg.write:
            return _fail("writing to the notes vault is turned off ([notes] write = false)")
        if name == "save_note":
            return self._save_note(arguments)
        if name == "add_todo":
            return self._add_todo(arguments)
        return _fail(f"Unknown tool: {name}")

    def _save_note(self, arguments: dict[str, Any]) -> str:
        text = _clean(str(arguments.get("text") or ""))
        title = " ".join(_clean(str(arguments.get("title") or "")).split())[:80]
        if not text:
            return _fail("save_note needs some text")
        if len(text) > MAX_NOTE:
            return _fail(f"the note is too long ({len(text)} characters, the limit is {MAX_NOTE})")
        path, why = self._file("Notes.md")
        if path is None:
            return _fail(why or "cannot write")
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        heading = f"## {stamp}" + (f" · {title}" if title else "")
        try:
            self._append(path, "# Luffy notes\n\nSaved by Luffy; newest at the bottom.\n\n", f"{heading}\n\n{text}\n\n")
        except OSError as exc:
            return _fail(f"could not write {_tilde(path)}: {exc}")
        return json.dumps({"ok": True, "file": _tilde(path), "saved": f"{heading}: {text[:200]}"}, ensure_ascii=False)

    def _add_todo(self, arguments: dict[str, Any]) -> str:
        text = " ".join(_clean(str(arguments.get("text") or "")).split())
        when = str(arguments.get("when") or "later").lower()
        urgent = bool(arguments.get("urgent"))
        if not text:
            return _fail("add_todo needs the task text")
        if len(text) > MAX_TODO:
            return _fail(f"the task is too long ({len(text)} characters, the limit is {MAX_TODO}); keep it to one line")
        if when not in ("today", "review", "later"):
            return _fail("when must be today, review or later")
        # A task must stay one line and must not smuggle in its own tags.
        text = re.sub(r"(?<!\S)#(today|review)\b", "", text, flags=re.I).replace("⏫", "")
        text = " ".join(text.split())
        if not text:
            return _fail("add_todo needs the task text")
        line = f"- [ ] {text}" + (f" #{when}" if when != "later" else "") + (" ⏫" if urgent else "")
        path, why = self._file("Todo.md")
        if path is None:
            return _fail(why or "cannot write")
        try:
            existing = path.read_text(encoding="utf-8") if path.exists() else ""
            if line in existing.splitlines():
                return json.dumps({"ok": True, "file": _tilde(path), "added": line, "note": "already on the list, nothing added"}, ensure_ascii=False)
            self._append(path, "# Luffy todo\n\n", line + "\n")
        except OSError as exc:
            return _fail(f"could not write {_tilde(path)}: {exc}")
        return json.dumps({"ok": True, "file": _tilde(path), "added": line}, ensure_ascii=False)
