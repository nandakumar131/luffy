"""Conversation memory tied to a terminal session.

Alt-Enter asks (``luffy -p ... --session KEY``) and the interactive chat share
one conversation per session key (the shell uses the tmux session name), so a
follow-up like "and how is it different from paxos?" works. History lives on
disk, so nothing depends on a long-running process.

Only plain user/assistant text is stored (no tool calls, tool results or
thinking), trimmed to the most recent turns, and a session idle for too long
starts fresh. A lock file serialises concurrent asks so no turn is lost.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import SessionConfig

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_key(key: str) -> str:
    """A filesystem-safe version of a session key ('' if nothing usable)."""
    return _SAFE.sub("_", key).strip("._")[:80]


class SessionStore:
    def __init__(self, cfg: SessionConfig, key: str) -> None:
        self.cfg = cfg
        self.key = safe_key(key)
        self.dir = Path(cfg.dir).expanduser()
        self.path = self.dir / f"{self.key}.json"
        self.lock_path = self.dir / f"{self.key}.lock"

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the session's lock (queues behind another running ask)."""
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.lock_path, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def load(self, now: float | None = None) -> list[dict[str, Any]]:
        """Saved messages, or [] when missing, unreadable or idle too long."""
        now = time.time() if now is None else now
        try:
            if now - self.path.stat().st_mtime > self.cfg.idle_seconds:
                return []
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        return [
            {"role": m["role"], "content": m["content"]}
            for m in data
            if isinstance(m, dict)
            and m.get("role") in ("user", "assistant")
            and isinstance(m.get("content"), str)
        ]

    def save(self, messages: list[dict[str, Any]]) -> None:
        """Store the conversation (system messages excluded), trimmed."""
        plain = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m.get("role") in ("user", "assistant")
            and m.get("content")
            and not m.get("tool_calls")
        ]
        plain = plain[-self.cfg.max_messages:]
        # Drop the oldest turns while over the size budget, but never the
        # latest exchange.
        while len(plain) > 2 and sum(len(m["content"]) for m in plain) > self.cfg.max_chars:
            plain.pop(0)
        # Start on a user message so the history always reads user/assistant.
        while plain and plain[0]["role"] != "user":
            plain.pop(0)

        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(plain))
        os.replace(tmp, self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def prune_old(self, now: float | None = None) -> None:
        """Delete session files nobody has used for ``keep_days``."""
        now = time.time() if now is None else now
        limit = self.cfg.keep_days * 86400
        for file in self.dir.glob("*.json"):
            try:
                if now - file.stat().st_mtime > limit:
                    file.unlink()
                    file.with_suffix(".lock").unlink(missing_ok=True)
            except OSError:
                continue
