from __future__ import annotations

import json
import os
import subprocess

from typing import Any

from ..config import ScriptArgument, ScriptConfig


def _valid_type(
        value: Any,
        expected: str,
) -> bool:
    if expected == "string":
        return isinstance(value, str)

    if expected == "integer":
        return (
                isinstance(value, int)
                and not isinstance(value, bool)
        )

    if expected == "number":
        return (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
        )

    if expected == "boolean":
        return isinstance(value, bool)

    return False


def _expand_command(
        command: tuple[str, ...],
) -> list[str]:
    # "~" and "$VAR" / "${VAR}" are expanded (config values only, never model
    # arguments), so a script path can come from the environment.
    return [
        os.path.expandvars(os.path.expanduser(part))
        for part in command
    ]


def _append_argument(
        argv: list[str],
        definition: ScriptArgument,
        value: Any,
) -> None:
    if definition.type == "boolean":
        if definition.flag:
            if value:
                argv.append(definition.flag)
        else:
            argv.append(
                "true" if value else "false"
            )

        return

    if definition.flag:
        argv.append(definition.flag)

    argv.append(str(value))


def _truncate(
        value: str,
        max_chars: int,
) -> str:
    if len(value) <= max_chars:
        return value

    removed = len(value) - max_chars

    return (
            value[:max_chars]
            + f"\n\n[output truncated: {removed} chars]"
    )


def execute_script(
        script: ScriptConfig,
        arguments: dict[str, Any],
        *,
        max_output_chars: int,
) -> str:
    definitions = {
        argument.name: argument
        for argument in script.arguments
    }

    unknown = set(arguments) - set(definitions)

    if unknown:
        return json.dumps(
            {
                "ok": False,
                "error": (
                        "Unknown arguments: "
                        + ", ".join(sorted(unknown))
                ),
            }
        )

    argv = _expand_command(script.command)

    for definition in script.arguments:
        if definition.name not in arguments:
            if definition.required:
                return json.dumps(
                    {
                        "ok": False,
                        "error": (
                            "Missing required argument: "
                            f"{definition.name}"
                        ),
                    }
                )

            continue

        value = arguments[definition.name]

        if not _valid_type(
                value,
                definition.type,
        ):
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"Argument {definition.name!r} "
                        f"must be {definition.type}"
                    ),
                }
            )

        if (
                definition.enum
                and value not in definition.enum
        ):
            return json.dumps(
                {
                    "ok": False,
                    "error": (
                        f"Invalid value for "
                        f"{definition.name!r}"
                    ),
                    "allowed": list(
                        definition.enum
                    ),
                }
            )

        _append_argument(
            argv,
            definition,
            value,
        )

    try:
        # Tools must never prompt: no stdin, and a new session so there is no
        # controlling terminal (fzf, gum and `read </dev/tty` then fail fast
        # instead of waiting for a keypress until the timeout).
        result = subprocess.run(
            argv,
            shell=False,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            capture_output=True,
            text=True,
            timeout=script.timeout,
            check=False,
        )

    except subprocess.TimeoutExpired:
        return json.dumps(
            {
                "ok": False,
                "error": (
                    f"Script timed out after "
                    f"{script.timeout} seconds"
                ),
            }
        )

    except OSError as exc:
        return json.dumps(
            {
                "ok": False,
                "error": str(exc),
            }
        )

    payload = {
        "ok": result.returncode == 0,
        "exit_code": result.returncode,
        "stdout": _truncate(
            result.stdout.strip(),
            max_output_chars,
        ),
        "stderr": _truncate(
            result.stderr.strip(),
            max_output_chars,
        ),
    }

    return json.dumps(
        payload,
        ensure_ascii=False,
    )