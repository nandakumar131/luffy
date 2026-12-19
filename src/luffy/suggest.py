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
import os
import platform
import re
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


_PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+._-]{0,60}$")


def brew_formulae() -> set[str]:
    """Names of all Homebrew formulae, from brew's local cache ('' if absent).

    Used to check a model's guess, so a made-up package name is never shown,
    and to skip the model entirely when the typed command is itself a formula.
    """
    candidates = [
        os.environ.get("HOMEBREW_CACHE", ""),
        os.path.expanduser("~/Library/Caches/Homebrew"),
        os.path.expanduser("~/.cache/Homebrew"),
    ]
    for base in candidates:
        if not base:
            continue
        try:
            with open(os.path.join(base, "api", "formula_names.txt")) as handle:
                return {line.strip() for line in handle if line.strip()}
        except OSError:
            continue
    return set()


def _installer() -> tuple[str, str]:
    """(prompt wording, install command prefix) for this machine."""
    if platform.system() == "Darwin":
        return "Homebrew formula", "brew install"
    if shutil.which("apt-get"):
        return "apt package", "sudo apt install"
    return "package", "install"


def _system_prompt() -> str:
    kind, _ = _installer()
    return f"""\
The user typed a command in their shell and it is not installed.
Reply with the name of the {kind} that provides it, and nothing else.

Examples:
rg -> ripgrep
fd -> fd
jq -> jq
htop -> htop
wget -> wget
bat -> bat
nvim -> neovim
kubectl -> kubernetes-cli

Use only lowercase letters, digits and - . + in the name. If you are not sure
what tool the command is, reply with exactly: none
"""


def ask_model(agent: Any, command: str) -> str:
    """Install hint from the fast model: 'install: brew install ripgrep'."""
    settings = agent.settings
    model, num_ctx = quick_model(settings)
    response = agent.client.chat(
        model=model,
        messages=[
            {"role": "system", "content": _system_prompt()},
            {"role": "user", "content": f"{command} ->"},
        ],
        stream=False,
        think=False,
        keep_alive=settings.keep_alive,
        options={"num_ctx": num_ctx, "temperature": 0, "num_predict": 20},
    )
    text = (response.message.content or "").strip().splitlines()
    package = text[0].strip().strip("`").lower() if text else ""
    # Models like to echo "rg -> ripgrep"; keep what follows the arrow.
    package = package.rsplit("->", 1)[-1].strip()
    if package == "none" or not _PACKAGE_RE.match(package):
        return ""
    return f"install: {_installer()[1]} {package}"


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

    install = _installer()[1]
    formulae = brew_formulae() if install.startswith("brew") else set()
    if word in formulae:
        return f"install: {install} {word}"

    hint = ask_model(agent, word)
    if hint and formulae and hint.rsplit(" ", 1)[-1] not in formulae:
        return ""    # the model made the name up
    return hint
