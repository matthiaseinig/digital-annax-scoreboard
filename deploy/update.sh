#!/usr/bin/env bash
# Install the version the admin page (or "stadionuhr update") chose, or recover from an interrupted install.
# Runs as root from stadionuhr-update.service (and, for recovery, from that unit's ExecStopPost and from
# stadionuhr.service's ExecStartPre). Git and pip run as the service user (runuser).
#
#   update.sh APPDIR USER                 install the target in APPDIR/data/update/target ("<sha> <ref>")
#   update.sh --recover APPDIR USER       after the update unit stopped: finish an interrupted install (roll back,
#                                         restart the service)
#   update.sh --recover-boot APPDIR USER  before the service starts (boot after a power cut): roll back an
#                                         interrupted install, do not restart (the service is starting anyway)
#   Both recoveries also remove the work folders of an install that a kill or a power cut left (no install runs then).
#
# ---- Threat model ---------------------------------------------------------------------------------------------
# The server runs as USER (pi). A panel or LAN client with the admin PIN can make the server write the target file
# and start this unit. On Raspberry Pi OS the user pi usually has passwordless sudo, so pi -> root is NOT a hard
# boundary: whoever runs code as pi can become root anyway. What this script guarantees regardless:
#  (a) Nothing a panel or LAN client can send makes root run code that is not a commit published on the remote in
#      the root-owned config (/etc/stadionuhr/update.conf, written by install-units.sh at install time, never read
#      from the repository config). Root asks the remote itself (git ls-remote, clean environment, cwd /) and
#      refuses unless the requested sha is exactly what the named ref (main or a v* tag) points to right now.
#      The only things root executes from the new version (deploy/install-units.sh and what it installs) are
#      copied out of the service user's repository as a git pack into a root-owned temporary repository, where git
#      recomputes every object id: a forged object in the pi-owned object store cannot pass as the published one.
#      Nothing is run from the working tree.
#      Limit: the venv and the app itself are pi's (pip runs as pi, the service runs as pi), so a malicious local pi
#      can of course run whatever it wants AS PI, and with sudo as root. This script does not try to defend against
#      someone who already controls pi; it makes sure the update path does not hand root to a LAN client.
#  (b) A failed or interrupted install ends with a working service: every failure rolls back to the previous
#      commit; the previous commit and a backup of the system files are recorded in a root-owned journal before
#      anything changes; a TERM (unit timeout) rolls back; a power cut or kill is rolled back by --recover /
#      --recover-boot before the app starts again.
#  (c) Root never follows a pi-controlled path: everything inside APPDIR (target, status, log, repository, venv) is
#      read and written only through runuser as USER. Root's own files live in /var/lib/stadionuhr/update (0700),
#      /run and a temporary folder inside it.
# Environment overrides (SU_DESTDIR, SU_PORT, SU_HEALTH_SECONDS) exist for the tests; the units unset them.
#
# Reason codes in status.json: ok, bad_target, no_config, not_published, fetch_failed, verify_failed,
# checkout_failed, pip_failed, units_failed, health_failed, clock_running, game_on_board, aborted, interrupted.
# States: running, ok, rolled_back (the old version runs again), failed (nothing works), postponed (clock running or a
# game on the board).
set -uo pipefail

MODE=install
case "${1:-}" in
  --recover) MODE=recover; shift ;;
  --recover-boot) MODE=recover-boot; shift ;;
esac
APP="${1:?usage: update.sh [--recover|--recover-boot] APPDIR USER}"
APPUSER="${2:?usage: update.sh [--recover|--recover-boot] APPDIR USER}"
DESTDIR="${SU_DESTDIR:-}"
CONF="$DESTDIR/etc/stadionuhr/update.conf"
ROOTSTATE="$DESTDIR/var/lib/stadionuhr/update"
JOURNAL="$ROOTSTATE/journal"
BACKUP="$ROOTSTATE/backup"
LOCK="$DESTDIR/run/stadionuhr-update.lock"
STATE="$APP/data/update"
STATUS="$STATE/status.json"
LOG="$STATE/update.log"
PORT="${SU_PORT:-8080}"
HEALTH_SECONDS="${SU_HEALTH_SECONDS:-30}"
# Inner timeouts. Their sum (worst case: forward and back pip) stays below TimeoutStartSec in
# stadionuhr-update.service; tests/test_update_sh.py pins that.
LSREMOTE_TIMEOUT=60
FETCH_TIMEOUT=180
VERIFY_TIMEOUT=120
PIP_TIMEOUT=600
# Everything install-units.sh writes as root. Backed up before it runs, restored on rollback.
SYSFILES=(
  /etc/systemd/journald.conf.d/stadionuhr.conf
  /etc/systemd/system/stadionuhr-logsync.service
  /etc/systemd/system/stadionuhr-logsync.timer
  /etc/logrotate.d/stadionuhr
  /etc/systemd/system/stadionuhr.service
  /etc/systemd/system/stadionuhr-update.service
  /etc/systemd/system/stadionuhr-update-check.service
  /etc/systemd/system/stadionuhr-update-check.timer
  /usr/local/lib/stadionuhr/update.sh
  /etc/polkit-1/rules.d/50-stadionuhr.rules
  /usr/local/lib/stadionuhr/netpin-helper
  /etc/systemd/system/stadionuhr-netpin-boot.service
  /etc/sudoers.d/stadionuhr-netpin
)

cd / || exit 1
# Root's private files are made 0700/0600 explicitly (install -d -m 700, mktemp); everything else (units, the
# service user's checkout) gets normal modes.
umask 022

[[ "$APP" =~ ^/[A-Za-z0-9._/-]+$ && "$APP" != *..* ]] || { echo "bad app dir" >&2; exit 2; }
[[ "$APPUSER" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo "bad user" >&2; exit 2; }

as_user() { runuser -u "$APPUSER" -- "$@"; }
# git in the service user's repository: always as that user, never a hook or fsmonitor.
git_() {
  as_user env GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/bin/true \
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false -C "$APP" "$@"
}
# git as root: clean environment, no system config, cwd /, never inside the service user's repository.
RGIT=(env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C GIT_CONFIG_NOSYSTEM=1
  GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/bin/true GIT_NO_REPLACE_OBJECTS=1 git)
rgit() { (cd / && "${RGIT[@]}" "$@"); }

STARTED="$(date +%s)"
OLD="" NEW="" OLD_REF="" URL="" WORK="" TEE_PID=""
UNITS_BACKUP=0 PIP_TOUCHED=0
FINAL=0 OWN=0   # OWN: this run holds the lock and owns status.json

write_status() { # state reason
  local fin="null"
  [ "$1" = running ] || fin="$(date +%s)"
  printf '{"state":"%s","reason":"%s","from":"%s","to":"%s","started_at":%s,"finished_at":%s}\n' \
    "$1" "$2" "${OLD:0:7}" "${NEW:0:7}" "$STARTED" "$fin" | as_user tee "$STATUS" > /dev/null
}

finish() { # state reason
  FINAL=1
  write_status "$1" "$2"
  [ "$1" = running ] || { rm -f "$JOURNAL"; sync; }   # power is cut to switch off: nothing may sit in the cache
  echo "== Result: $1 ($2)"
  [ "$1" = ok ]
}

start_log() { # tee mode: "" (new log) or -a (append)
  as_user mkdir -p "$STATE"
  if [ -n "${1:-}" ]; then exec > >(as_user tee -a "$LOG") 2>&1; else exec > >(as_user tee "$LOG") 2>&1; fi
  TEE_PID=$!
}

cleanup() {
  [ "$FINAL" = 1 ] || [ "$OWN" = 0 ] || [ "$MODE" != install ] || write_status failed aborted
  [ -n "$WORK" ] && rm -rf "$WORK"
  if [ -n "$TEE_PID" ]; then exec 1>&- 2>&-; wait "$TEE_PID" 2> /dev/null; fi
}

# ---- root-owned journal ------------------------------------------------------------------------------------------
journal_write() {
  local tmp
  install -d -m 700 "$ROOTSTATE"
  tmp="$(mktemp "$ROOTSTATE/journal.XXXXXX")" || return 1
  printf 'OLD=%s\nOLD_REF=%s\nNEW=%s\nUNITS_BACKUP=%s\nPIP_TOUCHED=%s\n' \
    "$OLD" "$OLD_REF" "$NEW" "$UNITS_BACKUP" "$PIP_TOUCHED" > "$tmp" && mv -f "$tmp" "$JOURNAL" \
    && sync   # on disk before the first change it protects (ext4 delayed allocation can leave a new file empty)
}

journal_read() {
  local k v
  [ -f "$JOURNAL" ] && [ ! -L "$JOURNAL" ] || return 1
  OLD="" OLD_REF="" NEW="" UNITS_BACKUP=0 PIP_TOUCHED=0
  while IFS='=' read -r k v; do
    case "$k" in
      OLD) OLD="$v" ;; OLD_REF) OLD_REF="$v" ;; NEW) NEW="$v" ;;
      UNITS_BACKUP) [ "$v" = 1 ] && UNITS_BACKUP=1 ;; PIP_TOUCHED) [ "$v" = 1 ] && PIP_TOUCHED=1 ;;
    esac
  done < "$JOURNAL"
  [[ "$OLD" =~ ^[0-9a-f]{40}$ && "$NEW" =~ ^[0-9a-f]{40}$ ]] || return 1
  [ -z "$OLD_REF" ] || valid_branch "$OLD_REF" || return 1
}

valid_branch() { [[ "$1" =~ ^[A-Za-z0-9._/-]+$ && "$1" != -* && "$1" != *..* ]]; }

# ---- root-owned config: the only source of the remote URL -------------------------------------------------------
read_conf() {
  local k v perms
  [ -f "$CONF" ] && [ ! -L "$CONF" ] || return 1
  [ "$(stat -c %u "$CONF")" = "$(id -u)" ] || return 1
  perms="$(stat -c %a "$CONF")"
  (( (8#$perms & 8#022) == 0 )) || return 1
  while IFS='=' read -r k v; do
    [ "$k" = REMOTE_URL ] && URL="$v"
  done < "$CONF"
  [[ "$URL" =~ ^(https://[A-Za-z0-9._~%/:@+-]+|/[A-Za-z0-9._/+-]+)$ ]]
}

# The sha the remote's ref points to right now (the commit for an annotated tag), asked by root.
remote_sha() { # refname
  local out sha ref best=""
  out="$(cd / && timeout "$LSREMOTE_TIMEOUT" "${RGIT[@]}" ls-remote -- "$URL" "$1" "$1^{}")" || return 1
  while IFS=$'\t' read -r sha ref; do
    [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || continue
    if [ "$ref" = "$1^{}" ]; then best="$sha"; elif [ "$ref" = "$1" ] && [ -z "$best" ]; then best="$sha"; fi
  done <<< "$out"
  [ -n "$best" ] && printf '%s\n' "$best"
}

# ---- copy deploy/ of the verified commit into a root-owned folder ------------------------------------------------
# The objects come from the pi-owned repository as a pack; index-pack in a root-owned repository recomputes every
# object id, so only the genuine commit NEW and its genuine deploy/ tree can be found under their ids.
extract_deploy() { # sha -> $WORK/src/deploy
  local v="$WORK/v.git" src="$WORK/src" entry meta path mode type sha
  rgit init -q --bare "$v" || return 1
  { printf '%s\n' "$1"; git_ rev-parse "$1^{tree}"; git_ ls-tree -r -t "$1" -- deploy | awk '{print $3}'; } \
    | git_ pack-objects --stdout -q \
    | timeout "$VERIFY_TIMEOUT" "${RGIT[@]}" --git-dir="$v" index-pack --stdin > /dev/null || return 1
  [ "$(rgit --git-dir="$v" cat-file -t "$1")" = commit ] || return 1
  rgit --git-dir="$v" ls-tree -r -z "$1" -- deploy > "$WORK/tree" || return 1
  while IFS= read -r -d '' entry; do
    meta="${entry%%$'\t'*}" path="${entry#*$'\t'}"
    read -r mode type sha <<< "$meta"
    [[ "$path" =~ ^deploy(/[A-Za-z0-9._-]+)+$ && "/$path/" != */../* && "/$path/" != */./* ]] || return 1
    [ "$type" = blob ] && [[ "$mode" =~ ^(100644|100755)$ ]] || return 1
    mkdir -p "$src/$(dirname "$path")" || return 1
    rgit --git-dir="$v" cat-file blob "$sha" > "$src/$path" || return 1
    if [ "$mode" = 100755 ]; then chmod 755 "$src/$path"; else chmod 644 "$src/$path"; fi
  done < "$WORK/tree"
  [ -f "$src/deploy/install-units.sh" ] && [ -x "$src/deploy/install-units.sh" ]
}

# ---- system files written by install-units.sh --------------------------------------------------------------------
backup_system() {
  local i=0 f
  rm -rf "$BACKUP" && install -d -m 700 "$BACKUP" || return 1
  : > "$BACKUP/manifest"
  for f in "${SYSFILES[@]}"; do
    if [ -f "$DESTDIR$f" ]; then
      cp -p "$DESTDIR$f" "$BACKUP/$i" || return 1
      printf 'present\t%s\t%s\n' "$i" "$f" >> "$BACKUP/manifest"
    else
      printf 'absent\t%s\t%s\n' "$i" "$f" >> "$BACKUP/manifest"
    fi
    i=$((i + 1))
  done
  sync
}

restore_system() {
  local what i f rc=0
  [ -f "$BACKUP/manifest" ] || return 1
  echo "== Restore system files from the backup"
  while IFS=$'\t' read -r what i f; do
    case "$what" in
      present)
        # copy, then rename: a running bash keeps reading its old update.sh
        install -D -m "$(stat -c %a "$BACKUP/$i")" "$BACKUP/$i" "$DESTDIR$f.su-restore" \
          && mv -f "$DESTDIR$f.su-restore" "$DESTDIR$f" || rc=1 ;;
      absent) rm -f "$DESTDIR$f" || rc=1 ;;
    esac
  done < "$BACKUP/manifest"
  systemctl daemon-reload || rc=1
  return $rc
}

# What root and systemd run next time must be usable, or the way back is gone: a root update.sh that does not
# parse, or a service without the recovery line, fails the update here (rollback restores the backup).
verify_installed() {
  local script="$DESTDIR/usr/local/lib/stadionuhr/update.sh" unit="$DESTDIR/etc/systemd/system/stadionuhr.service"
  [ -f "$script" ] && [ -s "$script" ] && [ -x "$script" ] && bash -n "$script" \
    && grep -Eq '^ExecStartPre=.*/update\.sh --recover-boot ' "$unit" \
    || { echo "== The installed update script or service unit is not usable"; return 1; }
}

# ---- steps -------------------------------------------------------------------------------------------------------
# A change between two commits in a path? (Asked as pi. A lie only decides whether the verified units are installed.)
changed() { ! git_ diff --quiet "$1" "$2" -- "$3"; }

health() {
  local i
  for ((i = 0; i < HEALTH_SECONDS; i++)); do
    if systemctl is-active --quiet stadionuhr.service \
      && curl -fsS -m 2 "http://127.0.0.1:$PORT/api/state" > /dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# What the running server says about the board (GET /api/state, the state the panel shows). 0: busy, the game clock
# runs or a game is on the board (BUSY says which: clock_running, game_on_board); 1: free; 2: the server did not
# answer, or its answer says neither "update_blocked" nor "game_on_board" (never treated as free).
BUSY=""
board_check() {
  local body
  BUSY=""
  body="$(curl -fsS -m 3 "http://127.0.0.1:$PORT/api/state" 2> /dev/null)" || return 2
  if grep -Eq '"clock"[[:space:]]*:[[:space:]]*\{[^}]*"running"[[:space:]]*:[[:space:]]*true' <<< "$body"; then
    BUSY=clock_running
    return 0
  fi
  # "update_blocked" (a finished game does not block); an older server has only "game_on_board" (stricter)
  local f
  for f in update_blocked game_on_board; do
    if grep -Eq "\"$f\"[[:space:]]*:[[:space:]]*true" <<< "$body"; then
      BUSY=game_on_board
      return 0
    fi
    grep -Eq "\"$f\"[[:space:]]*:[[:space:]]*false" <<< "$body" && return 1
  done
  return 2
}

# The clock started, or a game began, since the start check? Only a definite "busy" counts. Unreachable now: go
# on, because the start check saw the server answer with a free board, and the restart that follows takes it down
# anyway; a server that died mid-update cannot be told from one that is restarting, and refusing then would leave a
# half-installed version for nothing.
busy_meanwhile() { board_check; [ $? = 0 ]; }

# Back to OLD without a restart, the board busy: postponed (reason: BUSY).
postpone_back() {
  if [ "$BUSY" = game_on_board ]; then
    echo "== A game is on the board now: back to the old version, no restart"
  else
    echo "== The game clock started meanwhile: back to the old version, no restart"
  fi
  if restore_old no; then finish postponed "$BUSY"; else finish failed "$BUSY"; fi
}

pip_install() {
  echo "== pip install (pyproject.toml changed)"
  as_user sh -c 'cd -- "$1" && exec timeout "$2" .venv/bin/pip install -q -e .' sh "$APP" "$PIP_TIMEOUT"
}

checkout() { # sha branch-or-empty [-f]
  if [ -n "$2" ]; then git_ checkout -q ${3:+-f} -B "$2" "$1"; else git_ checkout -q ${3:+-f} --detach "$1"; fi
}

# Back to OLD. restart: yes|no. Uses OLD, OLD_REF, NEW, UNITS_BACKUP, PIP_TOUCHED.
restore_old() {
  local rc=0
  echo "== Rollback to ${OLD:0:7}"
  checkout "$OLD" "$OLD_REF" -f || return 1
  if [ "$PIP_TOUCHED" = 1 ] && changed "$NEW" "$OLD" pyproject.toml; then
    pip_install || rc=1
  fi
  if [ "$UNITS_BACKUP" = 1 ]; then
    restore_system || rc=1
  fi
  sync  # flush the rollback checkout before the journal is removed (power cuts)
  if [ "$1" = yes ]; then
    echo "== Restart"
    systemctl restart stadionuhr.service
    echo "== Health check (up to ${HEALTH_SECONDS} s)"
    health || rc=1
  fi
  return $rc
}

on_signal() {
  # systemd TERMs the whole cgroup, the tee behind our stdout included: the first echo into that dead pipe would
  # kill bash with SIGPIPE (rc 141) before the rollback starts. Ignore SIGPIPE and write to a root-owned log
  # instead (ROOTSTATE is root's 0700 folder; never a path inside the service user's APPDIR).
  trap '' TERM INT HUP PIPE
  if [ -d "$ROOTSTATE" ] && [ ! -L "$ROOTSTATE/abort.log" ]; then exec > "$ROOTSTATE/abort.log" 2>&1; else exec > /dev/null 2>&1; fi
  echo "== Aborted by a signal"
  if [ -f "$JOURNAL" ]; then
    as_user rm -f "$APP/.git/index.lock"
    if restore_old yes; then finish rolled_back aborted; else finish failed aborted; fi
  else
    finish failed aborted
  fi
  exit 1
}

# ---- recovery ------------------------------------------------------------------------------------------------------
# A kill or a power cut skips the EXIT trap (cleanup): the temporary folder of the verify step stays in root's folder. With the
# lock held no install runs, so every one there is a leftover. Root's own folder: never a path of the service user.
remove_stale_work() {
  local d
  for d in "$ROOTSTATE"/work.*; do
    [ -d "$d" ] && [ ! -L "$d" ] && rm -rf -- "$d"
  done
  return 0
}

recover() {
  exec 9> "$LOCK" || return 0
  flock -n 9 || return 0   # an install runs right now and handles its own failures
  OWN=1
  remove_stale_work
  if [ ! -e "$JOURNAL" ] || ! journal_read; then
    rm -f "$JOURNAL"
    # Killed before anything changed: only the status may still say "running".
    if as_user cat "$STATUS" 2> /dev/null | grep -q '"state":"running"'; then
      start_log -a
      echo "== Update was interrupted before it changed anything"
      finish failed interrupted
    fi
    return 0
  fi
  start_log -a
  recover_journal
}

# With the lock held and the journal read: back to OLD, report "interrupted".
recover_journal() {
  echo "== Interrupted update found (${OLD:0:7} -> ${NEW:0:7}), recovering ($MODE)"
  as_user rm -f "$APP/.git/index.lock"
  PIP_TOUCHED=1   # it may have run before the interruption
  local restart=yes
  [ "$MODE" = recover-boot ] && restart=no
  if restore_old "$restart"; then finish rolled_back interrupted; else finish failed interrupted; fi
}

# ---- install -------------------------------------------------------------------------------------------------------
install_target() {
  exec 9> "$LOCK" || { echo "cannot open lock" >&2; return 1; }
  flock -n 9 || { echo "another install runs" >&2; return 1; }
  OWN=1
  start_log
  trap on_signal TERM INT HUP

  if [ -e "$JOURNAL" ]; then   # an earlier install was interrupted and not recovered yet: do that, nothing else
    if journal_read; then recover_journal; else rm -f "$JOURNAL"; finish failed interrupted; fi
    return 1
  fi

  local sha label refname content remote
  content="$(as_user cat "$STATE/target" 2> /dev/null)"
  read -r sha label <<< "$content"
  if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]] || [[ ! "$label" =~ ^(main|v[0-9]+(\.[0-9]+)+)$ ]]; then
    finish failed bad_target
    return
  fi
  if ! read_conf; then
    echo "== $CONF missing or not root-owned: run deploy/install-units.sh as root"
    finish failed no_config
    return
  fi
  NEW="$sha"
  OLD="$(git_ rev-parse HEAD)"
  OLD_REF="$(git_ symbolic-ref -q --short HEAD || true)"
  if [[ ! "$OLD" =~ ^[0-9a-f]{40}$ ]] || { [ -n "$OLD_REF" ] && ! valid_branch "$OLD_REF"; }; then
    finish failed checkout_failed
    return
  fi
  write_status running starting
  echo "== Update ${OLD:0:7} -> $label (${NEW:0:7}) from $URL"

  board_check
  case $? in
    0)
      if [ "$BUSY" = game_on_board ]; then
        echo "== A game is in progress on the board (update after the game ends): postponed"
      else
        echo "== The game clock runs: postponed"
      fi
      finish postponed "$BUSY"
      return ;;
    2)   # fail closed, like "stadionuhr update": an unreachable server could still be mid-game after a hiccup
      echo "== The server does not say whether the game clock runs or a game is on the board: postponed"
      finish postponed clock_running
      return ;;
  esac

  if [ "$label" = main ]; then refname=refs/heads/main; else refname="refs/tags/$label"; fi
  echo "== Ask the remote for $refname"
  remote="$(remote_sha "$refname")"
  if [ -z "$remote" ]; then
    echo "== The remote did not answer for $refname"
    finish failed fetch_failed
    return
  fi
  if [ "$remote" != "$NEW" ]; then
    echo "== Refused: $refname is ${remote:0:7} on the remote, not ${NEW:0:7}"
    finish failed not_published
    return
  fi

  echo "== git fetch $refname"
  local dest=refs/remotes/origin/main
  [ "$label" = main ] || dest="$refname"
  if ! timeout "$FETCH_TIMEOUT" runuser -u "$APPUSER" -- env GIT_TERMINAL_PROMPT=0 GIT_ASKPASS=/bin/true \
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false -C "$APP" fetch --force --no-tags "$URL" "+$refname:$dest" \
    || ! git_ cat-file -e "${NEW}^{commit}"; then
    finish failed fetch_failed
    return
  fi

  echo "== Verify the published files root will run"
  WORK="$(install -d -m 700 "$ROOTSTATE" && mktemp -d "$ROOTSTATE/work.XXXXXX")" || { finish failed verify_failed; return; }
  if ! extract_deploy "$NEW"; then
    finish failed verify_failed
    return
  fi

  # From here on the checkout changes: record how to get back first.
  journal_write || { finish failed checkout_failed; return; }
  echo "== checkout"
  local branch=""
  [ "$label" = main ] && branch=main
  if ! checkout "$NEW" "$branch"; then
    rm -f "$JOURNAL"
    finish failed checkout_failed
    return
  fi

  local why=""
  if changed "$OLD" "$NEW" pyproject.toml; then
    # pip changes the venv under the live server: look at the board first, and leave the venv alone if it is busy
    if busy_meanwhile; then postpone_back; return; fi
    PIP_TOUCHED=1
    journal_write
    pip_install || why=pip_failed
  fi

  if [ -z "$why" ] && busy_meanwhile; then
    postpone_back
    return
  fi

  if [ -z "$why" ] && changed "$OLD" "$NEW" deploy; then
    echo "== Reinstall systemd units (deploy/ changed), from the verified copy"
    if backup_system; then
      UNITS_BACKUP=1
      journal_write
      "$WORK/src/deploy/install-units.sh" "$APP" "$APPUSER" || why=units_failed
      [ -n "$why" ] || verify_installed || why=units_failed
    else
      why=units_failed
    fi
  fi

  if [ -z "$why" ]; then
    echo "== Restart"
    systemctl restart stadionuhr.service
    echo "== Health check (up to ${HEALTH_SECONDS} s)"
    health || why=health_failed
  fi
  if [ -z "$why" ]; then
    sync   # the new version's files are on disk before the result says ok
    finish ok ok
    return
  fi
  echo "== Failed: $why"
  if restore_old yes; then finish rolled_back "$why"; else finish failed "$why"; fi
}

trap cleanup EXIT
case "$MODE" in
  install) install_target; exit $? ;;
  *) recover; exit 0 ;;
esac
