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
        # Token counts Ollama reported, kept beside the conversation. Not ".json",
        # so nothing that lists conversations mistakes it for one.
        self.usage_path = self.dir / f"{self.key}.usage"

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
        for path in (self.path, self.usage_path):
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def load_usage(self) -> dict[str, Any] | None:
        try:
            data = json.loads(self.usage_path.read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def record_usage(self, rounds: list[tuple[int, int]], window: int, model: str,
                     now: float | None = None) -> None:
        """Add one finished ask. ``rounds`` is (prompt tokens, answer tokens) for each
        model call the ask made (a tool call means another round); the prompt count
        is the whole prompt, so it includes text re-read from the previous round."""
        if not rounds:
            return
        data = self.load_usage() or {}
        read = sum(p for p, _ in rounds)
        written = sum(c for _, c in rounds)
        peak = max(p + c for p, c in rounds)
        data["asks"] = int(data.get("asks", 0)) + 1
        data["tokens_read"] = int(data.get("tokens_read", 0)) + read
        data["tokens_written"] = int(data.get("tokens_written", 0)) + written
        data["peak_ever"] = max(int(data.get("peak_ever", 0)), peak)
        data["last"] = {
            "time": time.time() if now is None else now,
            "rounds": len(rounds),
            "read": read,
            "written": written,
            "peak": peak,
            "window": window,
            "model": model,
        }
        tmp = self.usage_path.with_suffix(".usage.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, self.usage_path)

    def prune_old(self, now: float | None = None) -> None:
        """Delete session files nobody has used for ``keep_days``."""
        now = time.time() if now is None else now
        limit = self.cfg.keep_days * 86400
        for file in [*self.dir.glob("*.json"), *self.dir.glob("*.usage")]:
            try:
                if now - file.stat().st_mtime > limit:
                    file.unlink()
                    file.with_suffix(".lock").unlink(missing_ok=True)
            except OSError:
                continue
