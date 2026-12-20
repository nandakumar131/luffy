"""Read-only git access for the code tools: status, diffs, commits, history.

One tool, ``git``, with a fixed set of commands. Nothing here can change a
repository:

* The command is chosen from a fixed list and the argument list is built by
  this module (no shell), so the model cannot add flags or sub-commands.
* Refs are validated (no leading ``-``, no ``:``), so ``--output=...`` style
  flags and ``ref:path`` (which would read a file's content at a revision and
  slip past the secret-file rules) are impossible.
* Anything git would run on our behalf is turned off: pagers, external diff
  tools (the user may have difftastic configured), text conversion filters
  and fsmonitor hooks. ``--no-optional-locks`` keeps ``status`` from touching
  the index.
* Files that look like secrets (``.env``, keys, credentials, ...) are
  excluded from every diff and patch with pathspecs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable

GIT_COMMANDS = ("status", "diff", "staged_diff", "show", "log", "branches")

GIT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "git",
        "description": (
            "Read-only git for the user's current project. Commands: "
            "'status' (branch and changed files), 'diff' (unstaged changes; "
            "with ref, the working tree against that ref; with ref and ref2, "
            "the changes between them), 'staged_diff' (what is staged for the "
            "next commit), 'show' (one commit with its message and changes; "
            "default HEAD, the last commit), 'log' (commit history, newest "
            "first; filter by path, author, since, grep) and 'branches'. "
            "For a big change set stat=true first to see which files changed, "
            "then ask again with path for one file. Cannot modify anything."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "enum": list(GIT_COMMANDS),
                    "description": "Which read-only git command to run.",
                },
                "ref": {
                    "type": "string",
                    "description": (
                        "Commit, branch, tag or range, e.g. HEAD~2, main, "
                        "v1.2, main..HEAD. For show: the commit (default "
                        "HEAD). For log: where to start."
                    ),
                },
                "ref2": {
                    "type": "string",
                    "description": "Second ref for 'diff' (compares ref with ref2).",
                },
                "path": {
                    "type": "string",
                    "description": "Limit to this file or directory, relative to the project root.",
                },
                "stat": {
                    "type": "boolean",
                    "description": "diff/staged_diff/show: only the per-file change summary, no patch.",
                },
                "max_count": {
                    "type": "integer",
                    "description": "log: how many commits (default 20, at most 100).",
                },
                "author": {
                    "type": "string",
                    "description": "log: only commits by this author (name or email part).",
                },
                "since": {
                    "type": "string",
                    "description": "log: only commits after this date, e.g. '2 weeks ago' or 2026-01-01.",
                },
                "grep": {
                    "type": "string",
                    "description": "log: only commits whose message matches this text.",
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}

_REF = re.compile(r"[A-Za-z0-9._/@{}^~+\-]+")
_TEXT_LIMIT = 200


def _error(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def _clean_ref(value: Any, label: str) -> tuple[str | None, str | None]:
    """A validated ref, or (None, reason). Empty/missing is fine (None, None)."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if not isinstance(value, str):
        return None, f"{label} must be text"
    value = value.strip()
    if value.startswith("-") or not _REF.fullmatch(value) or len(value) > 120:
        return None, f"Not an allowed {label}: {value[:60]!r}"
    return value, None


def _clean_text(value: Any, label: str) -> tuple[str | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if not isinstance(value, str) or len(value) > _TEXT_LIMIT or "\n" in value:
        return None, f"{label} must be a short single line of text"
    return value.strip(), None


def _exclude_pathspecs(deny_files: tuple[str, ...]) -> list[str]:
    return [f":(exclude,glob,icase)**/{pattern}" for pattern in deny_files] + [
        f":(exclude,glob,icase){pattern}" for pattern in deny_files
    ]


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(GIT_PAGER="cat", PAGER="cat", LC_ALL="C", GIT_TERMINAL_PROMPT="0")
    for name in ("GIT_EXTERNAL_DIFF", "GIT_DIFF_OPTS", "GIT_OPTIONAL_LOCKS"):
        env.pop(name, None)
    return env


def run_git(
    root: Path,
    args: dict[str, Any],
    *,
    deny_files: tuple[str, ...],
    max_chars: int,
    resolve_path: Callable[[Any], tuple[Path | None, str | None]],
    take: Callable[[str], str],
) -> str:
    """Run one read-only git command in ``root`` and return the tool's JSON."""
    command = args.get("command")
    if command not in GIT_COMMANDS:
        return _error(f"command must be one of: {', '.join(GIT_COMMANDS)}")

    ref, err = _clean_ref(args.get("ref"), "ref")
    if err:
        return _error(err)
    ref2, err = _clean_ref(args.get("ref2"), "ref2")
    if err:
        return _error(err)

    pathspec: list[str] = []
    if args.get("path") not in (None, ""):
        resolved, err = resolve_path(args.get("path"))
        if err:
            return _error(err)
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            return _error("path must be inside the project")
        if str(rel) != ".":
            pathspec = [f":(literal){rel}"]

    stat = bool(args.get("stat"))
    patch_excludes = _exclude_pathspecs(deny_files)
    argv: list[str]

    if command == "status":
        argv = ["status", "--short", "--branch"]
    elif command == "branches":
        argv = ["branch", "--all", "--verbose", "--no-color"]
    elif command in ("diff", "staged_diff"):
        argv = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        if command == "staged_diff":
            argv.append("--cached")
        argv.append("--stat" if stat else "--patch")
        if ref:
            argv.append(ref)
        if ref2:
            argv.append(ref2)
        argv += ["--", *(pathspec or ["."]), *patch_excludes]
    elif command == "show":
        argv = ["show", "--no-ext-diff", "--no-textconv", "--no-color",
                "--format=fuller", "--stat"]
        argv.append("--no-patch" if stat else "--patch")
        argv.append(ref or "HEAD")
        argv += ["--", *(pathspec or ["."]), *patch_excludes]
    else:  # log
        author, err = _clean_text(args.get("author"), "author")
        if err:
            return _error(err)
        since, err = _clean_text(args.get("since"), "since")
        if err:
            return _error(err)
        grep, err = _clean_text(args.get("grep"), "grep")
        if err:
            return _error(err)
        try:
            count = int(args.get("max_count") or 20)
        except (TypeError, ValueError):
            return _error("max_count must be a number")
        count = max(1, min(count, 100))
        argv = ["log", f"--max-count={count}", "--date=short", "--no-color",
                "--no-ext-diff", "--no-textconv",
                "--format=%h %ad %an  %s%d"]
        if stat:
            argv.append("--stat")
        if author:
            argv.append(f"--author={author}")
        if since:
            argv.append(f"--since={since}")
        if grep:
            argv.append(f"--grep={grep}")
        if ref:
            argv.append(ref)
        argv += ["--", *pathspec, *(patch_excludes if stat else [])]
        if argv[-1] == "--":
            argv.pop()

    full = [
        "git", "--no-pager", "--no-optional-locks",
        "-c", "core.fsmonitor=false", "-c", "color.ui=never",
        "-c", "core.quotepath=false", "-C", str(root), *argv,
    ]
    try:
        done = subprocess.run(
            full, capture_output=True, text=True, errors="replace",
            timeout=20, stdin=subprocess.DEVNULL, env=_env(),
        )
    except subprocess.TimeoutExpired:
        return _error("git timed out; narrow it with path, ref or max_count")
    except OSError as exc:
        return _error(f"git is not available: {exc}")

    if done.returncode != 0:
        message = (done.stderr.strip().splitlines() or ["git failed"])[0]
        if "not a git repository" in message:
            message = "This project is not a git repository."
        return _error(message[:300])

    output = done.stdout
    result: dict[str, Any] = {"ok": True, "command": command}
    if not output.strip():
        result["output"] = ""
        result["note"] = "No output: nothing changed or nothing matched."
        return json.dumps(result)

    clipped = output[:max_chars]
    result["output"] = take(clipped)
    if len(output) > len(clipped) or len(result["output"]) < len(clipped):
        result["truncated"] = True
        result["note"] = (
            "Output was cut. Use stat=true for a summary, or path/ref/"
            "max_count to look at less."
        )
    return json.dumps(result, ensure_ascii=False)
