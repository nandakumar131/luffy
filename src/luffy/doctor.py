"""``luffy --doctor``: is this installation healthy, and if not, why?

Every check prints one line (ok / warn / FAIL) with enough detail to act on.
The exit status is 1 when anything FAILed, so it also works in scripts.
"""

from __future__ import annotations

import os
import shutil
import sys
import tomllib
from pathlib import Path

from . import __version__, overview, selfinfo
from .config import DEFAULT_CONFIG_PATH, KNOWN_SECTIONS, Settings, load_settings

OK, WARN, FAIL = "ok", "warn", "FAIL"


class _Report:
    def __init__(self) -> None:
        color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
        self._paint = {
            OK: ("\033[32m✔\033[0m" if color else "ok  "),
            WARN: ("\033[33m!\033[0m" if color else "warn"),
            FAIL: ("\033[31m✘\033[0m" if color else "FAIL"),
        }
        self._dim = ("\033[2m", "\033[0m") if color else ("", "")
        self._bold = ("\033[1m", "\033[0m") if color else ("", "")
        self.counts = {OK: 0, WARN: 0, FAIL: 0}

    def section(self, title: str) -> None:
        print(f"\n{self._bold[0]}{title}{self._bold[1]}")

    def line(self, level: str, name: str, detail: str = "") -> None:
        self.counts[level] += 1
        tail = f"  {self._dim[0]}{detail}{self._dim[1]}" if detail else ""
        print(f"  {self._paint[level]} {name}{tail}")


def _expand(path: str) -> Path:
    return Path(os.path.expanduser(path))


def _model_present(model: str, installed: set[str]) -> bool:
    if not model:
        return False
    return model in installed or (":" not in model and f"{model}:latest" in installed)


def _command_problem(command: tuple[str, ...]) -> str | None:
    """Why a script's command cannot run, or None when it looks fine."""
    if not command:
        return "no command configured"
    first = os.path.expandvars(os.path.expanduser(command[0]))
    if "/" in first:
        if not os.path.exists(first):
            return f"{first} does not exist"
        if not os.access(first, os.X_OK):
            return f"{first} is not executable"
        return None
    return None if shutil.which(first) else f"'{first}' is not on PATH"


def _check_install(r: _Report) -> None:
    r.section("Install")
    home = selfinfo.luffy_home()
    r.line(OK, f"luffy {__version__}", selfinfo.install_mode(home))
    on_path = shutil.which("luffy")
    if on_path:
        r.line(OK, "luffy on PATH", on_path)
    else:
        r.line(WARN, "luffy is not on PATH", "add ~/.local/bin to PATH, or re-run install.sh")
    if home is None:
        r.line(WARN, "no source checkout found", "Luffy cannot answer questions about itself")


def _check_config(r: _Report) -> Settings | None:
    r.section("Config")
    path = DEFAULT_CONFIG_PATH
    if not path.exists():
        r.line(WARN, str(path), "not found: using built-in defaults (install.sh creates a starter file)")
        return load_settings(path)
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        r.line(FAIL, str(path), f"not valid TOML: {exc}")
        return None
    try:
        settings = load_settings(path)
    except (ValueError, TypeError) as exc:
        r.line(FAIL, str(path), str(exc))
        return None
    r.line(OK, str(path), "valid")
    for name in raw:
        if name not in KNOWN_SECTIONS:
            r.line(WARN, f"unknown section [{name}]", f"ignored; known: {', '.join(KNOWN_SECTIONS)}")
    return settings


def _check_ollama(r: _Report, settings: Settings) -> None:
    from ollama import Client

    r.section("Ollama")
    try:
        installed = {m.model for m in Client(host=settings.ollama_host, timeout=3).list().models if m.model}
    except Exception as exc:
        text = str(exc)
        reason = "connection failed" if "connect" in text.lower() else (text.splitlines()[0][:100] if text else type(exc).__name__)
        r.line(FAIL, f"cannot reach {settings.ollama_host}", f"{reason}: start it with 'ollama serve'")
        return
    r.line(OK, f"reachable at {settings.ollama_host}", f"{len(installed)} models installed")

    if _model_present(settings.chat_model, installed):
        r.line(OK, f"chat model {settings.chat_model}")
    else:
        r.line(FAIL, f"chat model {settings.chat_model} is not installed", f"ollama pull {settings.chat_model}")

    if _model_present(settings.embedding_model, installed):
        r.line(OK, f"embedding model {settings.embedding_model}")
    else:
        level = FAIL if settings.notes.enabled else WARN
        needed = "notes search needs it" if settings.notes.enabled else "only needed for notes search"
        r.line(level, f"embedding model {settings.embedding_model} is not installed",
               f"ollama pull {settings.embedding_model} ({needed})")

    if not settings.fast_model:
        r.line(OK, "fast model not set", "quick jobs use the chat model; set [models] fast for speed")
    elif _model_present(settings.fast_model, installed):
        r.line(OK, f"fast model {settings.fast_model}")
    else:
        r.line(WARN, f"fast model {settings.fast_model} is not installed", f"ollama pull {settings.fast_model}")


def _check_tools(r: _Report, settings: Settings) -> None:
    r.section("Tools")
    if settings.code.enabled:
        r.line(OK, "code and git tools enabled")
        r.line(OK if shutil.which("rg") else WARN, "ripgrep (rg)",
               "found" if shutil.which("rg") else "not found: code search falls back to grep")
        if shutil.which("git"):
            r.line(OK, "git")
        else:
            r.line(FAIL, "git not found", "the git tool cannot work")
    else:
        r.line(OK, "code and git tools disabled", "[code] enabled = false")

    if settings.manual.enabled:
        r.line(OK if shutil.which("man") else WARN, "manual tool (read_manual)",
               "man found" if shutil.which("man") else "man not found: only --help output is available")
    else:
        r.line(OK, "manual tool disabled", "[manual] enabled = false")

    for script in settings.scripts:
        if not script.enabled:
            r.line(OK, f"script {script.name}", "disabled")
            continue
        problem = _command_problem(script.command)
        if problem:
            r.line(FAIL, f"script {script.name}", problem)
        else:
            r.line(OK, f"script {script.name}", " ".join(script.command)[:90])


def _check_vault_write(r: _Report, settings: Settings) -> None:
    """save_note / add_todo / list_notes: where they would write, and whether that can work."""
    from .tools.vault import VaultTools

    if not settings.notes.write:
        r.line(OK, "saving notes and todos disabled", "[notes] write = false")
        return
    folder, why = VaultTools(settings.notes).target_dir()
    if folder is None:
        r.line(WARN, "saving notes and todos is unavailable", why or "")
    elif folder.is_dir():
        writable = os.access(folder, os.W_OK)
        r.line(OK if writable else FAIL, f"notes and todos are saved in {_tilde(folder)}",
               "found" if writable else "not writable")
    elif os.access(folder.parent, os.W_OK):
        r.line(OK, f"notes and todos will be saved in {_tilde(folder)}", "folder is created on first use")
    else:
        r.line(FAIL, f"{_tilde(folder.parent)} is not writable", "save_note and add_todo cannot work")


def _tilde(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home) else text


def _check_notes(r: _Report, settings: Settings) -> None:
    r.section("Notes")
    _check_vault_write(r, settings)
    if not settings.notes.enabled:
        r.line(OK, "notes search disabled", "[notes] enabled = false")
        return
    for raw in settings.notes.paths:
        path = _expand(raw)
        if path.is_dir():
            r.line(OK, f"notes folder {raw}", "found")
        else:
            r.line(WARN, f"notes folder {raw} does not exist", "skipped when indexing: fix [notes] paths")
    index = _expand(settings.notes.index_path)
    if index.exists():
        r.line(OK, f"index {settings.notes.index_path}", f"{index.stat().st_size // 1024} KB")
    else:
        r.line(WARN, f"index {settings.notes.index_path}", "not built yet: created on first start")


def _check_runtime(r: _Report, settings: Settings) -> None:
    r.section("Runtime")
    for label, raw in (("sessions", settings.session.dir), ("answers", "~/.local/share/luffy/answers")):
        path = _expand(raw)
        try:
            path.mkdir(parents=True, exist_ok=True)
            ok = os.access(path, os.W_OK)
        except OSError:
            ok = False
        r.line(OK if ok else WARN, f"{label} folder {raw}", "writable" if ok else "not writable")


def _check_tokens(r: _Report, settings: Settings, data: dict) -> None:
    """Is the context window big enough for what the caps let into it?"""
    tok = data.get("tokens") or {}
    window = settings.context_length
    fixed = tok.get("fixed")
    if fixed:
        # Worst case for one ask: instructions + history + tool results + room for the answer.
        worst = fixed + settings.session.max_chars // 4 + settings.code.request_budget_chars // 4 + 2000
        if worst > window:
            r.line(WARN, f"the caps can add up to about {worst:,} tokens, more than the {window:,} window",
                   "raise [generation] context_length or lower [session] max_chars / [code] request_budget_chars")
        else:
            r.line(OK, f"the caps fit the window (worst case about {worst:,} of {window:,} tokens)")
    last = (tok.get("usage") or {}).get("last")
    if last:
        pct = last["peak"] * 100 // max(last["window"], 1)
        if pct >= 95:
            r.line(WARN, f"the last ask filled {pct}% of the context window",
                   "Ollama drops the oldest text when a request is full: raise context_length or lower the caps")
        elif pct >= 80:
            r.line(WARN, f"the last ask used {pct}% of the context window", "close to the limit")
        else:
            r.line(OK, f"the last ask used {pct}% of the context window")


def _check_session(r: _Report, settings: Settings) -> None:
    r.section("Session and context")
    data = overview.collect(settings)
    for line in overview.format_text(data):
        print(f"  {line}")
    _check_tokens(r, settings, data)
    if not settings.context.enabled:
        return
    ctx = data["context"]
    if not data["session"]:
        r.line(WARN, "no Luffy session in this shell", "run `luffy --doctor` from a terminal with the dotfiles integration for session details")
    elif not ctx["exists"]:
        r.line(WARN, "no terminal context for this pane yet", "the shell integration (dotfiles lib/luffy.sh) writes it before the next prompt")
    elif ctx["stale"]:
        r.line(WARN, "terminal context is stale", f"older than {settings.context.max_age}s, so Luffy ignores it")
    else:
        r.line(OK, "terminal context is fresh")


def run() -> int:
    report = _Report()
    print(f"Luffy doctor")
    _check_install(report)
    settings = _check_config(report)
    if settings is not None:
        _check_ollama(report, settings)
        _check_tools(report, settings)
        _check_notes(report, settings)
        _check_runtime(report, settings)
        _check_session(report, settings)

    c = report.counts
    print(f"\n{c[OK]} ok, {c[WARN]} warnings, {c[FAIL]} failed")
    return 1 if c[FAIL] else 0
