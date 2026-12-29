from __future__ import annotations

import re
import tomllib

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path(
    "~/.config/luffy/luffy.toml"
).expanduser()

TOOL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

SUPPORTED_ARGUMENT_TYPES = {
    "string",
    "integer",
    "number",
    "boolean",
}

@dataclass(frozen=True, slots=True)
class NotesConfig:
    enabled: bool = False
    paths: tuple[str, ...] = ()
    extensions: tuple[str, ...] = (".md",)
    exclude_dirs: tuple[str, ...] = (
        ".obsidian",
        ".trash",
        ".git",
    )
    exclude_globs: tuple[str, ...] = ()
    index_path: str = "~/.local/share/luffy/notes.db"
    chunk_max_chars: int = 4000
    search_limit: int = 6
    sync_on_startup: bool = True
    # save_note / add_todo: Luffy may append to files in this folder, never
    # anywhere else. Empty means a "luffy" folder inside the first notes path
    # (which must already exist, so a mistyped vault path never creates one).
    write: bool = True
    write_dir: str = ""


@dataclass(frozen=True, slots=True)
class ScriptArgument:
    name: str
    type: str = "string"
    description: str = ""
    required: bool = False
    flag: str | None = None
    enum: tuple[Any, ...] = ()


@dataclass(frozen=True, slots=True)
class ScriptConfig:
    name: str
    description: str
    command: tuple[str, ...]
    timeout: int
    enabled: bool = True
    arguments: tuple[ScriptArgument, ...] = ()


@dataclass(frozen=True, slots=True)
class ContextConfig:
    """Terminal awareness: what the shell tells Luffy about where you are."""
    enabled: bool = True
    # Written by the shell's prompt hook (lib/luffy.sh in the dotfiles).
    file: str = "~/.cache/luffy/context"
    # Ignore shell context older than this many seconds.
    max_age: int = 1800
    screen_lines: int = 60
    max_screen_chars: int = 4000


@dataclass(frozen=True, slots=True)
class ManualConfig:
    """read_manual: how a command works, from the manual pages on this machine."""
    enabled: bool = True
    max_chars: int = 8000
    # Without a man page, run `<command> --help` (never through a shell).
    help_fallback: bool = True
    timeout: int = 5


@dataclass(frozen=True, slots=True)
class CodeConfig:
    """Read-only tools for questions about the project you are working in."""
    enabled: bool = True
    # Extra directories the tools may read besides the current project.
    extra_roots: tuple[str, ...] = ()
    # Let the tools also read Luffy's own source, README, example config and
    # your config file, so Luffy can answer questions about itself.
    include_self: bool = True
    # Per call.
    max_read_lines: int = 150
    max_read_chars: int = 8000
    max_file_bytes: int = 1_000_000
    max_git_chars: int = 12000
    max_search_results: int = 30
    max_list_entries: int = 100
    # Everything returned during one question, so a big codebase cannot fill
    # the model's context window.
    request_budget_chars: int = 24000


@dataclass(frozen=True, slots=True)
class SessionConfig:
    """Conversation memory tied to a terminal session (``--session KEY``)."""
    enabled: bool = True
    dir: str = "~/.local/share/luffy/sessions"
    # A session untouched for this long starts fresh (a new topic).
    idle_seconds: int = 7200
    # Only the most recent turns are kept so history cannot crowd out the
    # context window (16K tokens by default).
    max_messages: int = 12
    max_chars: int = 12000
    # Delete session files not used for this many days.
    keep_days: int = 7


@dataclass(frozen=True, slots=True)
class Settings:
    ollama_host: str = "http://127.0.0.1:11434"

    chat_model: str = "qwen3.8:27b"
    embedding_model: str = "qwen3-embedding:0.6b"
    # Small, quick model for one-line jobs (--command, --suggest). Empty means
    # "use the chat model".
    fast_model: str = ""

    context_length: int = 16384
    fast_context_length: int = 4096
    # Context for the embedding model. Without it Ollama loads the model at its
    # maximum (32768 tokens, ~5 GB for a 0.6B model). A note chunk is at most
    # notes.chunk_max_chars / 2 tokens, so keep this above that.
    embedding_context_length: int = 4096
    # How long Ollama keeps a model in memory after a request. Its own default
    # (5 minutes) means a cold start, often 10+ seconds, after a short pause.
    keep_alive: str = "30m"
    temperature: float = 0.2
    think: bool = False

    max_tool_rounds: int = 8

    tool_timeout: int = 15
    max_output_chars: int = 50000

    notes: NotesConfig = field(
        default_factory=NotesConfig
    )

    context: ContextConfig = field(
        default_factory=ContextConfig
    )

    session: SessionConfig = field(
        default_factory=SessionConfig
    )

    code: CodeConfig = field(
        default_factory=CodeConfig
    )

    manual: ManualConfig = field(
        default_factory=ManualConfig
    )

    scripts: tuple[ScriptConfig, ...] = field(
        default_factory=tuple
    )


def _table(
        config: dict[str, Any],
        name: str,
) -> dict[str, Any]:
    value = config.get(name, {})

    if not isinstance(value, dict):
        raise ValueError(
            f"[{name}] must be a TOML table"
        )

    return value


def _parse_argument(
        script_name: str,
        raw: dict[str, Any],
) -> ScriptArgument:
    name = raw.get("name")

    if not isinstance(name, str) or not name:
        raise ValueError(
            f"Script {script_name!r} has an argument "
            "without a valid name"
        )

    argument_type = raw.get("type", "string")

    if argument_type not in SUPPORTED_ARGUMENT_TYPES:
        raise ValueError(
            f"Script {script_name!r} argument {name!r}: "
            f"unsupported type {argument_type!r}"
        )

    flag = raw.get("flag")

    if flag is not None and not isinstance(flag, str):
        raise ValueError(
            f"Script {script_name!r} argument {name!r}: "
            "flag must be a string"
        )

    enum = raw.get("enum", [])

    if not isinstance(enum, list):
        raise ValueError(
            f"Script {script_name!r} argument {name!r}: "
            "enum must be an array"
        )

    return ScriptArgument(
        name=name,
        type=argument_type,
        description=str(
            raw.get("description", "")
        ),
        required=bool(
            raw.get("required", False)
        ),
        flag=flag,
        enum=tuple(enum),
    )


def _parse_scripts(
        config: dict[str, Any],
        default_timeout: int,
) -> tuple[ScriptConfig, ...]:
    raw_scripts = config.get("scripts", [])

    if not isinstance(raw_scripts, list):
        raise ValueError(
            "[[scripts]] must be an array of tables"
        )

    scripts: list[ScriptConfig] = []
    seen_names: set[str] = set()

    for raw in raw_scripts:
        if not isinstance(raw, dict):
            raise ValueError(
                "Every [[scripts]] entry must be a table"
            )

        name = raw.get("name")

        if not isinstance(name, str) or not name:
            raise ValueError(
                "Every script requires a name"
            )

        if not TOOL_NAME_RE.fullmatch(name):
            raise ValueError(
                f"Invalid script name {name!r}. "
                "Use letters, numbers and underscores."
            )

        if name in seen_names:
            raise ValueError(
                f"Duplicate script name: {name}"
            )

        seen_names.add(name)

        description = raw.get("description", "")

        if not isinstance(description, str):
            raise ValueError(
                f"Script {name!r}: "
                "description must be a string"
            )

        command = raw.get("command")

        if (
                not isinstance(command, list)
                or not command
                or not all(
            isinstance(value, str)
            for value in command
        )
        ):
            raise ValueError(
                f"Script {name!r}: command must "
                "be a non-empty string array"
            )

        raw_arguments = raw.get(
            "arguments",
            [],
        )

        if not isinstance(raw_arguments, list):
            raise ValueError(
                f"Script {name!r}: arguments must "
                "be an array"
            )

        arguments = tuple(
            _parse_argument(name, argument)
            for argument in raw_arguments
        )

        argument_names = [
            argument.name
            for argument in arguments
        ]

        if len(argument_names) != len(
                set(argument_names)
        ):
            raise ValueError(
                f"Script {name!r}: "
                "duplicate argument names"
            )

        scripts.append(
            ScriptConfig(
                name=name,
                description=description,
                command=tuple(command),
                timeout=int(
                    raw.get(
                        "timeout",
                        default_timeout,
                    )
                ),
                enabled=bool(
                    raw.get("enabled", True)
                ),
                arguments=arguments,
            )
        )

    return tuple(scripts)


# Every top-level table load_settings reads (plus [[scripts]]). `luffy --doctor`
# warns about any other table, which is usually a typo. Keep in sync below.
KNOWN_SECTIONS = (
    "ollama", "models", "generation", "agent", "tools", "context", "code",
    "session", "notes", "manual", "scripts",
)


def load_settings(
        path: Path = DEFAULT_CONFIG_PATH,
) -> Settings:
    if not path.exists():
        return Settings()

    try:
        with path.open("rb") as file:
            config = tomllib.load(file)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(
            f"Invalid config file {path}: {exc}"
        ) from exc

    ollama = _table(config, "ollama")
    models = _table(config, "models")
    generation = _table(config, "generation")
    agent = _table(config, "agent")
    tools = _table(config, "tools")
    context_raw = _table(config, "context")
    context_defaults = ContextConfig()
    context = ContextConfig(
        enabled=bool(
            context_raw.get("enabled", context_defaults.enabled)
        ),
        file=str(context_raw.get("file", context_defaults.file)),
        max_age=int(context_raw.get("max_age", context_defaults.max_age)),
        screen_lines=int(
            context_raw.get("screen_lines", context_defaults.screen_lines)
        ),
        max_screen_chars=int(
            context_raw.get(
                "max_screen_chars", context_defaults.max_screen_chars
            )
        ),
    )

    code_raw = _table(config, "code")
    code_defaults = CodeConfig()
    code = CodeConfig(
        enabled=bool(code_raw.get("enabled", code_defaults.enabled)),
        include_self=bool(code_raw.get("include_self", code_defaults.include_self)),
        extra_roots=tuple(
            str(r) for r in code_raw.get("extra_roots", code_defaults.extra_roots)
        ),
        max_read_lines=int(code_raw.get("max_read_lines", code_defaults.max_read_lines)),
        max_read_chars=int(code_raw.get("max_read_chars", code_defaults.max_read_chars)),
        max_file_bytes=int(code_raw.get("max_file_bytes", code_defaults.max_file_bytes)),
        max_git_chars=int(code_raw.get("max_git_chars", code_defaults.max_git_chars)),
        max_search_results=int(
            code_raw.get("max_search_results", code_defaults.max_search_results)
        ),
        max_list_entries=int(
            code_raw.get("max_list_entries", code_defaults.max_list_entries)
        ),
        request_budget_chars=int(
            code_raw.get("request_budget_chars", code_defaults.request_budget_chars)
        ),
    )

    session_raw = _table(config, "session")
    session_defaults = SessionConfig()
    session = SessionConfig(
        enabled=bool(session_raw.get("enabled", session_defaults.enabled)),
        dir=str(session_raw.get("dir", session_defaults.dir)),
        idle_seconds=int(
            session_raw.get("idle_seconds", session_defaults.idle_seconds)
        ),
        max_messages=int(
            session_raw.get("max_messages", session_defaults.max_messages)
        ),
        max_chars=int(session_raw.get("max_chars", session_defaults.max_chars)),
        keep_days=int(session_raw.get("keep_days", session_defaults.keep_days)),
    )

    notes_raw = _table(config, "notes")
    notes = NotesConfig(
        enabled=bool(
            notes_raw.get("enabled", False)
        ),
        paths=tuple(
            notes_raw.get("paths", [])
        ),
        extensions=tuple(
            notes_raw.get(
                "extensions",
                [".md"],
            )
        ),
        index_path=str(
            notes_raw.get(
                "index_path",
                "~/.local/share/luffy/notes.db",
            )
        ),
        chunk_max_chars=int(
            notes_raw.get(
                "chunk_max_chars",
                4000,
            )
        ),
        search_limit=int(
            notes_raw.get(
                "search_limit",
                6,
            )
        ),
        sync_on_startup=bool(
            notes_raw.get(
                "sync_on_startup",
                True,
            )
        ),
        write=bool(notes_raw.get("write", True)),
        write_dir=str(notes_raw.get("write_dir", "")),
    )

    manual_raw = _table(config, "manual")
    manual_defaults = ManualConfig()
    manual = ManualConfig(
        enabled=bool(manual_raw.get("enabled", manual_defaults.enabled)),
        max_chars=int(manual_raw.get("max_chars", manual_defaults.max_chars)),
        help_fallback=bool(manual_raw.get("help_fallback", manual_defaults.help_fallback)),
        timeout=int(manual_raw.get("timeout", manual_defaults.timeout)),
    )
    tool_timeout = int(
        tools.get("timeout", 15)
    )

    scripts = _parse_scripts(
        config,
        default_timeout=tool_timeout,
    )

    return Settings(
        ollama_host=ollama.get(
            "host",
            "http://127.0.0.1:11434",
        ),
        chat_model=models.get(
            "chat",
            "qwen3.8:27b",
        ),
        embedding_model=models.get(
            "embedding",
            "qwen3-embedding:0.6b",
        ),
        fast_model=str(models.get("fast", "")),
        embedding_context_length=int(
            generation.get("embedding_context_length", 4096)
        ),
        fast_context_length=int(
            generation.get("fast_context_length", 4096)
        ),
        keep_alive=str(generation.get("keep_alive", "30m")),
        context=context,
        session=session,
        code=code,
        manual=manual,
        context_length=int(
            generation.get(
                "context_length",
                16384,
            )
        ),
        temperature=float(
            generation.get(
                "temperature",
                0.2,
            )
        ),
        think=bool(
            generation.get(
                "think",
                False,
            )
        ),
        max_tool_rounds=int(
            agent.get(
                "max_tool_rounds",
                8,
            )
        ),
        tool_timeout=tool_timeout,
        max_output_chars=int(
            tools.get(
                "max_output_chars",
                50000,
            )
        ),
        scripts=scripts,
        notes=notes,
    )