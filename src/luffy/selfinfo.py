"""Luffy's knowledge of itself: where its source, docs and config live, and the
facts of the running instance (models, enabled tools, paths).

This is what lets Luffy answer "how do I configure X?" or "how does Y work?"
about itself: the ``luffy_info`` tool returns the facts, and the code tools may
read the directories returned by :func:`self_roots` (read-only, like any other
code the user asks about).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import DEFAULT_CONFIG_PATH, Settings


def _is_checkout(path: Path) -> bool:
    return (path / "pyproject.toml").is_file() and (path / "src" / "luffy").is_dir()


def _managed_clone() -> Path:
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data) / "luffy" / "src"


def luffy_home() -> Path | None:
    """The checkout holding Luffy's README, annotated example config and source.

    An editable install points at the developer's checkout; the installer's
    managed clone is the fallback. None when neither exists (a bare wheel).
    """
    editable = Path(__file__).resolve().parents[2]
    if _is_checkout(editable):
        return editable
    managed = _managed_clone()
    if _is_checkout(managed):
        return managed.resolve()
    return None


def install_mode(home: Path | None) -> str:
    if home is None:
        return "package only (no source checkout found)"
    if home == _managed_clone().resolve():
        return "managed clone (updated with install.sh --update)"
    return "editable checkout (code changes apply on the next run)"


def self_roots() -> list[Path]:
    """Directories the code tools may read to answer questions about Luffy:
    its source and docs, and the directory of the user's config file."""
    roots: list[Path] = []
    home = luffy_home()
    if home is not None:
        roots.append(home)
    config_dir = DEFAULT_CONFIG_PATH.parent
    if config_dir.is_dir():
        roots.append(config_dir.resolve())
    return roots


def describe(settings: Settings, tool_names: list[str]) -> dict[str, Any]:
    """Facts about this Luffy instance, as returned by the ``luffy_info`` tool."""
    home = luffy_home()
    config_path = DEFAULT_CONFIG_PATH

    docs: dict[str, str] = {}
    if home is not None:
        for key, rel in (
            ("readme", "README.md"),
            ("annotated_example_config", "config/luffy.toml"),
            ("source", "src/luffy"),
            ("config_parsing_and_defaults", "src/luffy/config.py"),
            ("system_prompt_and_agent_loop", "src/luffy/agent.py"),
        ):
            if (home / rel).exists():
                docs[key] = str(home / rel)

    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "install": {"mode": install_mode(home), "home": str(home) if home else None},
        "config_file": {"path": str(config_path), "exists": config_path.exists()},
        "docs": docs,
        "models": {
            "chat": settings.chat_model,
            "fast": settings.fast_model or "(none: uses the chat model)",
            "embedding": settings.embedding_model,
            "ollama_host": settings.ollama_host,
            "context_length": settings.context_length,
            "keep_alive": settings.keep_alive,
        },
        "tools_offered_to_the_model": tool_names,
        "scripts": [
            {
                "name": s.name,
                "enabled": s.enabled,
                "command": " ".join(s.command),
                "arguments": [a.name for a in s.arguments],
            }
            for s in settings.scripts
        ],
        "notes": {
            "enabled": settings.notes.enabled,
            "paths": list(settings.notes.paths),
            "index": settings.notes.index_path,
            "write": settings.notes.write,
            "write_dir": settings.notes.write_dir or "<first notes path>/luffy",
        },
        "manual_tool": {
            "enabled": settings.manual.enabled,
            "help_fallback": settings.manual.help_fallback,
        },
        "code_tools": {
            "enabled": settings.code.enabled,
            "include_self": settings.code.include_self,
            "extra_roots": list(settings.code.extra_roots),
        },
        "sessions": {
            "enabled": settings.session.enabled,
            "dir": settings.session.dir,
            "idle_seconds": settings.session.idle_seconds,
        },
        "other_paths": {
            "answers": "~/.local/share/luffy/answers/<session>/",
            "terminal_context": settings.context.file,
        },
        "max_tool_rounds": settings.max_tool_rounds,
    }
