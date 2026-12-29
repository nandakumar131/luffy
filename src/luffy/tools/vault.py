"""save_note, add_todo and list_notes: Luffy's only write actions, confined to one folder.

* Writes go to a single folder of the notes vault (``<vault>/luffy`` unless
  ``[notes] write_dir`` says otherwise) and nowhere else. The vault itself must
  already exist, so a mistyped vault path never creates a stray directory.
* Everything is append-only: existing lines are never edited or removed, and
  symlinks are refused.
* ``Notes.md`` collects quick notes under a timestamped heading, and ``Todo.md``
  collects tasks as ``- [ ] text #today ⏫``, the format the ``todo`` script and
  the Obsidian Tasks plugin read, so they show up in ``todo today`` and
  ``lookout``. Either tool can also take a ``file`` to use a topic file (for
  example ``Raft``) in the same folder: an existing file is matched without
  regard to case, otherwise a new one is created. ``list_notes`` shows what is
  there so the model can choose. The folder stays flat and is capped at
  ``MAX_FILES`` files.
* The write tools are marked in the model's instructions as "only when the user
  asks".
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

TOOL_NAMES = ("save_note", "add_todo", "list_notes")

MAX_NOTE = 4000
MAX_TODO = 300
MAX_FILES = 200
MAX_NAME = 60
NOTES_FILE = "Notes.md"
TODO_FILE = "Todo.md"

FILE_PARAM: dict[str, Any] = {
    "type": "string",
    "description": (
        "Optional topic file in the luffy folder, such as 'Raft' or 'HDFS upgrade' "
        "(no folders, no extension needed). An existing file is reused, otherwise "
        "it is created. Omit it for quick notes."
    ),
}
NOTE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "save_note",
        "description": (
            "Save a note to the user's notes vault (the luffy folder). Use it "
            "ONLY when the user explicitly asks to remember, note down or save "
            "something. Write the note as the user would want to read it later, "
            "self-contained, without 'the user said'. It is append-only. Without "
            "'file' it goes to the general Notes.md; give 'file' to append to a "
            "topic file (call list_notes first to see which exist) or to start a "
            "new one."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The note text (Markdown is fine)."},
                "title": {"type": "string", "description": "Optional short title."},
                "file": FILE_PARAM,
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
            "One short line, imperative, self-contained. It goes to Todo.md "
            "unless 'file' names a project file."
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
                "file": FILE_PARAM,
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    },
}

LIST_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "list_notes",
        "description": (
            "List the files in the user's luffy notes folder (name, size, last "
            "modified, first heading). Call it before save_note or add_todo with a "
            "'file' so you append to the right file instead of creating a duplicate. "
            "Read-only."
        ),
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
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
        return [NOTE_TOOL, TODO_TOOL, LIST_TOOL]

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

    def _folder(self, create: bool) -> tuple[Path | None, str | None]:
        folder, why = self.target_dir()
        if folder is None:
            return None, why
        if folder.is_symlink():
            return None, "the luffy folder is a symlink; refusing to write through it"
        if create:
            folder.mkdir(exist_ok=True)
        return folder, None

    @staticmethod
    def _existing(folder: Path) -> list[Path]:
        if not folder.is_dir():
            return []
        return sorted(p for p in folder.iterdir() if p.suffix == ".md" and not p.name.startswith(".") and not p.is_symlink() and p.is_file())

    def _file(self, requested: str, default: str, other_default: str) -> tuple[Path | None, str | None]:
        """Resolve a target file: the default, or a flat topic file in the folder."""
        folder, why = self._folder(create=True)
        if folder is None:
            return None, why
        raw = " ".join(_clean(requested).split())
        if not raw:
            name = default
        else:
            raw = raw[:-3] if raw.lower().endswith(".md") else raw
            if not raw or raw.startswith(".") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.\-]*", raw) or ".." in raw:
                return None, "file must be a plain name such as 'Raft' (letters, digits, spaces, - _ .; no folders)"
            if len(raw) > MAX_NAME:
                return None, f"the file name is too long (the limit is {MAX_NAME} characters)"
            name = raw + ".md"
        # Todo.md belongs to add_todo and Notes.md to save_note.
        if name.lower() == other_default.lower():
            tool = "add_todo" if other_default == TODO_FILE else "save_note"
            return None, f"{other_default} is for {tool}; use that tool, or pick a topic file name"
        files = self._existing(folder)
        match = next((p for p in files if p.name.lower() == name.lower()), None)
        if match is None and len(files) >= MAX_FILES:
            return None, f"the luffy folder already has {MAX_FILES} files; add to an existing one"
        path = match or folder / name
        if path.is_symlink():
            return None, f"{path.name} is a symlink; refusing to write through it"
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
        if name == "list_notes":
            return self._list_notes()
        return _fail(f"Unknown tool: {name}")

    def _save_note(self, arguments: dict[str, Any]) -> str:
        text = _clean(str(arguments.get("text") or ""))
        title = " ".join(_clean(str(arguments.get("title") or "")).split())[:80]
        if not text:
            return _fail("save_note needs some text")
        if len(text) > MAX_NOTE:
            return _fail(f"the note is too long ({len(text)} characters, the limit is {MAX_NOTE})")
        path, why = self._file(str(arguments.get("file") or ""), NOTES_FILE, TODO_FILE)
        if path is None:
            return _fail(why or "cannot write")
        created = not path.exists()
        stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        heading = f"## {stamp}" + (f" · {title}" if title else "")
        try:
            top = "# Luffy notes\n\nSaved by Luffy; newest at the bottom.\n\n" if path.name == NOTES_FILE else f"# {path.stem}\n\nCreated by Luffy on {stamp[:10]}; newest at the bottom.\n\n"
            self._append(path, top, f"{heading}\n\n{text}\n\n")
        except OSError as exc:
            return _fail(f"could not write {_tilde(path)}: {exc}")
        result: dict[str, Any] = {"ok": True, "file": _tilde(path), "saved": f"{heading}: {text[:200]}"}
        if created:
            result["created_new_file"] = True
        return json.dumps(result, ensure_ascii=False)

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
        path, why = self._file(str(arguments.get("file") or ""), TODO_FILE, NOTES_FILE)
        if path is None:
            return _fail(why or "cannot write")
        try:
            existing = path.read_text(encoding="utf-8") if path.exists() else ""
            if line in existing.splitlines():
                return json.dumps({"ok": True, "file": _tilde(path), "added": line, "note": "already on the list, nothing added"}, ensure_ascii=False)
            top = "# Luffy todo\n\n" if path.name == TODO_FILE else f"# {path.stem}\n\n"
            self._append(path, top, line + "\n")
        except OSError as exc:
            return _fail(f"could not write {_tilde(path)}: {exc}")
        return json.dumps({"ok": True, "file": _tilde(path), "added": line}, ensure_ascii=False)

    def _list_notes(self) -> str:
        folder, why = self._folder(create=False)
        if folder is None:
            return _fail(why or "cannot read")
        rows = []
        for path in self._existing(folder):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
                stat = path.stat()
            except OSError:
                continue
            head = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
            rows.append({
                "file": path.name,
                "lines": text.count("\n"),
                "modified": dt.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d"),
                "heading": head[:80],
            })
        note = "" if rows else "the luffy folder has no files yet"
        return json.dumps({"ok": True, "folder": _tilde(folder), "files": rows, "note": note}, ensure_ascii=False)
