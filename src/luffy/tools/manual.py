"""read_manual: how a command works, straight from this machine's manuals.

The model names a command (and optionally a topic such as "extract") and gets
the relevant part of its man page, so answers about flags come from the real,
installed documentation instead of memory.

Safety:

* The command name is validated (letters, digits and ``._+-`` only) and must be
  an executable found on PATH. Nothing goes through a shell.
* ``man`` is tried first. Only when there is no man page, and the config allows
  it, is ``<command> --help`` run: with no stdin and no terminal, a short
  timeout, in a scratch directory, and never for commands that could act on
  the machine even when asked for help.
* Output is capped; a long page is cut down to the paragraphs that mention the
  topic (or to the start of the page).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any

from ..config import ManualConfig

TOOL_NAMES = ("read_manual",)

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
# Never run these with --help: some ignore it and act on the machine.
NEVER_RUN = frozenset({
    "reboot", "shutdown", "halt", "poweroff", "init", "telinit", "dd", "mkfs",
    "fdisk", "diskutil", "newfs", "launchctl", "systemctl", "kill", "killall",
    "pkill", "rm", "mv", "sudo", "su", "login", "passwd", "format",
})

MANUAL_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "read_manual",
        "description": (
            "Read how a command-line tool works from the manual pages on this "
            "machine. Use it for questions about a command's options, flags or "
            "usage (for example which tar flag extracts into a directory) "
            "instead of answering from memory. Pass topic (a word like "
            "'extract' or '--exclude') to get only the matching parts of a "
            "long page."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The command name, such as tar, git or rsync. For a subcommand use the man page name, such as git-rebase.",
                },
                "topic": {
                    "type": "string",
                    "description": "Optional word or flag to look for in the page.",
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}


def _fail(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def _clean(text: str) -> str:
    """Drop backspace overstriking (man's bold/underline) and ANSI codes."""
    text = re.sub(r".\x08", "", text)
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _run(cmd: list[str], timeout: int, env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            cwd=tempfile.gettempdir(),
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return proc.returncode, (proc.stdout or "") + ("" if proc.stdout else (proc.stderr or ""))


def _select(text: str, topic: str | None, limit: int) -> tuple[str, bool]:
    """The part of a page to return, and whether it was cut."""
    if len(text) <= limit and not topic:
        return text, False
    paragraphs = re.split(r"\n\s*\n", text)
    head = text[: min(1200, limit // 4)]
    if topic:
        needle = topic.lower()
        hits = [p for p in paragraphs if needle in p.lower()]
        if hits:
            body = "\n\n".join(hits)
            joined = head + "\n\n[... matching parts for '" + topic + "' ...]\n\n" + body
            return joined[:limit], True
        return head + f"\n\n[no part of the page mentions '{topic}']", True
    return text[:limit], True


class ManualTools:
    def __init__(self, config: ManualConfig) -> None:
        self.cfg = config

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [MANUAL_TOOL]

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if name != "read_manual":
            return _fail(f"Unknown tool: {name}")
        command = str(arguments.get("command") or "").strip()
        topic = str(arguments.get("topic") or "").strip() or None
        if not NAME_RE.match(command):
            return _fail("read_manual takes a plain command name such as 'tar' or 'git-rebase'")
        base = command.split("-")[0] if "-" in command else command
        if shutil.which(command) is None and shutil.which(base) is None:
            return _fail(f"'{command}' is not installed on this machine")

        env = {**os.environ, "MANWIDTH": "100", "MANPAGER": "cat", "PAGER": "cat", "LC_ALL": "C", "COLUMNS": "100"}
        env.pop("MANOPT", None)
        code, text = _run(["man", command], self.cfg.timeout + 5, env)
        text = _clean(text) if code == 0 else ""
        source = f"man {command}"

        if not text and self.cfg.help_fallback and base not in NEVER_RUN and command not in NEVER_RUN:
            executable = shutil.which(command)
            if executable:
                code, out = _run([executable, "--help"], self.cfg.timeout, env)
                out = _clean(out)
                if out and len(out) > 20:
                    text, source = out, f"{command} --help"

        if not text:
            return _fail(f"no manual page found for '{command}'")
        shown, cut = _select(text, topic, self.cfg.max_chars)
        result: dict[str, Any] = {"ok": True, "source": source, "text": shown}
        if cut:
            result["note"] = (
                "Shortened. Call again with a topic (a word or flag) to see the matching parts."
                if not topic else "Shortened to the parts that mention the topic."
            )
        return json.dumps(result, ensure_ascii=False)
