# Luffy

Luffy is a local, terminal-based personal assistant powered by [Ollama](https://ollama.com/).

The project is intentionally small and local-first. The language model runs through a local Ollama server, Luffy renders responses directly in the terminal, and additional capabilities are exposed through explicitly configured local scripts rather than unrestricted shell access.

## Current capabilities

- Interactive terminal chat with a local LLM
- Streaming responses rendered as rich Markdown
- Terminal colors, headings, lists, tables, inline code, and syntax-highlighted code blocks
- A `Working...` spinner while the model or a tool is producing a result
- In-process multi-turn conversation history
- Ollama health/model checks
- TOML configuration from `~/.config/luffy/luffy.toml`
- Dynamic Ollama tools generated from `[[scripts]]` entries in the config file
- Typed and validated script arguments
- Script timeout and output-size limits
- Reads manual pages (`read_manual`) and, when asked, saves notes and todos to a `luffy/` folder of your vault
- Script exit status, stdout, and stderr returned separately to the model
- No arbitrary shell execution: Luffy only executes commands explicitly configured as tools

The embedding model is installed and configured now, but local notes/RAG search is a later milestone.

---

## Install

On macOS or Linux (needs Python 3.11+ and [Ollama](https://ollama.com/); see Prerequisites below for the models):

```bash
curl -fsSL https://raw.githubusercontent.com/nandakumar131/luffy/main/install.sh | bash
```

This clones Luffy to `~/.local/share/luffy/src`, installs it into a private virtualenv
(`~/.local/share/luffy/venv`), links `luffy` into `~/.local/bin`, and copies a starter config to
`~/.config/luffy/luffy.toml` if you don't have one (an existing config is never overwritten): a
generic default with the system tools and your notes search switched off, ready to edit.
Re-running it is safe.

**Update:** `curl -fsSL https://raw.githubusercontent.com/nandakumar131/luffy/main/install.sh | bash -s -- --update`

**Develop on Luffy:** clone the repo, change the code, and run `./install.sh` from the clone. It installs
that checkout in editable mode, so later changes apply immediately (keep the clone: the install points
at it).

Environment overrides: `LUFFY_REPO` (git URL), `LUFFY_VENV` (virtualenv location) and
`LUFFY_PYTHON` (interpreter). pip uses your own pip configuration, including a private index.

---

## Architecture

```text
                         Terminal
                            |
                            v
                    +---------------+
                    |   Luffy CLI   |
                    |     Rich      |
                    +-------+-------+
                            |
                            v
                    +---------------+
                    |  Luffy Agent  |
                    | conversation  |
                    |  tool loop    |
                    +-------+-------+
                            |
                    +-------+-------+
                    |               |
                    v               v
              +-----------+   +-------------+
              |  Ollama   |   | ToolRegistry|
              |           |   |             |
              | qwen3.8   |   | [[scripts]] |
              +-----------+   +------+------+ 
                                      |
                                      v
                               configured local
                                   commands
```

A normal request is sent to `qwen3.8:27b`. If the model needs current machine information that is available through a configured tool, it asks Luffy to invoke that tool. Luffy validates the arguments, executes the configured command without a shell, returns the result to the model, and then streams the model's final answer to the terminal.

---

# Prerequisites

## Supported development environment

The current development setup targets macOS and Linux.

You need:

- Python 3.11 or newer
- Git
- Ollama
- Enough disk and memory to run `qwen3.8:27b`

Python 3.11+ is required because Luffy uses the standard-library `tomllib` module to read `luffy.toml`.

The default chat model, `qwen3.8:27b`, is approximately 18 GB in Ollama. The embedding model, `qwen3-embedding:0.6b`, is approximately 639 MB. Leave additional free disk space for Ollama metadata/cache and development environments.

Luffy currently defaults to a 16K context window rather than the model's maximum context size to keep local memory usage more reasonable.

---

# 1. Install Ollama

Official Ollama download page:

https://ollama.com/download

## macOS

Ollama currently requires macOS 14 Sonoma or newer.

You can install the Ollama application from the official download page, or use the official install script:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Verify the installation:

```bash
ollama --version
```

## Linux

Install using Ollama's official installer:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Verify:

```bash
ollama --version
```

## Start the Ollama server

Depending on how Ollama was installed, the local service may already be running.

Check the local API:

```bash
curl http://127.0.0.1:11434/api/version
```

If the API is not reachable, start Ollama manually:

```bash
ollama serve
```

The default Luffy configuration expects Ollama at:

```text
http://127.0.0.1:11434
```

---

# 2. Pull the required models

Luffy currently uses two models.

## Chat / agent model

```bash
ollama pull qwen3.8:27b
```

This is the main model used for conversation, reasoning, Markdown responses, and tool selection.

Model page:

https://ollama.com/library/qwen3.8:27b

## Embedding model

```bash
ollama pull qwen3-embedding:0.6b
```

This model is reserved for local notes semantic search/RAG. It is configured now even though the notes feature is not implemented yet.

Model page:

https://ollama.com/library/qwen3-embedding:0.6b

## Verify both models

```bash
ollama list
```

You should see entries similar to:

```text
NAME                       SIZE
qwen3.8:27b                ~18 GB
qwen3-embedding:0.6b       ~639 MB
```

## Smoke-test the chat model

```bash
ollama run qwen3.8:27b
```

Then enter something simple:

```text
Reply with exactly: Luffy ready
```

Exit the Ollama REPL with:

```text
/bye
```

## Smoke-test embeddings

```bash
curl -s http://127.0.0.1:11434/api/embed \
  -d '{
    "model": "qwen3-embedding:0.6b",
    "input": "Luffy embedding test"
  }'
```

A successful response contains an `embeddings` array.

---

# 3. Clone the project

Clone this repository and enter the repository root:

```bash
git clone <repository-url>
cd luffy
```

If you already have the source locally, just `cd` into the project directory.

The repository should contain a `pyproject.toml` and a `src/luffy/` package.

---

# 4. Create a Python virtual environment

Using a virtual environment is strongly recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Verify that the virtual environment is active:

```bash
which python
python --version
```

The Python path should point inside the project `.venv` directory.

For example:

```text
/path/to/luffy/.venv/bin/python
```

---

# 5. Install Luffy for development

The project uses `setuptools` as its build backend.

A normal development install is:

```bash
python -m pip install --upgrade pip setuptools
python -m pip install -e .
```

The `-e` flag installs Luffy in editable mode. Changes under `src/luffy/` are therefore picked up without reinstalling the package after every source edit.

The main runtime Python dependencies are:

- `ollama` — Python client for the local Ollama API
- `rich` — terminal Markdown rendering, colors, live updates, and spinners

Verify the installation:

```bash
which luffy
```

Then run:

```bash
luffy
```

---

## Development install when pip uses a private package index

Some development machines configure pip globally to use a company/private PyPI mirror. If that mirror does not provide Luffy's build/runtime dependencies, `pip install -e .` may fail while trying to install `setuptools`, `ollama`, or `rich`.

If direct public PyPI access is allowed in your environment, install the required dependencies explicitly:

```bash
python -m pip install \
  --index-url https://pypi.org/simple \
  setuptools ollama rich
```

Then install the local Luffy package without creating a separate isolated build environment and without resolving dependencies again:

```bash
python -m pip install \
  --no-build-isolation \
  --no-deps \
  -e .
```

Why these flags are useful:

- `--no-build-isolation` tells pip to use the already-installed `setuptools` in the active venv.
- `--no-deps` prevents pip from trying to resolve `ollama` and `rich` against the configured private index again.

If you see:

```text
BackendUnavailable: Cannot import 'setuptools.build_meta'
```

install `setuptools` in the active virtual environment first:

```bash
python -m pip install \
  --index-url https://pypi.org/simple \
  setuptools
```

---

# 6. Configure Luffy

Luffy reads configuration from:

```text
~/.config/luffy/luffy.toml
```

Create the directory:

```bash
mkdir -p ~/.config/luffy
```

Create `~/.config/luffy/luffy.toml`:

```toml
[ollama]
host = "http://127.0.0.1:11434"

[models]
chat = "qwen3.8:27b"
embedding = "qwen3-embedding:0.6b"
# Optional small, quick model for one-line jobs (--command, --suggest).
# Empty means "use the chat model".
fast = ""

[generation]
context_length = 16384
temperature = 0.2
think = false
# How long Ollama keeps a model loaded after a request (its default is 5m,
# which means a cold start after a short pause).
keep_alive = "30m"

[agent]
max_tool_rounds = 8     # code questions often need several look-ups

[tools]
timeout = 15
max_output_chars = 50000

# Read-only tools for questions about the code you are working on (see
# "Codebase tools" below). All optional.
[code]
enabled = true
extra_roots = []          # extra directories the tools may read, besides the project
max_read_lines = 150      # per read_file call
max_search_results = 30   # per search_code call
request_budget_chars = 24000   # everything returned while answering one question

# Conversation memory per terminal session (see "Sessions" below).
[session]
enabled = true
idle_seconds = 7200       # a session idle this long starts fresh
max_messages = 12         # only the most recent turns are kept
max_chars = 12000
keep_days = 7             # old session files are deleted

# Terminal awareness (see "Terminal context" below). All optional.
[context]
enabled = true
max_age = 1800            # ignore shell state older than this many seconds
screen_lines = 60         # lines of the tmux pane to include
max_screen_chars = 4000
```

If the file does not exist, Luffy uses its built-in defaults.

Configuration is currently loaded at startup. Restart Luffy after changing `luffy.toml`.

---

# 7. Start Luffy

Make sure Ollama is running and the virtual environment is active:

```bash
source .venv/bin/activate
luffy
```

The prompt looks like:

```text
luffy ›
```

There is intentionally no separate assistant label before each answer. Luffy renders the response directly below the input.

While the model is reasoning or a configured tool is running, the terminal displays a spinner similar to:

```text
⠹ Working...
```

When the first answer content arrives, Luffy switches to live Rich Markdown rendering.

---

# One-shot mode (`-p`)

Ask a single question and exit, instead of starting the interactive chat:

```bash
luffy -p "what is on my todo list today?"
git diff | luffy -p "write a commit message for this change"
journalctl -n 200 | luffy -p "why did the service restart?"
luffy -p "summarize my open jiras" --plain > summary.md
echo "what is 2+2?" | luffy        # stdin alone is used as the prompt
```

- Piped stdin is attached to the prompt as data, not instructions. Only the last
  30,000 characters are kept (a notice is printed to stderr when input is cut), since
  errors are usually at the end of a log.
- On a terminal the answer is rendered as Markdown with a spinner. When stdout is
  not a terminal, or with `--plain`, raw Markdown text is streamed with no colors.
- `--no-stdin` ignores stdin entirely. Use it from scripts, launchers or cron whose
  stdin is open but never closed, otherwise luffy waits for EOF.
- Each call is a fresh conversation. Notes are not re-indexed in this mode, so it
  starts answering immediately; the existing index is still searchable, and the next
  interactive session syncs it.
- `luffy -p "..." --command` prints one shell command for a plain-English request (no tools,
  no notes, no explanation; Markdown fences are stripped). It uses `models.fast` when set.
- `luffy --suggest "<command line>"` is for a command that was not found: it prints one line
  (`did you mean: ...` from a fuzzy match against the command names read from stdin, or an
  `install: ...` hint from the fast model, which is given `--wait` seconds, default 3) or
  nothing. It always exits 0. The shell's command-not-found handler uses it.
- `luffy --warmup chat|fast|all` loads a model into memory (kept for `generation.keep_alive`) and
  exits, so the next question starts answering at once. `fast` does nothing unless
  `models.fast` is set.
- `--no-context` leaves out the terminal context described below.
- `--session KEY` remembers the conversation under KEY (see "Sessions"); `--forget` (with
  `--session` or `$LUFFY_SESSION`) clears the conversation only. `--clear` clears the conversation and
  this pane's terminal snapshot and says what it removed (saved answers are kept). `--context`
  prints what Luffy holds: session, pane, context file, conversation and answers. The interactive chat uses `$LUFFY_SESSION`
  automatically; one-shot calls only use a session when `--session` is given, so scripts and
  `git diff | luffy -p ...` never leave anything behind.
- `luffy --render FILE` (or `-` for stdin) prints a Markdown file in Luffy's terminal
  style without calling the model; colors survive a pipe, so `luffy --render f.md | less -R`
  works. The dotfiles use it to show saved answers.
- Exit status: `0` success, `1` Ollama/model error, `2` nothing to ask or bad
  arguments, `130` interrupted.

## Sessions

With `--session KEY` (the shell passes the tmux session name), Luffy keeps the conversation in
`~/.local/share/luffy/sessions/KEY.json`, so a follow-up question ("and how is it different from
paxos?") works, and the interactive chat and one-shot asks share one conversation. Only plain
user/assistant text is stored, trimmed to `session.max_messages` / `max_chars`, and the file is
ignored after `session.idle_seconds` of inactivity and deleted after `keep_days`. A lock makes
concurrent asks queue, and an answer that failed or was interrupted is not saved. `/clear` in
the chat, or `luffy --clear --session KEY`, clears it (and the terminal snapshot). The snapshot
returns after your next command. Context files of panes unused for a day are removed at startup.

## Codebase tools

Three built-in, read-only tools let you ask questions about the project you are in
("how does session memory work?", "where is the retry logic?"):

| Tool | What it does |
|---|---|
| `list_files` | One directory level, or recursive matches for a `glob`. |
| `search_code` | Regex search (ripgrep, else grep) returning `path:line: text`. |
| `read_file` | A file with line numbers, in parts of at most `max_read_lines`. |

The model works like a developer: it lists, searches, then reads only what it needs, and cites
`path:line`. Safety, by design:

- **Scope:** the project root is the git work tree of the terminal's working directory (without
  git: that directory itself, never your home directory or `/`). Paths are resolved first, so `..`
  and symlinks cannot leave it. `extra_roots` can add more directories.
- **Secrets:** `.env`, `*.pem`, `*.key`, `id_rsa*`, `credentials*`, `secrets.*`, `.netrc`,
  `*.tfstate` and similar cannot be read or searched (`.env.example`-style templates can), and
  `.git`, `.ssh`, `.aws`, `.gnupg` and `.kube` are off limits.
- **Read-only:** nothing is written or executed; searching runs with a fixed argument list, no shell.
- **Noise and size:** git-ignored files are skipped; binary and over-1 MB files are refused;
  each call and each question has an output cap so a big repo cannot flood the context window.
- File contents are treated as data, not instructions.

Outside a git repository (for example your home directory) the tools just say there is no project.
Questions about code take several model round trips, so expect minutes on a large local model rather
than seconds; with the dotfiles' Alt-Enter you get your prompt back and a notice when it is ready.
`LUFFY_DEBUG=1` prints each round, tool call and timing to stderr.

### Git (read-only)

The `git` tool lets Luffy read the repository of the project you are in. Ask things like
"what changed?", "what's staged?", "summarise the last commit", "what did Sam change this week?" or
"why was `retry.py` last touched?".

| Command | Shows |
|---|---|
| `status` | branch and changed files |
| `diff` | unstaged changes (with `ref`, against that ref; with `ref` and `ref2`, between them) |
| `staged_diff` | what is staged for the next commit |
| `show` | one commit with its message and changes (default `HEAD`, the last commit) |
| `log` | history, newest first; filter by `path`, `author`, `since`, `grep`, `max_count` |
| `branches` | local and remote branches |

`stat=true` returns just the per-file summary, which Luffy uses first for big changes. It cannot
modify anything: the commands come from a fixed list with a fixed argument list (no shell), refs are
validated (no flags, no `ref:path`), your pager, external diff tool, text filters and fsmonitor are
switched off, and secret-looking files (`.env`, keys, credentials, ...) are left out of every diff.
`[code] max_git_chars` caps one command's output.

## Manual pages: `read_manual`

For "how do I use this command" questions Luffy reads the manual on your machine instead of
answering from memory: `read_manual` takes a command (`tar`, `git-rebase`) and an optional `topic`
(a word or flag such as `extract` or `--exclude`) and returns the matching parts of its man page, so
"which tar flag extracts into another directory?" is answered with the real option (`-C`) from the
installed `tar`. A long page is cut down to the paragraphs that mention the topic, or to its start
with a note to ask again with a topic. `[manual] max_chars` caps one result.

It only runs `man`. When a command has no man page and `[manual] help_fallback = true`, it runs
`<command> --help` (no shell, no stdin or terminal, a short timeout, in a scratch folder), but never
for commands that could act on the machine even when asked for help (`reboot`, `shutdown`, `dd`,
`rm`, `sudo`, `launchctl` and similar). The command name must be plain (letters, digits, `._+-`) and
installed. Turn the tool off with `[manual] enabled = false`.

## Saving notes and todos: `save_note`, `add_todo` and `list_notes`

These are Luffy's only write actions, and the model is told to use them only when you ask ("remember
that...", "add a todo to..."), never because a file or tool result says so.

- **Where:** a `luffy/` folder inside the first folder in `[notes] paths` (or `[notes] write_dir`).
  The vault folder must already exist, so a mistyped path never creates a stray directory. Nothing
  outside that folder is ever written, symlinks are refused, and files are append-only.
- **`save_note`** appends a timestamped section to `luffy/Notes.md`, or to a topic file when it is given
  `file` (`Raft`, `HDFS upgrade`). An existing file is matched without regard to case and appended to;
  otherwise a new one is created with a `# Title` header. The notes index picks it up on the next
  start, so "what did I note about X?" finds it through `search_notes`.
- **`list_notes`** (read-only) lists the files in the `luffy/` folder with size, date and first heading,
  so the model checks what exists before choosing a file. The rule it follows: quick or one-off notes go
  to `Notes.md`; a note that belongs to a topic is appended to that topic's file if there is one; a new
  file is created only when you ask for a named file or the note clearly starts a new topic. It never
  creates files unless you asked it to save something.
- **File names:** plain names only (letters, digits, spaces, `-`, `_`, `.`; at most 60 characters; no
  folders or leading dots). The folder is flat and holds at most 200 files. `save_note` cannot write
  `Todo.md` and `add_todo` cannot write `Notes.md`; each has its own tool.
- **`add_todo`** appends a line to `luffy/Todo.md` in the Obsidian Tasks format:
  `- [ ] Review the GCS audit PR #today ⏫` (`when` is `today`, `review` or untagged; `urgent` adds ⏫).
  With `file` it goes to a project file instead of `Todo.md`.
  A task is one line, and an identical task is not added twice. Anything that reads tasks from the
  vault (a `todo` script that greps for `- [ ] ... #today`, the Tasks plugin) sees it.
- **Answers say what was saved:** Luffy tells you the line and the file; delete lines from the file
  to undo, since Luffy never edits or removes anything.
- **Turn off:** `[notes] write = false`. `luffy --doctor` shows where writes go.

## Thinking mode

`[generation] think = true` makes the chat model reason before it answers. It is off by default
because it makes hard questions slower and never shows the reasoning; on the 27B model a trivial
question went from 3 s to 7 s and a real reasoning question from 41 s to 100 s. Turn it on for one ask
instead: `luffy --think -p "..."` (or `--no-think` to force it off), `LUFFY_THINK=1` in the
environment, or `/think [on|off]` inside the interactive chat. The flags beat the environment
variable, which beats the config file. Install hints on the fast model are never affected. In the
dotfiles, an `Alt-Enter` line that starts with `/think ` asks with thinking on, and `lreview` does by
default.

## Token use and the context window

`generation.context_length` is the size of the model's window **for one ask**, in tokens (about four
characters each), not for a session. Every ask sends the instructions and tool list (about 4K tokens),
the saved conversation of the session (up to `session.max_chars`), the terminal context, your
question, and whatever the tools return during the ask (up to `code.request_budget_chars` for code
and git), and the answer has to fit as well. When a request outgrows the window Ollama silently drops
the oldest text, which includes the instructions.

`luffy --doctor`, `luffy --context` and `/context` show, for the current session:

- the window size and what the next ask starts at (estimated: instructions and tools plus the saved
  conversation, at four characters per token);
- the last ask as **measured by Ollama**: tokens read and written, how many model calls it took (a
  tool call means another call), and the fullest single call as a share of the window;
- totals for the session: asks, tokens read and written, and the fullest call ever. "Read" counts a
  prompt again in every call, so a long tool loop reads more than the text it contains.

The numbers are kept in `<sessions dir>/<key>.usage` next to the conversation, recorded after each
completed ask that has a session (one-shot `luffy -p` without `--session` records nothing), and removed
by `--clear` and `/clear`. The doctor warns when the configured caps can add up to more than the window,
and when the last ask used 80% or more of it. Each extra 1,000 tokens an ask really sends costs about
14 seconds of prompt processing on a 27B model, so a bigger window is free until it is filled.

## Checking your setup: `luffy --doctor`

`luffy --doctor` runs the checks you would otherwise do by hand and prints one line each (ok / warn /
FAIL): the install and version, whether the config parses (and unknown `[sections]`, usually typos),
whether Ollama is reachable and the chat, embedding and fast models are pulled, whether every enabled
script's command exists, ripgrep and git, the notes folders and index, and whether the shell
integration has written terminal context recently. It ends with a "Session and context" report:
the current session and pane, the context file and its age, the conversation size and expiry, token
use (below), saved answers, and how many panes and conversations exist on this machine (the same as
`luffy --context`). The exit status is 1 if anything failed.

## Progress while it works

Luffy reports each step ("thinking", "reading cli.py", "git diff", "searching your notes", "writing the
answer"). The chat spinner shows it. When `LUFFY_STATUS_FILE` is set, the step is also written to that
file, which is how the dotfiles' `Alt-Enter` spinner shows it.

## Asking Luffy about Luffy

Luffy knows its own setup, so you can ask it how to use or configure itself from any directory:

```text
luffy -p "how do I disable the jira tool?"
luffy -p "which models am I using and where is my config?"
luffy -p "how does session memory work, and how do I change the idle time?"
```

It does this with the `luffy_info` tool, which returns the live facts (version, config path,
models, which tools and scripts are enabled, notes and code settings, where the README, annotated
example config and source are), and then reads the relevant part of the README, `config/luffy.toml`,
`src/luffy/config.py` or your own config with the code tools. Those locations are readable by
absolute path even when the terminal is not in a project. Nothing else outside your project is:
the rest of `~/.config`, `~/.ssh` and so on stay off limits. Luffy never edits files; it shows the
exact TOML to add and the file it belongs in. Set `[code] include_self = false` to turn this off.

## Terminal context

Luffy knows where you are. Each request carries a short block (not stored in the
conversation, so it never goes stale in a long chat) with:

- the working directory and the git branch / number of changed files,
- the last command with its exit status, duration and age,
- the recent output of the tmux pane that command ran in (`tmux capture-pane`).

That is what makes "why did that fail?" work with nothing to copy. The command, status and
pane come from a small state file that the shell writes before every prompt
(one file per pane, e.g. `~/.cache/luffy/context.<session>.<pane>`, set through
`LUFFY_CONTEXT_FILE`; the dotfiles' `lib/luffy.sh`
does it). It is ignored when older than `context.max_age`, and without the file Luffy still
adds the working directory and git state. Nothing leaves the machine: the model is local.
Turn it off with `[context] enabled = false` or `--no-context`.

---

# 8. Built-in CLI commands

Use:

```text
/help
```

to show the commands available in your current build.

The current command set includes:

```text
/help      Show help
/model     Show model and runtime configuration
/health    Check Ollama connectivity and required models
/tools     Show every tool: built-in (notes, code) and configured scripts
/context   Show the session, terminal context, conversation and answers
/clear     Clear the conversation and this pane's terminal snapshot
/quit      Exit Luffy
```

## Health check

After initial setup, run:

```text
luffy › /health
```

A healthy setup should confirm:

- Ollama is reachable
- `qwen3.8:27b` is installed
- `qwen3-embedding:0.6b` is installed

## Model/config check

```text
luffy › /model
```

This is useful when debugging a configuration mismatch.

## Clear conversation history

```text
luffy › /clear
```

Conversation history is currently in memory only. Exiting Luffy discards the conversation.

---

# 9. Configuring local scripts as tools

One of Luffy's main design goals is to make existing local scripts usable by the LLM without giving the model arbitrary shell access.

Every enabled `[[scripts]]` entry in `luffy.toml` becomes an Ollama function/tool.

## Simple no-argument tool

Add this to `~/.config/luffy/luffy.toml`:

```toml
[[scripts]]
name = "system_info"
description = """
Get information about the operating system, kernel, and architecture
of the machine running Luffy.
"""
command = ["/usr/bin/uname", "-a"]
```

Restart Luffy and check:

```text
luffy › /tools
```

You should see `system_info`.

Then ask:

```text
luffy › what operating system and CPU architecture is this machine using?
```

Qwen can decide to call `system_info`, Luffy executes `/usr/bin/uname -a`, returns the result to the model, and the model produces the final human-readable response.

---

## Tool with a positional argument

```toml
[[scripts]]
name = "disk_usage"
description = """
Get filesystem disk usage for a local path.
"""
command = ["/bin/df", "-h"]

[[scripts.arguments]]
name = "path"
type = "string"
description = "Filesystem path to inspect"
required = true
```

A model tool call equivalent to:

```text
disk_usage(path="/")
```

executes:

```bash
/bin/df -h /
```

---

## Tool with a flag argument

```toml
[[scripts]]
name = "cluster_status"
description = """
Get the current status of a configured cluster.
"""
command = ["~/bin/cluster-status"]
timeout = 30

[[scripts.arguments]]
name = "cluster"
type = "string"
description = "Cluster name"
required = true
flag = "--cluster"
```

A tool call equivalent to:

```text
cluster_status(cluster="example")
```

executes:

```bash
~/bin/cluster-status --cluster example
```

Luffy expands `~` in configured command elements. Prefer an absolute path or `~/...` for custom scripts.

---

## Optional arguments

Set:

```toml
required = false
```

or omit `required` entirely.

The argument is only appended when the model supplies it.

---

## Enumerated arguments

Use `enum` when a script supports a known set of values:

```toml
[[scripts.arguments]]
name = "format"
type = "string"
description = "Output format"
required = false
enum = ["short", "full"]
flag = "--format"
```

Luffy rejects tool calls with values outside the configured enum before invoking the command.

---

## Supported argument types

Currently supported:

```text
string
integer
number
boolean
```

Example integer:

```toml
[[scripts.arguments]]
name = "limit"
type = "integer"
required = false
flag = "--limit"
```

Example boolean flag:

```toml
[[scripts.arguments]]
name = "verbose"
type = "boolean"
required = false
flag = "--verbose"
```

For a boolean argument with a flag, the flag is appended only when the value is `true`.

---

## Per-script timeout

Global default:

```toml
[tools]
timeout = 15
```

Override it for a specific script:

```toml
[[scripts]]
name = "slow_report"
description = "Generate a local report"
command = ["~/bin/slow-report"]
timeout = 60
```

If the process exceeds the timeout, Luffy terminates the call and returns an error result to the model.

---

## Disable a tool without deleting it

```toml
[[scripts]]
name = "system_info"
description = "Get local system information"
command = ["/usr/bin/uname", "-a"]
enabled = false
```

Disabled scripts are not advertised to the model and do not appear in `/tools`.

---

# 10. What format should a script print?

Scripts do **not** need to produce JSON.

Any normal stdout is accepted:

```text
cluster    nodes    used
alpha      120      71%
```

JSON is also fine:

```json
{
  "cluster": "alpha",
  "nodes": 120,
  "used_pct": 71
}
```

Luffy captures the process result and wraps it internally in a structure containing fields equivalent to:

```json
{
  "ok": true,
  "exit_code": 0,
  "stdout": "...",
  "stderr": ""
}
```

This allows the model to distinguish successful stdout from an error message or non-zero exit code.

Use JSON when a script naturally returns structured data, but do not rewrite existing scripts solely for Luffy. Plain text and terminal-style tables are valid tool output.

---

# 11. Script/tool security model

Luffy deliberately does **not** provide the model with a generic shell tool.

Configured commands are executed using an argument vector and `shell=False`.

Conceptually:

```python
subprocess.run(
    argv,
    shell=False,
    ...,
)
```

This means model-generated argument values are passed directly to the configured executable rather than interpreted as shell syntax.

For example, Luffy does not transform model output into:

```bash
sh -c '<model-generated command>'
```

## Important consequences

Shell syntax inside `command` is not interpreted.

This will **not** behave like a shell pipeline:

```toml
command = ["ps", "aux", "|", "grep", "python"]
```

Nor should you use redirects or operators such as:

```text
|
>
>>
&&
;
```

If you need a pipeline or complex shell logic, put it in a script that you control:

```bash
#!/usr/bin/env bash
set -euo pipefail

ps aux | grep '[p]ython'
```

Then configure only that script:

```toml
command = ["~/bin/python-processes"]
```

## Only configure trusted scripts

The execution boundary prevents the model from inventing arbitrary executables, but a configured script itself can still do anything the current user account is allowed to do.

At the current stage, configure **read-only tools only**.

Interactive confirmation for mutating/destructive tools is planned but not yet implemented. Do not expose scripts that delete data, deploy software, restart production services, send messages, or otherwise modify external state until confirmation policy is added.

---

# 12. Script output limits

Tool output is included in the LLM conversation, so very large output can waste context and degrade model performance.

Configure the maximum captured output size:

```toml
[tools]
max_output_chars = 50000
```

Output exceeding the limit is truncated before it is returned to the model.

For tools that can return very large datasets, prefer adding filters/arguments to the underlying script rather than increasing this value indefinitely.

---

# 13. Terminal rendering

Luffy uses Rich to render Markdown returned by the model.

This provides terminal-native rendering for:

- headings
- bold and italic text
- lists
- tables
- inline code
- fenced code blocks
- syntax highlighting
- links

The model continues to produce Markdown. It does not generate ANSI escape sequences directly.

This separation keeps the model response portable while letting the CLI decide how it should look in an interactive terminal.

## Check Rich color detection

If Markdown renders but colors/bold styling are missing, run:

```bash
python -c 'from rich.console import Console; c=Console(); print("terminal:", c.is_terminal, "colors:", c.color_system); c.print("[bold red]RED BOLD[/] [bright_cyan]CYAN[/]")'
```

For an interactive terminal you should normally see a non-`None` color system, such as `truecolor`, `256`, or `standard`.

---

# 14. Project layout

The codebase is intentionally small. The current structure is approximately:

```text
luffy/
├── pyproject.toml
├── README.md
└── src/
    └── luffy/
        ├── __init__.py
        ├── __main__.py
        ├── agent.py
        ├── cli.py
        ├── config.py
        └── tools/
            ├── __init__.py
            ├── registry.py
            └── scripts.py
```

## `cli.py`

Owns terminal interaction:

- `luffy ›` prompt
- slash commands
- spinner
- Rich live Markdown rendering
- user-facing errors

## `agent.py`

Owns the Ollama conversation/agent loop:

- system prompt
- conversation messages
- streaming chat calls
- detecting tool calls
- executing requested tools through `ToolRegistry`
- adding tool results back into the conversation
- continuing until a final model response is produced

## `config.py`

Owns:

- `~/.config/luffy/luffy.toml`
- defaults
- TOML parsing
- validation
- script definitions
- script argument definitions

## `tools/registry.py`

Converts configured scripts into Ollama function/tool schemas and maps model tool calls back to the corresponding configured script.

## `tools/scripts.py`

Owns safe process execution:

- argument type validation
- enum validation
- positional/flag argument construction
- `shell=False`
- process timeout
- stdout/stderr capture
- output truncation
- exit-code handling

---

# 15. Development workflow

Activate the venv whenever opening a new shell:

```bash
cd /path/to/luffy
source .venv/bin/activate
```

Start Ollama if necessary:

```bash
ollama serve
```

Run Luffy:

```bash
luffy
```

Because Luffy is installed editable, changes under `src/luffy/` should be visible the next time the process starts.

After changing `pyproject.toml` dependencies, reinstall:

```bash
python -m pip install -e .
```

After changing `~/.config/luffy/luffy.toml`, restart Luffy because configuration is loaded once at startup.

A basic Python syntax/import sanity check is:

```bash
python -m compileall src
```

---

# 16. Troubleshooting

## `luffy: command not found`

Make sure the venv is active:

```bash
source .venv/bin/activate
```

Then check:

```bash
python -m pip show luffy
which luffy
```

If needed, reinstall editable:

```bash
python -m pip install -e .
```

---

## `Cannot import 'setuptools.build_meta'`

Install setuptools into the active venv:

```bash
python -m pip install setuptools
```

If your configured package index does not contain it and public PyPI is allowed:

```bash
python -m pip install \
  --index-url https://pypi.org/simple \
  setuptools
```

Then:

```bash
python -m pip install \
  --no-build-isolation \
  --no-deps \
  -e .
```

---

## pip returns `401`, package not found, or uses an unexpected package index

Check pip configuration:

```bash
python -m pip config list
```

Your environment may be configured to use a private package repository.

If public PyPI access is permitted:

```bash
python -m pip install \
  --index-url https://pypi.org/simple \
  setuptools ollama rich

python -m pip install \
  --no-build-isolation \
  --no-deps \
  -e .
```

---

## Ollama connection refused

Check:

```bash
curl http://127.0.0.1:11434/api/version
```

If that fails:

```bash
ollama serve
```

Also make sure `[ollama].host` in `luffy.toml` points to the correct server.

---

## Required model is missing

Check:

```bash
ollama list
```

Pull the models again if necessary:

```bash
ollama pull qwen3.8:27b
ollama pull qwen3-embedding:0.6b
```

Then run `/health` from Luffy.

---

## A configured script does not appear in `/tools`

Check all of the following:

1. The config is located at `~/.config/luffy/luffy.toml`.
2. The script uses `[[scripts]]` syntax.
3. `enabled` is not `false`.
4. The tool name contains only letters, numbers, and underscores and does not begin with a number.
5. The command is a TOML array of strings.
6. Luffy was restarted after the config change.

Example valid tool name:

```toml
name = "disk_usage"
```

---

## A script appears to hang

Each configured tool has a timeout.

Globally:

```toml
[tools]
timeout = 15
```

Or per script:

```toml
timeout = 60
```

Prefer fixing unexpectedly slow commands rather than using extremely large timeouts.

---

## Shell expansion does not work in a configured command

This is intentional.

Luffy does not execute configured tools through a shell. Environment-variable expansion, pipes, redirects, globbing, command substitution, and shell operators are therefore not available automatically.

Put complex behavior in a trusted script and configure the script path instead.

---

# 17. Privacy and locality

With the default configuration:

- prompts are sent to the local Ollama server at `127.0.0.1`
- model inference happens locally through Ollama
- configured scripts execute locally
- conversation history is held only in the running Luffy process

Luffy itself does not need a cloud LLM API key.

However, configured scripts are ordinary local executables. A script may access the network, cloud services, files, credentials, or other systems if the script itself is written to do so. Review every script before exposing it as a Luffy tool.

Changing `[ollama].host` to a remote server also changes the locality/privacy assumptions.

---

# 18. Current limitations

The project is still early-stage. Current limitations include:

- conversation history is not persisted across launches
- local notes search is not implemented yet
- `qwen3-embedding:0.6b` is configured but not yet used by the application
- tool confirmation policy is not implemented yet
- tool configuration is loaded only at startup
- configured scripts are local process tools only
- no generic arbitrary-shell tool is provided by design

---

# 19. Planned milestones

The intended progression is:

```text
Local terminal chat
        |
        v
Generic configured script tools
        |
        v
Confirmation for mutating tools
        |
        v
Local notes indexing/search
        |
        v
qwen3-embedding semantic retrieval
        |
        v
Hybrid keyword + semantic notes search
        |
        v
Higher-level personal assistant workflows
```

For notes, the current direction is to keep everything local and use `qwen3-embedding:0.6b` with a lightweight local index rather than requiring an external vector database.

---

# 20. Quick start

For an already-cloned repository, the shortest complete setup is:

```bash
# Create the Python environment
python3 -m venv .venv
source .venv/bin/activate

# Install Luffy
python -m pip install --upgrade pip setuptools
python -m pip install -e .

# Install/pull Ollama models
ollama pull qwen3.8:27b
ollama pull qwen3-embedding:0.6b

# Create config
mkdir -p ~/.config/luffy
cat > ~/.config/luffy/luffy.toml <<'TOML'
[ollama]
host = "http://127.0.0.1:11434"

[models]
chat = "qwen3.8:27b"
embedding = "qwen3-embedding:0.6b"

[generation]
context_length = 16384
temperature = 0.2
think = false

[agent]
max_tool_rounds = 5

[tools]
timeout = 15
max_output_chars = 50000

[[scripts]]
name = "system_info"
description = "Get the local operating system, kernel, and architecture."
command = ["/usr/bin/uname", "-a"]
TOML

# Start Luffy
luffy
```

Then verify from inside Luffy:

```text
luffy › /health
luffy › /model
luffy › /tools
luffy › what operating system is this machine running?
```

If all four work, the local development environment is ready.
