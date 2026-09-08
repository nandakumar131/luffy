from __future__ import annotations

import sys

from ollama import RequestError, ResponseError

from . import __version__
from .agent import Luffy
from .config import load_settings
from .config import DEFAULT_CONFIG_PATH

from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import ANSI
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.status import Status
from rich.theme import Theme

LUFFY_THEME = Theme(
    {
        "markdown.h1": "bold bright_cyan",
        "markdown.h2": "bold bright_magenta",
        "markdown.h3": "bold bright_blue",
        "markdown.strong": "bold bright_white",
        "markdown.em": "italic bright_white",
        "markdown.code": "bold bright_cyan",
        "markdown.block_quote": "italic magenta",
        "markdown.item.bullet": "bold bright_cyan",
        "markdown.item.number": "bold bright_cyan",
        "markdown.table.border": "bright_cyan",
        "markdown.table.header": "bold bright_cyan",
        "markdown.link": "bright_blue underline",
        "markdown.link_url": "blue underline",
    }
)

HELP = """Commands:
  /help      Show this help
  /model     Show configured models and settings
  /health    Check Ollama and required models
  /tools     Show available tools
  /clear     Clear this conversation
  /quit      Exit Luffy
"""

def create_prompt_session() -> PromptSession:
    bindings = KeyBindings()

    @bindings.add("c-l")
    def clear_screen(event) -> None:
        event.app.renderer.clear()

    @bindings.add("c-p")
    def previous_history(event) -> None:
        event.current_buffer.history_backward()

    @bindings.add("c-n")
    def next_history(event) -> None:
        event.current_buffer.history_forward()

    history_path = Path(
        "~/.local/share/luffy/history"
    ).expanduser()

    history_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    return PromptSession(
        history=FileHistory(str(history_path)),
        key_bindings=bindings,
    )

console = Console(theme=LUFFY_THEME)
settings = load_settings()
session = create_prompt_session()

def print_banner() -> None:
    print(f"Luffy v{__version__}")
    print(f"Chat model: {settings.chat_model}")
    print("Type /help for commands.\n")


def show_model() -> None:
    console.print(f"""\
        [bold]Configuration[/]
        
        Chat model:       [cyan]{settings.chat_model}[/]
        Embedding model:  [cyan]{settings.embedding_model}[/]
        Ollama:           {settings.ollama_host}
        Context:          {settings.context_length}
        Thinking:         {settings.think}
        Config:           {DEFAULT_CONFIG_PATH}
        """)
def show_health(agent: Luffy) -> None:
    try:
        models = agent.installed_models()
    except Exception as exc:
        print(f"Ollama: ERROR - {exc}")
        return

    print("Ollama: OK")
    for label, model in (
        ("Chat", settings.chat_model),
        ("Embedding", settings.embedding_model),
    ):
        status = "OK" if model in models else "MISSING"
        print(f"{label}: {status} - {model}")


def run_chat(agent: Luffy, text: str) -> None:
    try:
        render_stream(agent.stream_reply(text))
    except (RequestError, ResponseError) as exc:
        print(f"\nerror: {exc}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\n(interrupted)")
    except Exception as exc:
        print(f"\nerror: unable to reach Ollama: {exc}", file=sys.stderr)

def render_stream(stream) -> str:
    parts: list[str] = []

    spinner = Status(
        "[dim]Working...[/]",
        spinner="dots",
        console=console,
    )

    spinner.start()

    live: Live | None = None

    try:
        for part in stream:
            if live is None:
                spinner.stop()

                live = Live(
                    Markdown(""),
                    console=console,
                    refresh_per_second=12,
                    vertical_overflow="visible",
                    transient=False,
                )

                live.start()

            parts.append(part)

            live.update(
                Markdown(
                    "".join(parts),
                    code_theme="monokai",
                )
            )

    finally:
        spinner.stop()

        if live is not None:
            live.stop()

    return "".join(parts)

def main() -> None:
    agent = Luffy(settings)
    if settings.notes.enabled and settings.notes.sync_on_startup:
        stats = agent.sync_notes()
        if stats:
            changed = (
                    stats["added"]
                    + stats["updated"]
                    + stats["removed"]
            )

            if changed > 0:
                console.print(
                    "[dim]"
                    f"Notes index updated: "
                    f"{stats['added']} added, "
                    f"{stats['updated']} updated, "
                    f"{stats['removed']} removed, "
                    f"{stats['chunks']} chunks embedded."
                    "[/]"
                )
    print_banner()

    while True:
        try:
            text = session.prompt(
                ANSI(
                    "\033[1;96mluffy\033[0m "
                    "\033[2m❯\033[0m "
                )
            ).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            return

        if not text:
            continue

        command = text.lower()
        if command in {"/quit", "/exit"}:
            print("bye")
            return
        if command == "/help":
            print(HELP)
            continue
        if command == "/model":
            show_model()
            continue
        if command == "/health":
            show_health(agent)
            continue
        if command == "/clear":
            agent.reset()
            print("conversation cleared")
            continue
        if command == "/tools":
            tools = agent.configured_tools()

            if not tools:
                console.print(
                    "[dim]No tools configured.[/]"
                )
            else:
                console.print(
                    "[bold]Available tools[/]\n"
                )

            for tool in tools:
                console.print(
                    f"[cyan]{tool.name}[/]"
                )

                console.print(
                    f"  {tool.description.strip()}"
                )
            continue

        run_chat(agent, text)


if __name__ == "__main__":
    main()
