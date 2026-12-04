#!/bin/sh
# Oresme one-step installer.   curl -fsSL https://raw.githubusercontent.com/atakanturg/oresme/main/scripts/install.sh | sh   or, from a clone:   sh scripts/install.sh
# Needs Python 3.11+. Uses `uv tool install` if uv exists, else `pipx install`, else a private venv in $ORESME_HOME (default ~/.oresme) with a shim in ~/.local/bin.
# Then runs `oresme setup` (links your AI tool; skipped when there is no terminal) and `oresme doctor`.
# Environment: ORESME_SRC (local path or git URL; default: the clone this script is in, else $ORESME_REPO_URL, else the public repository), ORESME_EXTRAS (default "cad"; "" for none),
#              ORESME_INSTALLER (uv|pipx|venv, to force one), ORESME_HOME, ORESME_NO_SETUP=1 (skip setup and doctor).
set -eu
say() { printf '%s\n' "$*"; }
die() { printf 'oresme install: %s\n' "$*" >&2; exit 1; }
HOME_DIR="${ORESME_HOME:-$HOME/.oresme}"; EXTRAS="${ORESME_EXTRAS-cad}"; BIN="$HOME/.local/bin"
# --- source
SRC="${ORESME_SRC:-}"
if [ -z "$SRC" ]; then
  here=$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)
  if [ -n "$here" ] && [ -f "$here/../pyproject.toml" ] && grep -q '^name = "oresme"' "$here/../pyproject.toml" 2>/dev/null; then SRC=$(cd "$here/.." && pwd)
  else SRC="git+${ORESME_REPO_URL:-https://github.com/atakanturg/oresme.git}"; fi   # piped from the web: install from the public repository
fi
SPEC="$SRC"; [ -n "$EXTRAS" ] && SPEC="$SRC[$EXTRAS]"
# --- python >= 3.11
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then PY=$(command -v "$c"); break; fi
done
[ -n "$PY" ] || die "Python 3.11 or newer is required (found none). Install it from python.org or your package manager, then run this again."
say "Using $PY ($("$PY" -c 'import sys; print(".".join(map(str, sys.version_info[:3])))'))"
# --- install
WANT="${ORESME_INSTALLER:-}"
if [ -z "$WANT" ]; then if command -v uv >/dev/null 2>&1; then WANT=uv; elif command -v pipx >/dev/null 2>&1; then WANT=pipx; else WANT=venv; fi; fi
say "Installing Oresme with $WANT from $SRC"
case "$WANT" in
  uv) command -v uv >/dev/null 2>&1 || die "uv not found"; uv tool install --force --python "$PY" "$SPEC" ;;
  pipx) command -v pipx >/dev/null 2>&1 || die "pipx not found"; pipx install --force --python "$PY" "$SPEC" ;;
  venv) mkdir -p "$HOME_DIR" "$BIN"; "$PY" -m venv "$HOME_DIR/venv"; "$HOME_DIR/venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
        "$HOME_DIR/venv/bin/python" -m pip install "$SPEC"; printf '#!/bin/sh\nexec "%s" "$@"\n' "$HOME_DIR/venv/bin/oresme" > "$BIN/oresme"; chmod +x "$BIN/oresme" ;;
  *) die "unknown installer: $WANT" ;;
esac
# --- find the command
export PATH="$BIN:$HOME/.local/share/uv/tools/oresme/bin:$PATH"
command -v oresme >/dev/null 2>&1 || die "installed, but 'oresme' is not on PATH. Add $BIN to PATH and run: oresme setup"
if [ "${ORESME_NO_SETUP:-}" = 1 ]; then say "Installed. Next: oresme setup && oresme doctor"; exit 0; fi
if [ -t 0 ] || [ -r /dev/tty ]; then oresme setup </dev/tty || say "Setup did not finish; run 'oresme setup' later."; else say "No terminal: run 'oresme setup' yourself."; fi
oresme doctor || say "Doctor reported problems above; each line says how to fix it."
say ""; say "Done. Try:  oresme new \"a desk lamp\""
case ":${ORIG_PATH:-$PATH}:" in *":$BIN:"*) : ;; *) say "If 'oresme' is not found in a new shell, add $BIN to your PATH." ;; esac
