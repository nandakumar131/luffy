#!/usr/bin/env bash
# Install (or update) Luffy on macOS or Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/nandakumar131/luffy/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/nandakumar131/luffy/main/install.sh | bash -s -- --update
#
# Luffy is installed into a private virtualenv, so it never touches the system
# Python, and the `luffy` command is a symlink in ~/.local/bin. Safe to re-run.
#
# Hacking on Luffy: clone the repo, change the code, and run ./install.sh from
# the clone. It then installs that checkout in editable mode, so further changes
# apply immediately. (Keep the clone: the install points at it.)
#
# Options:
#   --update   pull the latest source and reinstall (not for a clone you run
#              ./install.sh from: update that with git)
#
# Environment overrides:
#   LUFFY_REPO    git URL to clone (default: the public GitHub repo)
#   LUFFY_VENV    virtualenv location (default: ~/.local/share/luffy/venv)
#   LUFFY_PYTHON  python to build the venv with (default: first >= 3.11 found)
#
# pip uses whatever index and credentials your pip configuration says.
set -euo pipefail

DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/luffy"
BIN_DIR="${HOME}/.local/bin"
CONFIG_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/luffy/luffy.toml"

LUFFY_REPO="${LUFFY_REPO:-https://github.com/nandakumar131/luffy.git}"
LUFFY_VENV="${LUFFY_VENV:-${DATA_DIR}/venv}"
MANAGED_SRC="${DATA_DIR}/src"

die() {
	echo "luffy: $*" >&2
	exit 1
}

# The checkout this script lives in, if any (empty when piped from curl).
script_checkout() {
	local dir src="${BASH_SOURCE[0]:-}"
	[ -f "$src" ] || return 0 # piped from curl: no file, so not in a checkout
	dir=$(cd -- "$(dirname -- "$src")" 2>/dev/null && pwd) || return 0
	if [ -f "${dir}/pyproject.toml" ] && [ -d "${dir}/src/luffy" ]; then
		echo "$dir"
	fi
}

update=0
case "${1:-}" in
--update) update=1 ;;
"") ;;
-h | --help)
	echo "usage: install.sh [--update]"
	exit 0
	;;
*) die "unknown option: $1 (try --help)" ;;
esac

# Run from a clone: install that checkout (editable). Otherwise: managed clone.
LUFFY_SRC=$(script_checkout)
if [ -n "$LUFFY_SRC" ]; then
	managed=0
	EDITABLE=1
else
	managed=1
	EDITABLE=0
	LUFFY_SRC="$MANAGED_SRC"
fi

# Luffy needs Python 3.11+ (tomllib). macOS ships an older one, so look for a
# newer interpreter instead of trusting plain `python3`.
find_python() {
	local candidate
	for candidate in "${LUFFY_PYTHON:-}" python3.14 python3.13 python3.12 python3.11 python3; do
		[ -n "$candidate" ] || continue
		command -v "$candidate" >/dev/null 2>&1 || continue
		if "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
			command -v "$candidate"
			return 0
		fi
	done
	return 1
}

PYTHON=$(find_python) || die "Python 3.11 or newer not found.
       macOS:  brew install python
       Debian: sudo apt install python3 python3-venv
       Or point LUFFY_PYTHON at one."

# --- source ---------------------------------------------------------------
if [ "$managed" = 1 ]; then
	if [ ! -d "${LUFFY_SRC}/.git" ]; then
		command -v git >/dev/null 2>&1 || die "git is required to fetch Luffy"
		echo "cloning Luffy..."
		mkdir -p "$(dirname "$LUFFY_SRC")"
		git clone --quiet "$LUFFY_REPO" "$LUFFY_SRC" ||
			die "could not clone ${LUFFY_REPO} (set LUFFY_REPO to another URL)"
	elif [ "$update" = 1 ]; then
		echo "updating Luffy..."
		git -C "$LUFFY_SRC" pull --ff-only --quiet || die "could not update ${LUFFY_SRC}"
	fi
fi

# --- virtualenv + install ------------------------------------------------
if [ ! -x "${LUFFY_VENV}/bin/python" ]; then
	mkdir -p "$(dirname "$LUFFY_VENV")"
	"$PYTHON" -m venv "$LUFFY_VENV" || die "could not create a virtualenv.
       On Debian/Ubuntu install it with: sudo apt install python3-venv"
fi

pip_args=(--quiet --disable-pip-version-check)
if [ "$EDITABLE" = 1 ]; then
	pip_args+=(--editable "$LUFFY_SRC")
else
	pip_args+=(--upgrade "$LUFFY_SRC")
fi
echo "installing Luffy..."
"${LUFFY_VENV}/bin/python" -m pip install "${pip_args[@]}" ||
	die "pip install failed (check your pip index settings)"

# --- command on PATH -----------------------------------------------------
mkdir -p "$BIN_DIR"
ln -sf "${LUFFY_VENV}/bin/luffy" "${BIN_DIR}/luffy"

# --- starter config (never overwrites an existing one) -------------------
if [ ! -e "$CONFIG_FILE" ] && [ -f "${LUFFY_SRC}/config/luffy.toml" ]; then
	mkdir -p "$(dirname "$CONFIG_FILE")"
	cp "${LUFFY_SRC}/config/luffy.toml" "$CONFIG_FILE"
	echo "created ${CONFIG_FILE}: set [notes] paths to your vault"
fi

mode="installed"
[ "$EDITABLE" = 1 ] && mode="installed (editable, from ${LUFFY_SRC})"
echo "${mode}: $("${BIN_DIR}/luffy" --version)"
case ":${PATH}:" in
*":${BIN_DIR}:"*) ;;
*) echo "note: add ${BIN_DIR} to PATH to run 'luffy'" ;;
esac
