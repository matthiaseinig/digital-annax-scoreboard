English | [Deutsch](UPDATING.de.md)

# Updating the StadionUhr

How new versions reach the Pi, how you install one, what happens when something goes wrong, and how to see which version is
installed. The install itself is in [INSTALL.md](INSTALL.md).

**The short version.** The Pi checks GitHub for a newer release by itself (every 6 hours) and shows a banner. **Nothing
installs by itself.** An admin taps **Update installieren** (install update) on the page Admin > System, or you run
`stadionuhr update` in a terminal. A failed update rolls back to the old version on its own. **An update does not re-run the
kiosk and boot splash setup** (`deploy/kiosk.sh`, `deploy/splash.sh`): Admin > System tells you when one of them is older than the
release and gives the command ([below](#the-kiosk-and-boot-splash-setup-is-not-part-of-the-update)).

Contents:
[Which version is installed](#which-version-is-installed) |
[How updates arrive](#how-updates-arrive) |
[Installing an update](#installing-an-update) |
[What an update does](#what-an-update-does) |
[Rollback and recovery](#rollback-and-recovery) |
[Where the updates come from](#where-the-updates-come-from) |
[Security model](#security-model) |
[Making a release (maintainers)](#making-a-release-maintainers)

## Which version is installed

Releases are numbered `vX.Y` (for example `v1.1`); the number is in the file `stadionuhr/VERSION`. Four ways to read it:

* **On the panel:** Admin > **System**, card **Update**, line **Installiert** (installed) shows the release and the
  short commit, for example `v1.1 (a1b2c3d)`. Admin > **System** shows the version in the card **Tafel**, line **Version**.
* **In a terminal:** `~/StadionUhr/.venv/bin/stadionuhr update --check` prints **Installiert** and **Neueste Version** (the
  command line messages are in German) and changes nothing.
* **By file and git:** `cat ~/StadionUhr/stadionuhr/VERSION` and `git -C ~/StadionUhr describe --tags --always`.
* **Over the API:** `GET /api/system/update` (operator role) returns `current` and `latest` ([API.md](API.md)).

The Pi ends up on a tag (a "detached HEAD") or on `main`. That is normal: the updater checks out exactly the release tag.

![System page at the Update card, with a newer release available (fictional versions)](screenshots/admin-update.png)

The card shows the installed release, the newest release with its date, when the last check ran (**Zuletzt geprüft**), a
**Was ist neu** (what's new) button for the release notes, **Jetzt prüfen** (check now) and **Update installieren**.

## How updates arrive

* A systemd timer, `stadionuhr-update-check.timer`, asks GitHub 90 seconds after boot and then every 6 hours (a few minutes
  of random delay; four checks a day, because GitHub cannot push to a Pi in a sports hall). Check it with
  `systemctl list-timers stadionuhr-update-check`.
* The check only looks. It runs `stadionuhr update --check` (exit code 10 means an update is available).
* If something newer exists, operators and admins see the banner **Update verfügbar: vX.Y** at the top of the panel (it can be
  dismissed). An older release is never offered.
* **Jetzt prüfen** on the Update card, and the terminal command, ask GitHub at once.
* There is no automatic install and no install at boot: the unit `stadionuhr-update.service` has no `[Install]` section, so
  nothing starts it by itself.

## Installing an update

Three ways, all with the same rules.

**1. On the panel (the normal way).** Open Admin (PIN), **System**, tap **Update installieren**. The card shows the
current step while it runs, the last log lines and the result. The panel restarts with the service, and every open panel (the
Pi's own screen, phones, laptops) reloads itself to show the new version. It waits while the game clock runs, a dialog is open or
somebody is typing. A panel that was opened before this was added reloads with the next restart or when you reload it by hand.

**2. In a terminal on the Pi.**

```bash
~/StadionUhr/.venv/bin/stadionuhr update --check   # only check; exit code 10 = update available
~/StadionUhr/.venv/bin/stadionuhr update           # install (waits up to 120 s for the result, --wait N changes that)
journalctl -u stadionuhr-update -f                 # follow the install
```

**3. By hand** (for example on a machine without the update units): `cd ~/StadionUhr && git pull && ./deploy/install.sh`.
Or run the bootstrap command from [INSTALL.md](INSTALL.md#5-bootstrap-get-the-code-and-install) again: on an existing checkout
it moves to the newest release tag and runs the installer.

**When an update is refused.**

* While the **game clock runs**, and while a **game is in progress on the board**: finish the game first, so an
  update never takes a game away. A finished game (after the final horn) does not block; a tie that still awaits overtime or a shootout does in a mode that states an overtime (BEV, DEB seniors, Freundschaftsspiel, Hobby), until **Spiel beenden**; the resume after the update restores it. `stadionuhr update --force` does not override a game on the board; it only covers the case
  that the server does not answer at all.
* Only an admin with the **PIN-unlocked** admin area may start the install; an API token cannot.
* **Local changes** in `~/StadionUhr` block the update, nothing is overwritten.
* The Pi cannot reach GitHub.

The root-owned update script asks the server again before it changes anything and once more right before the restart. If a
game started meanwhile, it goes back to the old version without a restart (result **Verschoben**, postponed).

## What an update does

1. The web service never runs git or a shell command itself. It writes the chosen target (`<commit> vX.Y`) and starts
   `stadionuhr-update.service`, the only unit its polkit rule lets it start.
2. That unit runs the root-owned `/usr/local/lib/stadionuhr/update.sh`. It accepts only `main` or a tag `vX.Y`, asks the remote
   from its own root-owned configuration whether that tag points to exactly that commit right now, and refuses otherwise.
3. It fetches exactly that tag, installs Python packages only if `pyproject.toml` changed, and re-installs the system units if
   `deploy/` changed.
4. It restarts the `stadionuhr` service and checks `GET /api/state` for 30 seconds.
5. If any step fails, or the new version does not answer, the old one is restored automatically.

**The board continues where it was.** Before the restart the server writes a marker (`data/resume.json`) with the game, the
Eisdisco or free skate mode, the "An die Tafel senden" switch (informational: sending is on after every start anyway), "Licht
automatisch" and the chosen music source (music never starts by itself). After the restart it restores all of this and deletes
the marker, but only if the marker is younger than 15 minutes, comes from the same boot and the update status shows that this
update really restarted the service. The panel then shows **Update auf vX installiert, Zustand wiederhergestellt** for 10
minutes. A normal restart or a power cut works as before: resume the game with **Fortsetzen**.

### The kiosk and boot splash setup is not part of the update

The update replaces the program and re-installs the system units, but it never runs `deploy/kiosk.sh` (the Chromium kiosk
launcher, touch mapping, loading page) or `deploy/splash.sh` (the boot splash). A fix in one of those two scripts, for example
for the boot or for touch, therefore reaches a Pi only when you run the script again. `update.sh` does not run them on purpose:
they change the desktop session and the boot files, which an update from the panel must not do on its own.

To make this visible, each script has a setup version in the release (`deploy/kiosk.version`, `deploy/splash.version`) and
writes the number it ran with into the data folder when it finishes (`data/setup-kiosk.version`, `data/setup-splash.version`).
The server compares the two. When the installed setup is older, Admin > **System**, card **System health**, shows a yellow notice with
the exact command, for example:

```bash
cd ~/StadionUhr && ./deploy/kiosk.sh          # kiosk: as the desktop user, no sudo in front
cd ~/StadionUhr && sudo ./deploy/splash.sh    # boot splash: with sudo
sudo reboot                                    # afterwards, once, to see the result
```

* A Pi that was set up before the markers existed has no marker and counts as version 0, so it gets the notice once after the
  first update to a release that has them. Running the command writes the marker and the notice goes away.
* A part that is not installed here (no `~/.local/bin/stadionuhr-kiosk`, no `/usr/share/plymouth/themes/stadionuhr`: a
  development machine, a Pi without kiosk) is never reported.
* The notice only informs. Nothing runs the scripts for you. Both are safe to run again ([INSTALL.md](INSTALL.md)).

## Rollback and recovery

**Automatic.** Every failure ends with a working service. The previous commit and a backup of the system files are recorded in
a root-owned journal before anything changes, and a failed step, a failed health check or a timeout (the unit may run 40
minutes) rolls back to them. The result of the last install is on the Update card (state and log) and in
`~/StadionUhr/data/update/status.json` and `update.log`:

| State | Meaning |
|---|---|
| `running` | an install is in progress |
| `ok` | the new version runs |
| `rolled_back` | something failed, the old version runs again |
| `postponed` (**Verschoben**) | the clock was running or a game was on the board, nothing changed |
| `failed` | nothing works, see the recovery steps below |

Reason codes in the status: `ok`, `bad_target`, `no_config`, `not_published`, `fetch_failed`, `verify_failed`,
`checkout_failed`, `pip_failed`, `units_failed`, `health_failed`, `clock_running`, `game_on_board`, `aborted`, `interrupted`.

**Power cut during an update.** The interrupted install is rolled back at the next start, before the service starts
(`update.sh --recover-boot`, run from the service's `ExecStartPre`). Recovery never installs a waiting target, and it removes the
temporary folders (`/var/lib/stadionuhr/update/work.*`) that a power cut or a kill left behind.

**Going back to an older release by hand** (for example when a new release behaves badly in your hall). The Update card never
offers an older release, so use git. Not verified on hardware:

```bash
cd ~/StadionUhr
git fetch --force --tags origin
git tag -l 'v*' --sort=-v:refname | head      # pick the release to go back to
git checkout --detach v1.1                    # example
./deploy/install.sh                           # reinstall packages and system units for that version
sudo systemctl restart stadionuhr
```

Do this while no game is on the board. The checkout stays on that tag; the banner will offer the newer release again at the
next check, which you can ignore or dismiss.

**A stored tournament 1×20 game and a release without these modes (1.9.7 and older).** The modes "Turnier 1×20" (also U20;
in 2.0.x the modes of the Celtics Cup) came with 1.9.8. **No way back to 1.9.7 or older with such a game stored:** those
releases would offer it and continue it as "DEB Standard 3×20", with the clock read as the time left in a period. From 1.9.9
on, the version that is stopped by the restart above sees the older checkout and sets such a stored game aside
(`data/game.rollback.json`), so the older release offers nothing. What holds and what does not:

* Nothing played on the older release: the next start of 1.9.9 or later offers the game again, and **Fortsetzen** continues it
  in its mode.
* A game played on the older release meanwhile: the set-aside game can be lost. The older release writes its game without a
  game number, and the save of that game on the way forward can push it out (#493).
* A power cut right after the checkout: nothing is set aside, the older release offers the game as described above.

**The Celtics Cup parts are gone from 2.1 on (#622); going back to 2.0.1 or 2.0.2.** 2.1 has no cup page, no cup routes and no
tournament connection to hockey-online. It never reads, changes or deletes the cup files of 2.0.x in the data folder
(`cup.json`, `cup-feed.json`, `cup-results.json`, `cup-archive/`, `ho-relay/cup-offer.json`), so after the way back 2.0.x
finds its cup state as it left it. A game stored by 2.1 in a 1×20 or U11 tournament mode is offered by 2.0.x in that mode,
as a game of its own, not as a game of the cup plan. Only a game that 2.0.x itself had loaded from a cup slot, and that 2.1 resumed,
goes back onto that slot on 2.0.x, because `cup.json` still names it. A backup made by 2.0.x restores on 2.1 without its cup archive; backups
of 2.1 hold none.

**From 2.1 back to 2.0.1 or 2.0.2: "Tafel nicht ansteuern" after a practice.** 2.0.2 behaves like 2.0.1 here; "2.0.1" below means both. 2.1 keeps the mute of a practice over its end ("Spiel
abbrechen", a restart or a power cut in it) until the next real game is resumed or begins (#518), and the tab bar's warning
chip shows it. 2.0.1 has neither, and what it does depends on the moment of the way back:

* After a muted practice ended and before "Spiel beginnen" of the next real game: 2.0.1 leaves the board dark with no chip on
  the panel, also through "Spiel beginnen" and the faceoff. Clear it with "Neues Spiel", a game mode, or the "Tafel nicht
  ansteuern" switch on the HockeyOnline card. The journal pointer has a field 2.0.1 does not know (`practice_mute`): 2.0.1
  reads it as damaged, so the fresh board gets a new game number.
* While a muted practice runs, or after a mute set by hand on the journal of a practice the card did not let end
  (`own_mute`): 2.0.1 ends the practice at start and lights the board. Mute it again by hand if it must stay dark.

**If the service does not start after an update** and the automatic rollback did not help:

1. `journalctl -u stadionuhr -n 80 --no-pager` and `journalctl -u stadionuhr-update -b --no-pager` show why.
2. Run `~/StadionUhr/.venv/bin/stadionuhr update --check`, and the bootstrap command from
   [INSTALL.md](INSTALL.md#5-bootstrap-get-the-code-and-install): it brings the checkout to the newest release tag and
   re-runs the installer, which repairs the virtual environment, the units and the permissions.
3. `git -C ~/StadionUhr status` shows local changes that block the update.
4. As the last resort, flash a fresh card and install again ([INSTALL.md](INSTALL.md)). Settings and the sound library live in
   `~/StadionUhr/data`; make a backup first when you can (Admin > API-Zugriff > **Sicherung herunterladen**, the
   configuration without PIN and tokens, see [API.md](API.md)).

## Where the updates come from

The newest release is looked up in this order:

1. The GitHub releases API of the repository that was installed from: the GitHub URL in `/etc/stadionuhr/update.conf`
   (written once by `deploy/install-units.sh`, root-owned). No token is needed, the repository is public.
2. Without that file (a development machine): the environment variable `STADIONUHR_RELEASE_REPO=<owner>/<repo>`, else the
   default repository of the project.
3. If GitHub has no usable release (none yet, a private repository, the API not reachable, rate limited), the card falls back to
   the highest `v*` tag of the checkout's `origin`, and to `main` if there is no tag.

To change the repository updates come from (a fork, a repository that moved), run as root:

```bash
sudo ~/StadionUhr/deploy/install-units.sh /home/pi/StadionUhr pi https://github.com/<owner>/<repo>.git
```

## Security model

* Nothing a panel or LAN client can send makes root run code that is not a commit published on the remote in the root-owned
  configuration. Root asks the remote itself and refuses unless the requested commit is exactly what the named ref (`main` or a
  `v*` tag) points to right now. What root executes from the new version is copied out of the service user's repository as a
  git pack into a root-owned temporary repository, where git recomputes every object id.
* Limit: the virtual environment and the app belong to the service user, and that user usually has passwordless sudo on
  Raspberry Pi OS, so the user itself is not a hard boundary. The update path only makes sure that no LAN client gets root.
* Everything inside the program folder (target, status, log) is read and written as the service user; root's own files live in
  `/var/lib/stadionuhr/update` (mode 0700).
* The full threat model is in the header comment of `deploy/update.sh`, and the tests are `tests/test_update_sh.py` and
  `tests/test_update_resume.py`.

## Making a release (maintainers)

`scripts/release.py` numbers releases automatically: the first is `v1.1`, every release after it bumps the minor number (one
release per batch of merged work), `--major` starts the next major number (`v1.7` to `v2.0`).

```bash
python3 scripts/release.py            # dry run: next version, release notes, the commands it would run
python3 scripts/release.py --apply    # do it
```

With `--apply`, on a clean, up-to-date `main`, it writes the number to `stadionuhr/VERSION`, commits `chore: release vX.Y`, tags
it, pushes the commit and the tag in one atomic push, and creates the GitHub release with `gh` (notes: the pull requests merged
since the previous release tag). It refuses with a dirty tree, a `main` that differs from the remote, or nothing new since the
last release.

* The number comes from the tags on the remote, not from local tags.
* The repository is the one the devices check (`--repo <owner>/<name>`, default the same setting as above:
  `STADIONUHR_RELEASE_REPO`, else the project default). The git remote (`--remote`, default `origin`) must point at that
  repository, so tag, release and devices always agree; the script refuses otherwise.
* When a change to `deploy/kiosk.sh` or `deploy/splash.sh` should reach devices that are already set up, raise the whole number
  in `deploy/kiosk.version` or `deploy/splash.version` in the same pull request (`tests/test_setupcheck.py` guards the format).
  Admin > System then shows the notice on every Pi whose marker is older.
* If the push fails, the local release commit and tag are undone. If the push worked but `gh` could not create the release, run
  the script again: it finds the tag without a release and creates that release instead of numbering a new one.
