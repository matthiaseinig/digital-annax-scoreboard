// A library and a board of the owner's real size for the browser checks of Admin > Sounds (issue #183), generated and
// never taken from anybody's music: about 320 short generated tones, 730 tiles, 16 playlists of 10 to 250 entries and the
// game events bound like the owner's (goal, penalty, stoppage, intermission; the period ends and the game end without music).
// The server answers the library with titles and artists (the generated WAV files carry no tags), see decorateLibrary().
//   import {startServer, seedRealSize, decorateLibrary} from './sound_seed_real.mjs';
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const SONGS = 320;
export const LIST_SIZES = [250, 100, 70, 50, 40, 30, 25, 20, 15, 12, 10, 10, 10, 10, 10, 10];   // 16 lists, 662 entries
export const TILES = 730;

const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const {port} = s.address(); s.close(() => res(port)); });
  s.on('error', rej);
});

/** `serve --mock` on a private port with a fresh data directory. Returns {base, data, stop()}. The python: $PYTHON, else "python". */
export async function startServer(prefix = 'su-sounds183-') {
  const port = await freePort();
  const data = fs.mkdtempSync(path.join(os.tmpdir(), prefix));
  const srv = spawn(process.env.PYTHON || 'python', ['-m', 'stadionuhr', 'serve', '--mock', '--host', '127.0.0.1', '--http-port', String(port), '--data', data, '--captures', path.join(data, 'cap')],
    {cwd: ROOT, env: {...process.env, PYTHONPATH: ROOT}, stdio: 'ignore'});
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 150; i++) { try { if ((await fetch(base + '/api/state')).ok) break; } catch { /* wait */ } await new Promise(r => setTimeout(r, 200)); }
  return {base, data, stop: () => { srv.kill(); fs.rmSync(data, {recursive: true, force: true}); }};
}

/** A short mono WAV: a sine of ``hz`` for ``ms`` (8 kHz, 16 bit). */
export function tone(hz, ms) {
  const n = Math.round(8 * ms), b = Buffer.alloc(44 + n * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVEfmt ', 8); b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22); b.writeUInt32LE(8000, 24); b.writeUInt32LE(16000, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34);
  b.write('data', 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(8000 * Math.sin((2 * Math.PI * hz * i) / 8000)), 44 + i * 2);
  return b;
}

export const songTitle = i => `Song ${String(i + 1).padStart(3, '0')} ${['Eisfieber', 'Kufenglanz', 'Torjubel', 'Heimspiel', 'Pucksturm'][i % 5]}`;
export const songArtist = i => `Band ${String((i % 40) + 1).padStart(2, '0')}`;

/** Answers GET /api/sound/library with a title and an artist per sound (by upload order), the way tagged MP3 files would. */
export async function decorateLibrary(page) {
  await page.route('**/api/sound/library', async route => {
    if (route.request().method() !== 'GET') return route.continue();
    const j = await (await route.fetch()).json();
    const order = [...j.sounds].sort((a, b) => a.name.localeCompare(b.name));
    const idx = new Map(order.map((s, i) => [s.id, i]));
    await route.fulfill({json: {...j, sounds: j.sounds.map(s => ({...s, title: songTitle(idx.get(s.id)), artist: songArtist(idx.get(s.id))}))}});
  });
}

/** Uploads the tones, writes the board; returns {cookie, sounds: [library entries], playlistIds}. */
export async function seedRealSize(base) {
  const un = await fetch(base + '/api/admin/unlock', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: '0000'})});
  const H = {Cookie: (un.headers.get('set-cookie') || '').split(';')[0]};
  const J = {...H, 'Content-Type': 'application/json'};
  const sounds = [];
  for (let from = 0; from < SONGS; from += 40) {
    const form = new FormData();
    for (let i = from; i < Math.min(SONGS, from + 40); i++) form.append('files', new Blob([tone(200 + i * 3, 1500 + (i % 7) * 500)], {type: 'audio/wav'}), `Song ${String(i + 1).padStart(3, '0')}.wav`);
    const r = await (await fetch(base + '/api/sound/library/upload', {method: 'POST', headers: H, body: form})).json();
    sounds.push(...r.added);
  }
  sounds.sort((a, b) => a.name.localeCompare(b.name));
  const tile = (id, i, extra = {}) => ({id, label: songTitle(i % SONGS), color: 'pink', icon: 'music', sound_id: sounds[i % SONGS].id, start_ms: i % 3 ? 0 : 500, end_ms: null,
    fade_in_ms: 0, fade_out_ms: 1500, gain: 1, loop: false, kind: 'song', music_bed: 'pause', stop_at_faceoff: false, ...extra});
  const tiles = [], playlists = [];
  let n = 0;
  LIST_SIZES.forEach((size, p) => {
    const ids = [];
    for (let k = 0; k < size; k++) { const id = `x${n}`; tiles.push(tile(id, n)); ids.push(id); n++; }
    playlists.push({id: `pl${p + 1}`, name: ['Tor Heim', 'Tor Gast', 'Strafe', 'Pausenmusik', 'Unterbrechung', 'Einlauf', 'Aufwärmen', 'Aufwärmen Gast', 'Auszeit', 'Eisdisco Rock', 'Eisdisco Pop', 'Fanlieder', 'Kids', 'Senioren', 'Turnier', 'Reserve'][p], tile_ids: ids, mode: p % 2 ? 'cycle' : 'shuffle'});
  });
  while (tiles.length < TILES) { tiles.push(tile(`f${n}`, n, {label: `Frei ${n}`, kind: n % 4 ? 'song' : 'effect', music_bed: n % 4 ? 'pause' : 'duck', color: 'blue'})); n++; }
  const ev = (playlist_id, auto) => ({playlist_id, auto, lead_id: null, combo: 'after', gap_ms: 0});
  const none = ev(null, false);
  const events = {goal_home: ev('pl1', true), goal_guest: ev('pl2', true), penalty_home: ev('pl3', true), penalty_guest: ev('pl3', true), timeout_home: none, timeout_guest: none,
    period_start: none, period_end: ev(null, true), game_end: none, intermission: ev('pl4', false), stoppage: ev('pl5', false)};
  const put = await fetch(base + '/api/sound/board', {method: 'PUT', headers: J, body: JSON.stringify({format: 'stadionuhr-soundboard', v: 1, updated_at: 0, tiles, playlists, events})});
  if (!put.ok) throw new Error('board seed failed: ' + put.status + ' ' + (await put.text()).slice(0, 300));
  return {cookie: H.Cookie, sounds, playlistIds: playlists.map(p => p.id)};
}
