from __future__ import annotations

from typing import Any

from ..config import ScriptConfig, Settings
from .scripts import execute_script


class ToolRegistry:
    def __init__(
            self,
            settings: Settings,
    ) -> None:
        self.settings = settings

        self._scripts: dict[
            str,
            ScriptConfig,
        ] = {}

        self._schemas: list[
            dict[str, Any]
        ] = []

        for script in settings.scripts:
            if not script.enabled:
                continue

            self._register_script(script)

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