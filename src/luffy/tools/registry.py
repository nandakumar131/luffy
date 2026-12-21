from __future__ import annotations

import json
from typing import Any
from ollama import Client

from ..config import ScriptConfig, Settings
from .scripts import execute_script
from ..notes.search import NotesSearch
from .code import TOOL_NAMES as CODE_TOOL_NAMES, CodeTools
from .manual import TOOL_NAMES as MANUAL_TOOL_NAMES, ManualTools
from .vault import TOOL_NAMES as VAULT_TOOL_NAMES, VaultTools
from ..selfinfo import describe as describe_self

NOTES_TOOL = {
    "type": "function",
    "function": {
        "name": "search_notes",
        "description": (
            "Search the user's local Obsidian Markdown notes. "
            "This is the user's primary personal knowledge source. "
            "Use this proactively before relying on pretrained knowledge "
            "whenever the question could relate to the user's work, "
            "projects, systems, decisions, investigations, plans, "
            "troubleshooting, architecture, previous discussions, "
            "or anything they may have documented."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "A concise semantic query describing the "
                        "information to find in the user's notes."
                    ),
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}

LUFFY_INFO_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "luffy_info",
        "description": (
            "Facts about this Luffy installation itself: version, config file "
            "path, models, which tools and scripts are enabled, notes and code "
            "settings, and the absolute paths of Luffy's README, annotated "
            "example config and source code. Call this first for any question "
            "about Luffy, how it is set up, or how to configure or change it."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
}


class ToolRegistry:
    def __init__(
            self,
            settings: Settings,
            client: Client,
    ) -> None:
        self.settings = settings
        self._client = client
        self._scripts: dict[
            str,
            ScriptConfig,
        ] = {}

        self._schemas: list[
            dict[str, Any]
        ] = []

        self._notes_search: NotesSearch | None = None
        self._code: CodeTools | None = None
        self._manual: ManualTools | None = None
        self._vault: VaultTools | None = None

        self._schemas.append(LUFFY_INFO_TOOL)

        if settings.notes.enabled:
            self._register_notes()

        if settings.code.enabled:
            self._code = CodeTools(settings.code)
            self._schemas.extend(self._code.schemas)

        if settings.manual.enabled:
            self._manual = ManualTools(settings.manual)
            self._schemas.extend(self._manual.schemas)

        if settings.notes.write and (settings.notes.paths or settings.notes.write_dir):
            self._vault = VaultTools(settings.notes)
            self._schemas.extend(self._vault.schemas)

        for script in settings.scripts:
            if not script.enabled:
                continue

            self._register_script(script)

    def begin_request(self, cwd: str | None) -> None:
        """Called at the start of every question: points the code tools at
        the project of the terminal's working directory."""
        if self._code is not None:
            self._code.begin_request(cwd)

    def _register_notes(self) -> None:
        self._notes_search = NotesSearch(
            settings=self.settings,
            client=self._client,
        )

        self._schemas.append(NOTES_TOOL)

    def _register_script(
            self,
            script: ScriptConfig,
    ) -> None:
        properties: dict[
            str,
            Any,
        ] = {}

        required: list[str] = []

        for argument in script.arguments:
            schema: dict[str, Any] = {
                "type": argument.type,
            }

            if argument.description:
                schema["description"] = (
                    argument.description
                )

            if argument.enum:
                schema["enum"] = list(
                    argument.enum
                )

            properties[argument.name] = schema

            if argument.required:
                required.append(
                    argument.name
                )

        parameters: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }

        if required:
            parameters["required"] = required

        self._schemas.append(
            {
                "type": "function",
                "function": {
                    "name": script.name,
                    "description": (
                        script.description
                    ),
                    "parameters": parameters,
                },
            }
        )

        self._scripts[
            script.name
        ] = script

    @property
    def scripts(self,) -> tuple[ScriptConfig, ...]:
        return tuple(self._scripts.values())

    @property
    def schemas(
            self,
    ) -> list[dict[str, Any]]:
        return self._schemas

    def describe(self) -> list[tuple[str, str, str]]:
        """(name, description, source) for every tool the model is given;
        source is 'built-in' or 'script'. Built from the same schemas that are
        sent to the model, so it cannot drift from what is really available."""
        builtin = {"search_notes", "luffy_info", *CODE_TOOL_NAMES, *MANUAL_TOOL_NAMES, *VAULT_TOOL_NAMES}
        return [
            (
                schema["function"]["name"],
                " ".join(schema["function"].get("description", "").split()),
                "built-in" if schema["function"]["name"] in builtin else "script",
            )
            for schema in self._schemas
        ]

    @property
    def names(
            self,
    ) -> tuple[str, ...]:
        return tuple(
            self._scripts.keys()
        )

    def execute(
            self,
            name: str,
            arguments: dict[str, Any],
    ) -> str:
        if name == "search_notes":
            return self._execute_notes_search(arguments)

        if name == "luffy_info":
            return json.dumps(
                describe_self(
                    self.settings,
                    [s["function"]["name"] for s in self._schemas],
                ),
                ensure_ascii=False,
            )

        if self._code is not None and name in CODE_TOOL_NAMES:
            return self._code.execute(name, arguments)

        if self._manual is not None and name in MANUAL_TOOL_NAMES:
            return self._manual.execute(name, arguments)

        if self._vault is not None and name in VAULT_TOOL_NAMES:
            return self._vault.execute(name, arguments)

        script = self._scripts.get(name)

        if script is None:
            return (
                '{"ok":false,'
                f'"error":"Unknown tool: {name}"'
                '}'
            )

        return execute_script(
            script,
            arguments,
            max_output_chars=(
                self.settings.max_output_chars
            ),
        )

    def _execute_notes_search(
            self,
            arguments: dict[str, Any],
    ) -> str:
        if self._notes_search is None:
            return json.dumps(
                {
                    "ok": False,
                    "error": "Notes search is disabled",
                }
            )

        query = arguments.get("query")

        if not isinstance(query, str) or not query.strip():
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        "search_notes requires a "
                        "non-empty query"
                    ),
                }
            )

        results = self._notes_search.search(
            query.strip()
        )

        return json.dumps(
            {
                "ok": True,
                "results": results,
            },
            ensure_ascii=False,
        )