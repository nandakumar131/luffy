"""What Luffy currently holds for a terminal session, and how to clear it.

Three things belong to a session (the tmux session name, or the tty outside
tmux):

* the *terminal context*: one small state file per pane, rewritten by the
  shell before every prompt (directory, last command, exit status, pane);
* the *conversation memory*: the recent questions and answers, kept on disk
  so a follow-up works from any pane of the session;
* the saved *answers* shown by Alt-a.

``collect`` gathers the facts for ``luffy --context``, ``/context`` and
``luffy --doctor``; ``clear_context`` empties the first two.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .config import Settings
from .context import parse_state, state_path
from .session import SessionStore, safe_key

CLEAR_HINT = "lreset (zsh) · /clear (chat) · luffy --clear"


def current_session() -> str | None:
    """The session key the shell exported, or None outside the dotfiles shell."""
    return safe_key(os.environ.get("LUFFY_SESSION", "")) or None


def _answers_root() -> Path:
    return Path(
        os.environ.get("LUFFY_ANSWERS_DIR") or "~/.local/share/luffy/answers"
    ).expanduser()


def _tilde(path: Path | str) -> str:
    text, home = str(path), str(Path.home())
    return "~" + text[len(home):] if text.startswith(home) else text


def split_context_name(name: str) -> tuple[str, str | None]:
    """'context.my.proj.12' -> ('my.proj', '12'); 'context.ttys010' -> ('ttys010', None)."""
    rest = name[len("context."):] if name.startswith("context.") else ""
    head, sep, tail = rest.rpartition(".")
    if sep and head and tail.isdigit():
        return head, tail
    return rest, None


def ago(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    if seconds < 90:
        return f"{seconds}s"
    if seconds < 5400:
        return f"{seconds // 60} min"
    if seconds < 172800:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} d"


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.1f} KB"


def _memory(settings: Settings, key: str, now: float) -> dict[str, Any]:
    store = SessionStore(settings.session, key)
    info: dict[str, Any] = {"path": store.path, "exists": store.path.exists()}
    if not info["exists"]:
        return info
    try:
        messages = json.loads(store.path.read_text())
        stat = store.path.stat()
    except (OSError, ValueError):
        info["exists"] = False
        return info
    users = [m["content"] for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    age = now - stat.st_mtime
    info.update(
        chars=sum(len(str(m.get("content") or "")) for m in messages if isinstance(m, dict)),
        messages=len(messages),
        size=stat.st_size,
        age=age,
        expires_in=settings.session.idle_seconds - age,
        last_question=" ".join(users[-1].split())[:70] if users else "",
    )
    return info


def _k(tokens: int) -> str:
    return f"{tokens / 1000:.1f}K" if tokens >= 1000 else str(tokens)


def fixed_tokens(settings: Settings) -> int | None:
    """Estimate of what every ask starts with: the instructions and the tool list
    (about four characters per token). None if it cannot be worked out."""
    try:
        from ollama import Client

        from .agent import SYSTEM_PROMPT
        from .tools.registry import ToolRegistry

        registry = ToolRegistry(settings, Client(host=settings.ollama_host))
        return (len(SYSTEM_PROMPT) + len(json.dumps(registry.schemas))) // 4
    except Exception:
        return None


def _tokens(settings: Settings, key: str | None, memory: dict[str, Any] | None) -> dict[str, Any]:
    """The context window, what the next ask starts with, and what Ollama measured."""
    info: dict[str, Any] = {
        "window": settings.context_length,
        "model": settings.chat_model,
        "fixed": fixed_tokens(settings),
        "conversation": None,
        "usage": None,
    }
    if memory and memory.get("exists"):
        # An expired conversation is not re-sent: the next ask starts fresh.
        info["conversation"] = 0 if memory["expires_in"] <= 0 else memory.get("chars", 0) // 4
    if key and settings.session.enabled:
        info["usage"] = SessionStore(settings.session, key).load_usage()
    return info


def collect(settings: Settings, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    key = current_session()
    data: dict[str, Any] = {"session": key, "tmux_pane": os.environ.get("TMUX_PANE")}

    # This pane's terminal context.
    path = state_path(settings.context)
    ctx: dict[str, Any] = {"path": path, "exists": path.exists(), "enabled": settings.context.enabled}
    if ctx["exists"]:
        state = parse_state(path)
        try:
            ctx["age"] = now - path.stat().st_mtime
        except OSError:
            ctx["age"] = 0
        ctx["state"] = state
        ctx["stale"] = ctx["age"] > settings.context.max_age
    data["context"] = ctx

    # Conversation memory and saved answers for this session.
    if key and settings.session.enabled:
        data["memory"] = _memory(settings, key, now)
    data["tokens"] = _tokens(settings, key, data.get("memory"))
    answers = _answers_root() / key if key else None
    if answers is not None:
        files = sorted(answers.glob("*.md"), key=lambda p: p.stat().st_mtime) if answers.is_dir() else []
        data["answers"] = {
            "dir": answers,
            "count": len(files),
            "latest_age": (now - files[-1].stat().st_mtime) if files else None,
        }

    # Everything on this machine.
    # Active = written recently enough that Luffy still uses it; the rest is
    # leftovers of closed panes, pruned after a day (see prune_context).
    active: dict[str, int] = {}
    stale = 0
    cdir = path.parent
    if cdir.is_dir():
        for file in cdir.glob("context*"):
            if not file.is_file() or file.name.endswith(".tmp"):
                continue
            try:
                fresh = now - file.stat().st_mtime <= settings.context.max_age
            except OSError:
                continue
            if fresh:
                name, _pane = split_context_name(file.name)
                active[name or "(default)"] = active.get(name or "(default)", 0) + 1
            else:
                stale += 1
    sdir = Path(settings.session.dir).expanduser()
    data["everywhere"] = {
        "active_panes": sum(active.values()),
        "sessions": dict(sorted(active.items())),
        "stale_files": stale,
        "conversations": len(list(sdir.glob("*.json"))) if sdir.is_dir() else 0,
    }
    return data


def format_text(data: dict[str, Any]) -> list[str]:
    """Human-readable lines for ``--context`` and ``/context`` (also used by --doctor)."""
    lines: list[str] = []
    key = data["session"]
    pane = f"tmux pane {data['tmux_pane']}" if data.get("tmux_pane") else "not in tmux"
    if key:
        lines.append(f"session        {key}  ({pane})")
    else:
        lines.append("session        none: this shell has no Luffy session (pass --session KEY, "
                     "or run it from a shell with the dotfiles integration)")

    ctx = data["context"]
    if not ctx["enabled"]:
        lines.append("terminal ctx   disabled ([context] enabled = false)")
    elif not ctx["exists"]:
        lines.append(f"terminal ctx   {_tilde(ctx['path'])}  (no file yet: written before the next prompt)")
    else:
        stale = "  STALE: ignored by Luffy" if ctx["stale"] else ""
        lines.append(f"terminal ctx   {_tilde(ctx['path'])}  (written {ago(ctx['age'])} ago{stale})")
        st = ctx["state"]
        if st.get("cwd"):
            lines.append(f"               directory     {_tilde(st['cwd'])}")
        if st.get("cmd"):
            extra = f"exit {st.get('status', '?')}, {st.get('duration', '?')}s"
            lines.append(f"               last command  {st['cmd'][:80]}  ({extra})")
        if st.get("pane"):
            sock = f", tmux socket {st['tmux']}" if st.get("tmux") else ""
            lines.append(f"               pane          {st['pane']}{sock}")

    mem = data.get("memory")
    if mem is not None:
        if not mem["exists"]:
            lines.append("conversation   none saved for this session")
        else:
            expiry = (f"expires in {ago(mem['expires_in'])} of idle" if mem["expires_in"] > 0
                      else "expired: the next ask starts fresh")
            lines.append(f"conversation   {_tilde(mem['path'])}")
            lines.append(f"               {mem['messages']} messages · {_size(mem['size'])} · "
                         f"last used {ago(mem['age'])} ago · {expiry}")
            if mem["last_question"]:
                lines.append(f"               last question: {mem['last_question']}")

    tok = data.get("tokens")
    if tok:
        lines.append(f"tokens         context window {tok['window']:,} per ask ({tok['model']}); every ask "
                     "resends the instructions, the saved conversation and tool results")
        start = [f"{_k(tok['fixed'])} instructions and tools"] if tok["fixed"] else []
        if tok["conversation"] is not None:
            start.append(f"{_k(tok['conversation'])} conversation")
        if start:
            total = (tok["fixed"] or 0) + (tok["conversation"] or 0)
            lines.append(f"               next ask starts at about {_k(total)} "
                         f"({total * 100 // tok['window']}% of the window): {' + '.join(start)}  [estimate]")
        use = tok["usage"]
        if use and use.get("last"):
            last = use["last"]
            pct = last["peak"] * 100 // max(last["window"], 1)
            rounds = f"{last['rounds']} model call{'s' if last['rounds'] != 1 else ''}"
            lines.append(f"               last ask      {last['read']:,} read + {last['written']:,} written "
                         f"over {rounds} · fullest call {last['peak']:,} tokens = {pct}% of the "
                         f"{last['window']:,} window · {ago(max(0, time.time() - last['time']))} ago  [measured]")
            lines.append(f"               this session  {use['asks']} ask{'s' if use['asks'] != 1 else ''} · "
                         f"{use['tokens_read']:,} tokens read · {use['tokens_written']:,} written · "
                         f"fullest call ever {use['peak_ever']:,}  (text re-read in later rounds counts again)")
        elif data.get("session"):
            lines.append("               no measurements yet: they are recorded from the next ask in this session")

    ans = data.get("answers")
    if ans is not None:
        if ans["count"]:
            lines.append(f"answers        {_tilde(ans['dir'])}  ({ans['count']} saved, latest {ago(ans['latest_age'])} ago)")
        else:
            lines.append("answers        none saved for this session")

    ev = data["everywhere"]
    spread = ", ".join(f"{name}: {n} pane{'s' if n != 1 else ''}" for name, n in list(ev["sessions"].items())[:8])
    more = "" if len(ev["sessions"]) <= 8 else f", +{len(ev['sessions']) - 8} more"
    active = (f"{ev['active_panes']} active pane{'s' if ev['active_panes'] != 1 else ''} in "
              f"{len(ev['sessions'])} session{'s' if len(ev['sessions']) != 1 else ''}"
              f" ({spread}{more})") if ev["sessions"] else "no active panes"
    lines.append(f"on this machine  {active} · {ev['stale_files']} stale context files "
                 f"· {ev['conversations']} saved conversations")
    lines.append(f"clear          {CLEAR_HINT}")
    return lines


def clear_context(settings: Settings, key: str | None) -> dict[str, Any]:
    """Forget this session's conversation and this pane's terminal snapshot.

    The snapshot is rewritten by the shell after the next command you run, so
    until then Luffy sees no "last command" or screen. Saved answers (Alt-a)
    are left alone.
    """
    result: dict[str, Any] = {"session": key, "messages": 0, "context_path": None, "context_removed": False}
    if key and settings.session.enabled:
        store = SessionStore(settings.session, key)
        try:
            result["messages"] = len(json.loads(store.path.read_text()))
        except (OSError, ValueError):
            pass
        store.clear()
    path = state_path(settings.context)
    result["context_path"] = path
    try:
        path.unlink()
        result["context_removed"] = True
    except FileNotFoundError:
        pass
    except OSError:
        pass
    return result


PRUNE_AFTER = 86400  # seconds: a context file untouched this long belongs to a closed pane


def prune_context(settings: Settings, now: float | None = None) -> int:
    """Delete terminal-context files nobody has written for a day; returns how many.

    Luffy ignores files older than ``[context] max_age`` anyway. Without this,
    every pane that ever existed (tools such as Morpheus create and destroy
    tmux sessions constantly) would leave a file behind for good.
    """
    now = time.time() if now is None else now
    cdir = state_path(settings.context).parent
    removed = 0
    if not cdir.is_dir():
        return 0
    for file in cdir.glob("context*"):
        try:
            if file.is_file() and now - file.stat().st_mtime > PRUNE_AFTER:
                file.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def format_clear(result: dict[str, Any]) -> str:
    parts = []
    if result["session"]:
        n = result["messages"]
        parts.append(f"conversation cleared ({n} message{'s' if n != 1 else ''}) for session {result['session']}")
    else:
        parts.append("conversation cleared (this chat only: no saved session)")
    if result["context_removed"]:
        parts.append(f"terminal context removed ({_tilde(result['context_path'])}); "
                     "it returns after your next command")
    else:
        parts.append("no terminal context file to remove")
    return "\n".join(parts)
