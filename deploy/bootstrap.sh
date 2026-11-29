#!/usr/bin/env bash
# Fresh install without gh: clone over https and run install.sh. Run as the normal user (pi), not as root:
#   curl -fsSL https://raw.githubusercontent.com/matthiaseinig/digital-annax-scoreboard/main/deploy/bootstrap.sh | bash
# Another folder or repository: STADIONUHR_DIR=... STADIONUHR_REPO=... (default ~/StadionUhr).
set -euo pipefail

REPO="${STADIONUHR_REPO:-https://github.com/matthiaseinig/digital-annax-scoreboard.git}"
DIR="${STADIONUHR_DIR:-$HOME/StadionUhr}"

if [ "$(id -u)" -eq 0 ]; then
  echo "Bitte als normaler Benutzer (pi) starten, nicht mit sudo." >&2
  exit 1
fi

sudo apt-get update -qq
sudo apt-get install -y -qq git curl

if [ -d "$DIR/.git" ]; then
  echo "== $DIR exists, updating it"
  if git -C "$DIR" symbolic-ref -q HEAD > /dev/null; then
    git -C "$DIR" pull --ff-only
  else
    # Detached HEAD: the updater installed a release tag. "git pull" cannot work there; go to the newest
    # v<major>.<minor>[.<patch>] tag of the remote, or to origin/main when there is no release tag.
    GIT_TERMINAL_PROMPT=0 git -C "$DIR" fetch --force --tags --prune origin
    latest="$(git -C "$DIR" tag -l 'v*' --sort=-v:refname | grep -E '^v[0-9]+(\.[0-9]+)+$' | head -n 1 || true)"
    git -C "$DIR" checkout -q --detach "${latest:-origin/main}"
    echo "== Now at ${latest:-origin/main} ($(git -C "$DIR" rev-parse --short HEAD))"
  fi
else
  echo "== Clone $REPO"
  # no password prompt: a repository that asks for a login fails at once with a clear message
  if ! GIT_TERMINAL_PROMPT=0 git clone "$REPO" "$DIR"; then
    echo "Klonen fehlgeschlagen (keine Verbindung zu GitHub, oder das Repository verlangt eine Anmeldung):" >&2
    echo "  siehe docs/INSTALL.md#5-bootstrap-get-the-code-and-install und Abschnitt 14 (Fehlersuche)." >&2
    exit 1
  fi
fi

cd "$DIR"
exec ./deploy/install.sh
