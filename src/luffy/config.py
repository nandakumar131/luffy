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
class Settings:
    ollama_host: str = "http://127.0.0.1:11434"

    chat_model: str = "qwen3.8:27b"
    embedding_model: str = "qwen3-embedding:0.6b"

    context_length: int = 16384
    temperature: float = 0.2
    think: bool = False

    max_tool_rounds: int = 5

    tool_timeout: int = 15
    max_output_chars: int = 50000

    notes: NotesConfig = field(
        default_factory=NotesConfig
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
                5,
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