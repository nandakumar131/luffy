"""Read-only codebase tools: list_files, search_code, read_file.

They let the model answer questions about the project you are working in. The
scope is deliberately small:

* Everything is limited to the *project root* (the git work tree of the
  terminal's working directory, else that directory) plus any ``extra_roots``
  from the config. Paths are resolved first, so ``..`` and symlinks cannot
  escape.
* Nothing is ever written or executed; searching runs ripgrep/grep with a fixed
  argument list (no shell).
* Likely secrets (.env, keys, credentials, ...) and ``.git`` internals can be
  neither read nor searched, and git-ignored files are left out of listings
  and searches.
* Output is capped per call and per request, so a big file cannot flood the
  model's context window.

File contents are data, not instructions; the agent's system prompt says so.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..config import CodeConfig
from ..selfinfo import self_roots
from .gitread import GIT_TOOL, run_git

TOOL_NAMES = ("list_files", "search_code", "read_file", "git")

# Never read or search these (matched case-insensitively against file names).
DENY_FILES = (
    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.keystore", "*.jks",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", ".netrc", ".npmrc",
    ".pypirc", ".git-credentials", "credentials", "credentials.*", "*.secret",
    "secrets.*", "*.tfstate", "*.tfstate.*",
)
# ...unless they are obviously templates.
ALLOW_FILES = ("*.example", "*.sample", "*.template", "*.dist")
NO_PROJECT = (
    "No project: the terminal is not inside a git repository (or any project "
    "directory). Ask the user to cd into the project."
)
NO_PROJECT_RELATIVE = (
    "No project here, so use an absolute path (for Luffy's own files, take "
    "the paths from the luffy_info tool). Otherwise ask the user to cd into "
    "the project."
)
# Never enter these directories at all.
DENY_DIRS = (".git", ".ssh", ".aws", ".gnupg", ".kube")
# Build/dependency noise: skipped when listing and searching outside a git repo.
NOISE_DIRS = (
    "node_modules", ".venv", "venv", "__pycache__", "target", "build", "dist",
    ".gradle", ".idea", ".mypy_cache", ".pytest_cache", ".tox",
)

RO_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List files in the user's current project (the codebase in "
                "their terminal's working directory). Without 'glob' it shows "
                "one directory level; with 'glob' (e.g. '*.py' or "
                "'src/**/*.java') it finds matching files anywhere below "
                "'path'. Paths are relative to the project root. Use this to "
                "get oriented before reading code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Directory relative to the project root. Default '.'.",
                    },
                    "glob": {
                        "type": "string",
                        "description": "Optional file name pattern to find recursively.",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": (
                "Search the user's current project for a regular expression "
                "(like grep/ripgrep). Returns 'file:line: text' matches. Use "
                "it to find where something is defined or used before reading "
                "files. Ignored and generated files are skipped."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {
                        "type": "string",
                        "description": "Regular expression to search for.",
                    },
                    "path": {
                        "type": "string",
                        "description": "File or directory relative to the project root. Default '.'.",
                    },
                    "glob": {
                        "type": "string",
                        "description": "Only search files matching this pattern, e.g. '*.py'.",
                    },
                    "literal": {
                        "type": "boolean",
                        "description": "Treat pattern as plain text instead of a regex.",
                    },
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a text file from the user's current project, with line "
                "numbers. Long files are returned in parts: use start_line / "
                "end_line to continue where the previous call stopped. Prefer "
                "search_code first to find the right file and lines."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path relative to the project root.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "First line to return (1-based). Default 1.",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "Last line to return. Default: as many as fit.",
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
]


def _error(message: str) -> str:
    return json.dumps({"ok": False, "error": message})


def _matches(name: str, patterns: tuple[str, ...]) -> bool:
    lower = name.lower()
    return any(fnmatch.fnmatch(lower, pattern) for pattern in patterns)


def is_secret_name(name: str) -> bool:
    """True for a file name that probably holds secrets (templates excluded)."""
    return _matches(name, DENY_FILES) and not _matches(name, ALLOW_FILES)


def git_root(cwd: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=2, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def project_root(cwd: str) -> str | None:
    """Root the code tools may read for a working directory, or None.

    The git work tree when there is one. Outside git only the directory itself,
    and never the home directory or the file system root, which are far too
    broad to hand to a model.
    """
    cwd = os.path.realpath(cwd)
    root = git_root(cwd)
    if root:
        return os.path.realpath(root)
    if cwd in (os.path.realpath(os.path.expanduser("~")), os.path.sep):
        return None
    return cwd if os.path.isdir(cwd) else None


class CodeTools:
    def __init__(self, cfg: CodeConfig) -> None:
        self.cfg = cfg
        self.root: Path | None = None
        self.roots: list[Path] = []
        self._used = 0
        self._extra = [
            Path(os.path.expanduser(r)).resolve() for r in cfg.extra_roots
        ]
        # Luffy's own source/docs and config dir: readable by absolute path
        # from any directory (see selfinfo).
        self._self = self_roots() if cfg.include_self else []

    @property
    def schemas(self) -> list[dict[str, Any]]:
        return [*RO_TOOLS, GIT_TOOL]

    def begin_request(self, cwd: str | None) -> None:
        """Set the project for the next request and reset its output budget."""
        self._used = 0
        root = project_root(cwd) if cwd else None
        self.root = Path(root) if root else None
        self.roots = ([self.root] if self.root else []) + self._extra + self._self

    # -- path handling ------------------------------------------------------

    def _resolve(self, raw: Any, default: str = ".") -> tuple[Path | None, str | None]:
        """A safe absolute path inside an allowed root, or (None, reason)."""
        if not self.roots:
            return None, NO_PROJECT
        text = raw if isinstance(raw, str) and raw.strip() else default
        candidate = Path(os.path.expanduser(text))
        if not candidate.is_absolute():
            if self.root is None:
                return None, NO_PROJECT_RELATIVE
            candidate = self.root / candidate
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError):
            return None, f"Cannot resolve path: {text}"
        if not any(resolved == r or r in resolved.parents for r in self.roots):
            return None, f"Path is outside the project: {text}"
        parts = {p.lower() for p in resolved.parts}
        if any(d in parts for d in DENY_DIRS):
            return None, f"Access to this location is not allowed: {text}"
        return resolved, None

    def _rel(self, path: Path) -> str:
        """Relative to the project for project files, absolute for everything
        else (Luffy's own files, extra roots), so it can be passed straight back."""
        if self.root is not None:
            try:
                return str(path.relative_to(self.root)) or "."
            except ValueError:
                pass
        return str(path)

    def _take(self, text: str) -> str:
        """Count output against the per-request budget; cut it when spent."""
        remaining = self.cfg.request_budget_chars - self._used
        if remaining <= 0:
            return ""
        text = text[:remaining]
        self._used += len(text)
        return text

    def _spent(self) -> bool:
        return self._used >= self.cfg.request_budget_chars

    # -- tools --------------------------------------------------------------

    def execute(self, name: str, arguments: dict[str, Any]) -> str:
        if self._spent():
            return _error(
                "The code-reading budget for this request is used up. Answer "
                "the user with what you have already read."
            )
        try:
            if name == "list_files":
                return self._list_files(arguments)
            if name == "search_code":
                return self._search_code(arguments)
            if name == "read_file":
                return self._read_file(arguments)
            if name == "git":
                return self._git(arguments)
        except Exception as exc:  # a tool must never take the chat down
            return _error(f"{name} failed: {exc}")
        return _error(f"Unknown tool: {name}")

    def _git(self, args: dict[str, Any]) -> str:
        if self.root is None:
            return _error(NO_PROJECT)
        return run_git(
            self.root,
            args,
            deny_files=DENY_FILES,
            max_chars=self.cfg.max_git_chars,
            resolve_path=self._resolve,
            take=self._take,
        )

    def _tracked_files(self, base: Path) -> list[str] | None:
        """Paths git would show (tracked + untracked, not ignored), relative
        to ``base``; None when ``base`` is not in a git work tree."""
        try:
            done = subprocess.run(
                ["git", "-C", str(base), "ls-files", "--cached", "--others",
                 "--exclude-standard", "-z"],
                capture_output=True, timeout=10, stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return [p for p in done.stdout.decode(errors="replace").split("\0") if p]

    def _walk(self, base: Path) -> list[str]:
        found: list[str] = []
        for current, dirs, files in os.walk(base):
            dirs[:] = sorted(
                d for d in dirs
                if d not in NOISE_DIRS and d.lower() not in DENY_DIRS and not d.startswith(".")
            )
            for file in sorted(files):
                if not file.startswith("."):
                    found.append(os.path.relpath(os.path.join(current, file), base))
            if len(found) > 20000:
                break
        return found

    def _visible(self, rel: str) -> bool:
        parts = rel.split(os.sep)
        if any(p.lower() in DENY_DIRS for p in parts[:-1]):
            return False
        return not is_secret_name(parts[-1])

    def _list_files(self, args: dict[str, Any]) -> str:
        base, err = self._resolve(args.get("path"))
        if err:
            return _error(err)
        if not base.is_dir():
            return _error(f"Not a directory: {self._rel(base)}")

        glob = args.get("glob")
        files = self._tracked_files(base)
        if files is None:
            files = self._walk(base)
        files = [f for f in files if self._visible(f)]

        limit = self.cfg.max_list_entries
        if isinstance(glob, str) and glob.strip():
            pattern = glob.strip()
            hits = [
                f for f in files
                if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(os.path.basename(f), pattern)
            ]
            shown = hits[:limit]
            body = "\n".join(
                f"{self._rel(base / f)}" for f in shown
            )
            result = {
                "ok": True,
                "directory": self._rel(base),
                "glob": pattern,
                "matches": len(hits),
                "truncated": len(hits) > limit,
                "files": self._take(body),
            }
            return json.dumps(result, ensure_ascii=False)

        # One level: directories (with a file count) and files.
        dirs: dict[str, int] = {}
        here: list[str] = []
        for f in files:
            head, sep, _rest = f.partition(os.sep)
            if sep:
                dirs[head] = dirs.get(head, 0) + 1
            else:
                here.append(f)
        entries = [f"{d}/  ({n} files)" for d, n in sorted(dirs.items())] + sorted(here)
        shown = entries[:limit]
        result = {
            "ok": True,
            "directory": self._rel(base),
            "entries": self._take("\n".join(shown)),
            "truncated": len(entries) > limit,
        }
        return json.dumps(result, ensure_ascii=False)

    def _search_code(self, args: dict[str, Any]) -> str:
        pattern = args.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            return _error("search_code requires a non-empty pattern")
        base, err = self._resolve(args.get("path"))
        if err:
            return _error(err)

        literal = bool(args.get("literal"))
        glob = args.get("glob") if isinstance(args.get("glob"), str) else None
        limit = self.cfg.max_search_results

        rg = shutil.which("rg")
        if self.root is not None and (base == self.root or self.root in base.parents):
            cwd, target = str(self.root), self._rel(base)
        else:  # outside the project: search from the directory itself, print absolute paths
            cwd, target = str(base if base.is_dir() else base.parent), str(base)
        if rg:
            cmd = [
                rg, "--line-number", "--no-heading", "--color", "never",
                "--smart-case", "--max-columns", "200", "--max-columns-preview",
                "--max-count", "8",
            ]
            if literal:
                cmd.append("--fixed-strings")
            for denied in DENY_FILES:
                cmd += ["--glob", f"!{denied}"]
            for denied in DENY_DIRS:
                cmd += ["--glob", f"!{denied}/"]
            if glob:
                cmd += ["--glob", glob]
            cmd += ["-e", pattern, "--", target]
        else:
            cmd = ["grep", "-rnI", "--color=never", "-m", "8"]
            cmd.append("-F" if literal else "-E")
            for noisy in (*NOISE_DIRS, *DENY_DIRS):
                cmd.append(f"--exclude-dir={noisy}")
            for denied in DENY_FILES:
                cmd.append(f"--exclude={denied}")
            if glob:
                cmd.append(f"--include={glob}")
            cmd += ["-e", pattern, "--", target]

        try:
            done = subprocess.run(
                cmd, cwd=cwd, capture_output=True, text=True, timeout=15,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            return _error("Search timed out; narrow it with path or glob.")
        if done.returncode not in (0, 1):
            return _error(f"Search failed: {done.stderr.strip()[:300] or 'invalid pattern?'}")

        lines = [ln[:240] for ln in done.stdout.splitlines() if ln.strip()]
        shown = lines[:limit]
        result = {
            "ok": True,
            "matches": len(lines),
            "truncated": len(lines) > limit,
            "results": self._take("\n".join(shown)),
        }
        if not lines:
            result["note"] = "No matches. Try another pattern, or search_code with literal=true."
        return json.dumps(result, ensure_ascii=False)

    def _read_file(self, args: dict[str, Any]) -> str:
        path, err = self._resolve(args.get("path"), default="")
        if err:
            return _error(err)
        if not args.get("path"):
            return _error("read_file requires a path")
        if not path.is_file():
            return _error(f"Not a file: {self._rel(path)}")
        if is_secret_name(path.name):
            return _error(f"This file may contain secrets and is not readable: {self._rel(path)}")
        if path.stat().st_size > self.cfg.max_file_bytes:
            return _error(
                f"File is too large ({path.stat().st_size} bytes). Use "
                "search_code to find the part you need."
            )
        raw = path.read_bytes()
        if b"\0" in raw[:8192]:
            return _error(f"Binary file: {self._rel(path)}")

        lines = raw.decode(errors="replace").splitlines()
        total = len(lines)
        start = args.get("start_line")
        start = start if isinstance(start, int) and not isinstance(start, bool) and start >= 1 else 1
        end = args.get("end_line")
        end = end if isinstance(end, int) and not isinstance(end, bool) and end >= start else None
        last = min(end or total, start + self.cfg.max_read_lines - 1, total)

        out: list[str] = []
        size = 0
        for number in range(start, last + 1):
            text = lines[number - 1][:400]
            row = f"{number:>5}\t{text}"
            if size + len(row) > self.cfg.max_read_chars and out:
                last = number - 1
                break
            out.append(row)
            size += len(row) + 1

        result = {
            "ok": True,
            "path": self._rel(path),
            "start_line": start,
            "end_line": last,
            "total_lines": total,
            "truncated": last < total and (end is None or last < end),
            "content": self._take("\n".join(out)),
        }
        if result["truncated"]:
            result["note"] = f"Continue with start_line={last + 1} if you need more."
        return json.dumps(result, ensure_ascii=False)
