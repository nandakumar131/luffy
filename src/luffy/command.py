"""Natural language -> a single shell command (``luffy -p "..." --command``).

Deliberately bypasses the agent: no tools, no notes search, no conversation
history. That keeps it fast and means the model can only answer with text,
which the shell widget then places on the command line for the user to review.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
from typing import Any

# Tools worth telling the model about, so it prefers them over clumsier forms.
_HANDY_TOOLS = (
    "fd", "rg", "bat", "jq", "yq", "lsd", "fzf", "git", "gh", "tmux",
    "docker", "kubectl", "curl", "python3", "node", "npm", "make",
)

def quick_model(settings: Any) -> tuple[str, int]:
    """(model, num_ctx) for one-line jobs: the fast model when configured.

    Without a fast model the chat model is used with the normal chat context
    size, so Ollama does not have to reload it.
    """
    if settings.fast_model:
        return settings.fast_model, settings.fast_context_length
    return settings.chat_model, settings.context_length


_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*$")


def system_prompt() -> str:
    system = platform.system()
    if system == "Darwin":
        os_line = (
            f"macOS {platform.mac_ver()[0]} ({platform.machine()}). "
            "Use BSD/macOS command syntax (e.g. `sed -i ''`, `stat -f`, `du`), "
            "not GNU-only flags."
        )
    else:
        os_line = f"{system} {platform.release()} ({platform.machine()})."

    available = [tool for tool in _HANDY_TOOLS if shutil.which(tool)]

    return f"""\
You turn a plain-English request into exactly ONE shell command.

Environment:
- OS: {os_line}
- Shell: zsh
- Current directory: {os.getcwd()}
- Installed tools you may use: {", ".join(available)}

Examples:
find files bigger than 100MB -> find . -type f -size +100M
show the 5 biggest folders here -> du -sh */ | sort -rh | head -5
which process is using port 3000 -> lsof -i :3000

Rules:
- Reply with the command only. No explanation, no markdown, no backticks,
  no leading `$`.
- It must be a single line. Chain steps with && or pipes if needed.
- Prefer safe, read-only commands. Never use sudo unless the request says so.
- If the request cannot be done with a shell command, reply with one line
  starting with `# ` that briefly says why.
"""


def clean_command(text: str) -> str:
    """Reduce a model reply to one command line (no fences, prompt marks, prose)."""
    lines = [line.rstrip() for line in text.strip().splitlines()]
    # Drop Markdown fence lines but keep what is inside them.
    lines = [line for line in lines if not _FENCE.match(line.strip())]
    lines = [line for line in lines if line.strip()]
    if not lines:
        return ""

    command = lines[0].strip()
    # A leading prompt mark some models add.
    command = re.sub(r"^\$\s+", "", command)
    # Inline backticks wrapped around the whole thing.
    if len(command) > 1 and command.startswith("`") and command.endswith("`"):
        command = command[1:-1].strip()
    return command


def generate_command(agent: Any, request: str) -> str:
    """Ask the model for a command. ``agent`` is a luffy.agent.Luffy."""
    settings = agent.settings
    model, num_ctx = quick_model(settings)
    response = agent.client.chat(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": request},
        ],
        stream=False,
        think=settings.think,
        keep_alive=settings.keep_alive,
        options={
            "num_ctx": num_ctx,
            "temperature": 0,
            "num_predict": 300,
        },
    )
    return clean_command(response.message.content or "")
