"""Help for a mistyped or missing command (``luffy --suggest "<command line>"``).

Used by the shell's command-not-found handler, so it has to be quick:

1. A typo is fixed without any model, by fuzzy-matching against the commands the
   shell knows about (passed on stdin, one name per line).
2. Otherwise the fast model is asked, with a hard time limit, for an install
   hint. If it does not answer in time, nothing is printed at all.

Prints at most one line, ready to show as is, and always exits 0.
"""

from __future__ import annotations

import difflib
import platform
import shutil
from typing import Any

from .command import quick_model


def _one_edit_away(a: str, b: str) -> bool:
    """True when a and b differ by one insertion, deletion, substitution or
    swap of two neighbouring letters (the usual typos: gti, sl, dokcer)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return (
            len(diff) == 2
            and diff[1] == diff[0] + 1
            and a[diff[0]] == b[diff[1]]
            and a[diff[1]] == b[diff[0]]
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    for i in range(len(long_)):
        if long_[:i] + long_[i + 1:] == short:
            return True
    return False


def _is_swap(a: str, b: str) -> bool:
    return (
        len(a) == len(b)
        and sorted(a) == sorted(b)
        and sum(x != y for x, y in zip(a, b)) == 2
    )


def closest(word: str, names: list[str]) -> str | None:
    """Best fuzzy match for a mistyped command name, or None."""
    if len(word) < 2:
        return None
    if len(word) >= 3:
        near = [name for name in set(names) if _one_edit_away(word, name)]
        if near:
            return max(
                near,
                key=lambda n: (
                    _is_swap(word, n),
                    difflib.SequenceMatcher(None, word, n).ratio(),
                    -len(n),
                    n,
                ),
            )
    matches = difflib.get_close_matches(word, names, n=1, cutoff=0.75)
    return matches[0] if matches else None


def _system_prompt() -> str:
    if platform.system() == "Darwin":
        installer = "Homebrew (`brew install <formula>`)"
    elif shutil.which("apt-get"):
        installer = "apt (`sudo apt install <package>`)"
    else:
        installer = "the system package manager"
    return f"""\
The user typed a command in their shell and got "command not found".
Say how to get that command, in ONE short line, using {installer}.

Rules:
- Reply with just the line, for example: install: brew install ripgrep
- If it is clearly a typo of a well-known tool, reply: did you mean: <command>
- If you are not sure what the command is, reply with exactly: none
- No explanation, no markdown.
"""


def ask_model(agent: Any, line: str) -> str:
    settings = agent.settings
    model, num_ctx = quick_model(settings)
    response = agent.client.chat(
        model=model,
        messages=[
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": line},
        ],
        stream=False,
        think=False,
        keep_alive=settings.keep_alive,
        options={"num_ctx": num_ctx, "temperature": 0, "num_predict": 60},
    )
    text = (response.message.content or "").strip().splitlines()
    first = text[0].strip().strip("`") if text else ""
    if not first or first.lower().startswith("none"):
        return ""
    if not first.lower().startswith(("install:", "did you mean:")):
        return ""
    return first


def suggest(agent: Any, line: str, names: list[str]) -> str:
    """One line of help for a command that was not found, or ''."""
    words = line.split()
    if not words:
        return ""
    word = words[0]

    near = closest(word, names)
    if near:
        rest = " ".join(words[1:])
        return f"did you mean: {near}{' ' + rest if rest else ''}"

    return ask_model(agent, line)
