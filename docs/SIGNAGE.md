English | [Deutsch](SIGNAGE.de.md)

# Signage: switching the hockey-signage screens by mode

The StadionUhr can pair with the hockey-signage screens on the rink network and switch them by mode: a game on the
board shows the game scene, Eisdisco shows the disco scene, and on the start page the screens follow their own plan
again. It is an add-on: the scoreboard, the game clock and every other function work the same with no screen paired,
with a screen that is off, and with a network that is down.

Contents: [Pairing a screen](#pairing-a-screen) | [The mode names](#the-mode-names) | [When it sends](#when-it-sends) |
[Which addresses are allowed](#which-addresses-are-allowed) | [Status per screen](#status-per-screen) | [Limits](#limits) |
[Mapping on the signage side](#mapping-on-the-signage-side) | [Rolling back to a version without signage](#rolling-back-to-a-version-without-signage) | [Storage and backup](#storage-and-backup) |
[Not verified on hardware](#not-verified-on-hardware)

## Pairing a screen

1. On the signage admin page open the LAN pairing and create a code: 8 characters, valid once and for 10 minutes. The code uses the letters and digits
   `ABCDEFGHJKMNPQRSTUVWXYZ23456789`; upper or lower case, spaces and hyphens are ignored when you type it. If the screen
   already holds too many pairings, the StadionUhr says so: remove old pairings on the screen's admin page first.
2. On the StadionUhr: Admin > **System** > card **Bildschirme (Signage)**. Enter the screen's **Adresse** (for example
   `192.168.1.50` or `screen.local`), the **Code** and a **Name**, then **Koppeln**.
3. The StadionUhr calls `POST /lan/v1/pair` with the code and the name `StadionUhr`, stores the token it gets back and
   sends the current mode at once.

**Entfernen** first releases the screen when this clock had switched it (a best-effort `DELETE /lan/v1/mode`, 2 seconds, so it
does not stay on one of our scenes; also when a mode change is still on its way) and then deletes the token on the StadionUhr. The pairing on the screen stays until it is revoked on the screen's
admin page. **Aktuellen Modus jetzt senden** sends again at once. At most 8 screens, each address once.

## The mode names

These are the exact names sent as `{"mode": "<name>"}` with `PUT /lan/v1/mode`. They are stable, lower case and derived from
the StadionUhr's own modes:

| Name sent | The StadionUhr is in |
|---|---|
| `game` | a game: anything on the board, or "Spiel beginnen" pressed (every game mode: DEB, youth, friendly, custom; a practice game too) |
| `pregame` | the time before a game with the warm-up countdown on the board |
| `eisdisco` | Eisdisco |
| `freier-lauf` | Freier Lauf |
| `eiskunstlauf` | Eiskunstlauf |
| `training` | Training |

`idle` is never sent as a mode. It is the start page: a fresh game with the clock showing the time of day. In `idle` the
StadionUhr sends `DELETE /lan/v1/mode` and the screens follow their own plan again. The modes that release the screens are
the list `release` in the config.json section `signage` (default `["idle"]`); a mode in that list is answered with
`DELETE` instead of `PUT`. Valid entries are the six names above and `idle`.

## When it sends

* at start-up of the StadionUhr (the first round after the server is up);
* on every change of the mode (the mode is read once a second);
* every 10 minutes for every screen, so a screen that rebooted catches up;
* right after pairing, and on **Aktuellen Modus jetzt senden**;
* a screen that failed is asked again after 30 seconds (after 10 minutes when it refuses the token or does not know the mode);
* every `PUT` carries `minutes: 25`. The 10 minute refresh renews it, so a StadionUhr that is switched off releases the screens
  after at most 25 minutes by itself;
* on a clean shutdown of the StadionUhr every screen it switched gets a `DELETE` (best effort, at most 3 seconds in total).

**One clock per screen.** A clock releases a screen (`DELETE`) only if it set a mode there itself, and only once: an idle clock
that never switched a screen leaves it alone, so a second clock with the same pairings (a spare restored from a backup) does
not take the screens off a running game of the first. What this clock set is remembered in memory only. After a crash or a
power cut and restart the clock does not know what it set, so it sends no `DELETE` for it: the 25 minute lease of its last
`PUT` ends it (and the clock switches the screen again at once if it is in a game or another mode that is not released).

Nothing is sent while no screen is paired, and nothing is sent twice in a row for the same mode except by the 10 minute
refresh. The signage side allows 60 requests a minute per token; the StadionUhr stays far below that.

**The clock is never held up.** Sending runs in its own background threads, each call has a 2 second timeout in total (name lookup, connect and the whole answer), and nothing in
the game engine, the board or the panel's API calls waits for a screen. A screen that is off costs only its own thread.

## Which addresses are allowed

An allow list, checked when the address is entered and again at every request:

* an IPv4 address of the rink network: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` or link-local `169.254.0.0/16`, written
  in plain dotted form (no hex, octal or short forms), or a name ending in `.local`;
* plain `http` on port `8080` only (`192.168.1.50`, `192.168.1.50:8080` and `http://192.168.1.50:8080` are the same address);
  no user, path or query;
* a `.local` name is looked up once per request and every address it gives must be on the rink network; the connection goes to
  the address that was checked, not to the name again;
* redirects are never followed.

## Status per screen

The card shows for each screen the last result:

| Status | Meaning |
|---|---|
| Gesendet: `<mode>` | the screen has the mode |
| Freigegeben | the screens were released (`DELETE`) |
| Nicht erreichbar | no answer within 2 seconds |
| Der Bildschirm lehnt die Kopplung ab | the screen answered 401 or 403: remove it and pair again |
| Der Bildschirm kennt diesen Modus nicht | the screen answered 400 "Unbekannter Modus.": the StadionUhr releases the screen (`DELETE`), so it follows its own plan again; add the mode to `stadionuhr.modeMap` |
| Zu viele Anfragen | 429, tried again later |
| Der Bildschirm hat schon zu viele Kopplungen | the screen answered 409 while pairing: remove old pairings on its admin page |
| Die Adresse zeigt nicht ins lokale Netz | a `.local` name resolved to an address outside the rink network |

A log line is written once when a screen starts failing and once when it is back. It never contains the token or the code.

## Limits

* The mode is read once a second. While Eisdisco is switched on or off, the mode can be read in between for up to one second,
  so a screen can briefly show the scene of the other mode before the right one arrives.
* Which modes release the screens is set in config.json only (`release`); there is no screen for it yet. Only the six mode names and
  `idle` are valid entries; anything else is ignored.

## Mapping on the signage side

The signage config maps these names to scenes in `stadionuhr.modeMap`. Map the ones you want; a mode that is not in the map
shows as "kennt diesen Modus nicht" and the screen keeps its own plan. Example:

```json
"stadionuhr": { "modeMap": {
  "game": "scene-game", "pregame": "scene-pregame", "eisdisco": "scene-disco",
  "freier-lauf": "scene-public", "eiskunstlauf": "scene-figure", "training": "scene-training"
} }
```

## Storage and backup

The paired screens are the config.json section `signage` (`screens` with name, address, token id, token and the time of
pairing, and `release`). The token is a secret: config.json is written with mode 0600, the admin page and the API never show it,
it is never logged, and the section is a backup secret (a backup without secrets leaves it out; a restore that imports secrets
brings it back). The route list is in [API.md](API.md#signage-screens-stadionuhrapi_signagepy).

## Rolling back to a version without signage

A StadionUhr version without the signage link does not know the config.json section `signage` and would write its tokens into
plain backups. Before a rollback to such a version remove the section `signage` from config.json, and do it before a backup is
made. The pairings on the screens stay until they are revoked on the screens' admin pages.

## Not verified on hardware

Everything above is tested against a fake screen on the same computer. Not yet verified against a real hockey-signage Pi: the
pairing with a real code, the real answers (status codes and bodies) of `PUT` and `DELETE /lan/v1/mode`, `.local` name lookup
(mDNS) on the Pi, and the behaviour of a screen that reboots during a game.
