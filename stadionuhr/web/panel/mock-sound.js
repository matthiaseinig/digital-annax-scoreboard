// DEV ONLY (loaded by mock.js). Simulates the soundboard API of docs/SOUND.md in the browser: library, board, playback with
// moving positions, MUSIK STOPP (pause + resume), USB, import report, settings.
// Screenshot hooks: window.__panelMock.snd.* (play, lock, bluetooth, ...).
const now = () => Date.now();
const S = (status, json) => ({status, json});
const err = (status, code, message, extra = {}) => S(status, {detail: {code, message, ...extra}});
const TAGS = {s2: {title: 'Torlied', artist: 'Fanchor Nord'}, s3: {title: 'Stadion Klatschen', artist: 'Hausband'}, s8: {title: 'Eiszeit (Pause Mix 1)', artist: 'DJ Puck'},
  s9: {title: 'Kufenglühen (Pause Mix 2)', artist: 'DJ Puck'}, s11: {title: 'Jingle Heim', artist: 'Stadionsprecher'}, s13: {title: 'Einlaufmusik', artist: 'Studio Eis'}, s6: {title: 'Anpfiff Fanfare', artist: 'Blechbläser Süd'}};
const SOUNDS = [
  ['s1', 'Sirene kurz.mp3', 'mp3', 3000, 61000], ['s2', 'Torlied Nord.mp3', 'mp3', 31000, 740000], ['s3', 'Stadion Klatschen.mp3', 'mp3', 124000, 2900000],
  ['s4', 'Strafe Pfiff.wav', 'wav', 2000, 352000], ['s5', 'Auszeit Gong.ogg', 'ogg', 4000, 48000], ['s6', 'Anpfiff Fanfare.mp3', 'mp3', 9000, 210000],
  ['s7', 'Drittelende Sirene.mp3', 'mp3', 5000, 96000], ['s8', 'Pause Mix 1.mp3', 'mp3', 212000, 5100000], ['s9', 'Pause Mix 2.mp3', 'mp3', 187000, 4400000],
  ['s10', 'Applaus.wav', 'wav', 6000, 1060000], ['s11', 'Jingle Heim.m4a', 'm4a', 12000, 150000], ['s12', 'Torwart Jingle.mp3', 'mp3', 7000, 120000],
  ['s13', 'Einlaufmusik.mp3', 'mp3', 240000, 5800000],
].map(([id, name, ext, duration_ms, size]) => ({id, name, ext, size, duration_ms, added_at: 1700000000, ...(TAGS[id] || {title: '', artist: ''})}));
const T = (id, label, color, icon, sound_id, kind, extra = {}) => ({id, label, color, icon, sound_id, start_ms: 0, end_ms: null, fade_in_ms: 0,
  fade_out_ms: kind === 'song' ? 1500 : 0, gain: 1, loop: false, kind, music_bed: kind === 'effect' ? 'pause' : 'none', stop_at_faceoff: kind === 'song', ...extra});
const emptyEvents = () => Object.fromEntries(['goal_home', 'goal_guest', 'penalty_home', 'penalty_guest', 'timeout_home', 'timeout_guest', 'period_start',
  'period_end', 'game_end', 'intermission', 'stoppage'].map(e => [e, {playlist_id: null, auto: ['goal_home', 'goal_guest', 'penalty_home', 'penalty_guest', 'period_end'].includes(e), lead_id: null, combo: 'after', gap_ms: 0}]));
const seedBoard = () => ({format: 'stadionuhr-soundboard', v: 1, updated_at: 0,
  tiles: [T('g1', 'Sirene', 'red', 'goal', 's1', 'effect'), T('g2', 'Torlied Nord', 'red', 'goal', 's2', 'song'), T('g3', 'Stadion Klatschen', 'red', 'music', 's3', 'song', {start_ms: 18000, end_ms: 60000, fade_out_ms: 2000}),
    T('p1', 'Strafe Pfiff', 'orange', 'penalty', 's4', 'effect', {music_bed: 'duck'}), T('to1', 'Auszeit Gong', 'blue', 'timeout', 's5', 'effect'),
    T('pe1', 'Anpfiff', 'indigo', 'horn', 's6', 'effect', {music_bed: 'none'}), T('pe2', 'Drittelende', 'indigo', 'horn', 's7', 'effect'),
    T('m1', 'Pausenmusik 1', 'teal', 'music', 's8', 'song', {fade_out_ms: 3000}), T('m2', 'Pausenmusik 2', 'teal', 'music', 's9', 'song', {fade_out_ms: 3000}),
    T('f1', 'Applaus', 'green', 'megaphone', 's10', 'effect', {music_bed: 'duck', gain: 0.8}), T('f2', 'Jingle Heim', 'purple', 'music', 's11', 'song'),
    T('f3', 'Torwart', 'grey', 'goalie', 's12', 'effect'), T('m3', 'Einlaufmusik', 'purple', 'music', 's13', 'song', {fade_out_ms: 3000}), T('f4', 'Neue Kachel', 'pink', null, null, 'song')],
  playlists: [{id: 'tor-heim', name: 'Tor Heim', tile_ids: ['g2', 'g3'], mode: 'shuffle'}, {id: 'tor-gast', name: 'Tor Gast', tile_ids: ['g1'], mode: 'cycle'},
    {id: 'strafe', name: 'Strafe', tile_ids: ['p1'], mode: 'cycle'}, {id: 'auszeit', name: 'Auszeit', tile_ids: ['to1'], mode: 'cycle'},
    {id: 'anpfiff', name: 'Anpfiff', tile_ids: ['pe1'], mode: 'cycle'}, {id: 'ende', name: 'Drittelende', tile_ids: ['pe2'], mode: 'cycle'},
    {id: 'pause', name: 'Pausenmusik', tile_ids: ['m1', 'm2'], mode: 'shuffle'}],
  events: {...emptyEvents(), goal_home: {playlist_id: 'tor-heim', auto: true, lead_id: 'g1', combo: 'together', gap_ms: 300}, goal_guest: {playlist_id: 'tor-gast', auto: true, lead_id: 'f3', combo: 'after', gap_ms: 500},
    penalty_home: {playlist_id: 'strafe', auto: true}, penalty_guest: {playlist_id: 'strafe', auto: true}, timeout_home: {playlist_id: 'auszeit', auto: false},
    timeout_guest: {playlist_id: 'auszeit', auto: false}, period_start: {playlist_id: 'anpfiff', auto: false}, period_end: {playlist_id: 'ende', auto: true},
    intermission: {playlist_id: 'pause', auto: false}, stoppage: {playlist_id: 'pause', auto: false}}});

export function installSoundMock(ROUTES, params) {
  const q = params.get('sound');
  const snd = {
    available: true, locked: false, board: q === 'empty' ? {...seedBoard(), tiles: [], playlists: [], events: emptyEvents()} : seedBoard(),
    sounds: structuredClone(SOUNDS), music: null, held: null, effects: [], volume: {master: 0.8, music: 1}, device: 'pipewire/alsa_output.usb-Behringer_UCA202-00.analog-stereo',
    duck: 0.25, delay: 3,
    disco: {sound_ids: q === 'empty' ? [] : ['s3', 's8', 's9', 's11', 's2', 's6'], shuffle: false, repeat: true, tile: null},
  };
  const tile = id => snd.board.tiles.find(x => x.id === id);
  const sndOf = id => snd.sounds.find(x => x.id === id);
  const span = tl => ((tl.end_ms ?? sndOf(tl.sound_id)?.duration_ms ?? 0) - tl.start_ms);
  const startVoice = (tl, origin) => {
    const v = {tile_id: tl.id, name: tl.label, t0: now(), dur: span(tl), offset: 0, origin};
    if (tl.kind === 'song') { snd.music = v; snd.held = null; } else snd.effects.push(v);
    return v;
  };
  const pos = v => Math.min(v.dur, v.offset + (v.pausedAt ? 0 : now() - v.t0));
  function prune() {
    snd.effects = snd.effects.filter(v => pos(v) < v.dur);
    if (snd.music && !snd.held && pos(snd.music) >= snd.music.dur) snd.music = null;
  }
  function snapshot() {
    prune();
    const m = snd.music;
    const music = !m ? {playing: false, paused: false, held: false, user_paused: false, tile_id: null, name: null, pos_ms: null, dur_ms: null}
      : snd.held ? {playing: false, paused: true, held: true, user_paused: false, tile_id: m.tile_id, name: m.name, pos_ms: snd.held.pos, dur_ms: m.dur}
        : {playing: true, paused: !!m.userPaused, held: false, user_paused: !!m.userPaused, tile_id: m.tile_id, name: m.name, pos_ms: pos(m), dur_ms: m.dur};
    return {available: snd.available, locked: snd.locked, music, effects: snd.effects.map(v => ({tile_id: v.tile_id, name: v.name, pos_ms: pos(v), dur_ms: v.dur})),
      volume: {...snd.volume}, error: null, player: snd.playerSnap ? snd.playerSnap() : null, bluetooth: btPublic()};
  }
  // ---- Bluetooth (docs/SOUND.md "Bluetooth"): flags in the snapshot, details from /api/sound/external ----
  const H = 3600;
  const ago = s => Math.round(now() / 1000 - s);
  snd.bt = {available: true, reason: null, name: 'Stadion', powered: true, pairUntil: null, request: null, busy: null, error: null, rev: 1,
    devices: [{address: 'AA:BB:CC:DD:EE:01', name: 'iPhone Hallensprecher', connected: true, trusted: true, last_connected: ago(0.2 * H), icon: 'phone'},
      {address: 'AA:BB:CC:DD:EE:02', name: 'Galaxy S23 DJ Puck', connected: false, trusted: true, last_connected: ago(26 * H), icon: 'phone'},
      {address: 'AA:BB:CC:DD:EE:03', name: 'Pixel Trainerin', connected: false, trusted: true, last_connected: null, icon: 'phone'}],
    player: {status: 'playing', title: 'Thunderstruck', artist: 'AC/DC'}};
  const btLeft = () => (snd.bt.pairUntil ? Math.max(0, Math.round((snd.bt.pairUntil - now()) / 1000)) : null);
  const btCon = () => snd.bt.devices.find(d => d.connected) || null;
  const btPublic = () => {
    if (snd.bt.pairUntil && now() > snd.bt.pairUntil) { snd.bt.pairUntil = null; snd.bt.request = null; snd.bt.rev++; }
    return {available: snd.bt.available, pairing: !!snd.bt.pairUntil, pair_remaining_s: btLeft(), connected: !!btCon(),
      playing: !!btCon() && snd.bt.player?.status === 'playing', request: snd.bt.request?.id || null, busy: !!snd.bt.busy, error: snd.bt.error, rev: snd.bt.rev};
  };
  const btStatus = () => {
    const c = btCon();
    return {available: snd.bt.available, reason: snd.bt.reason, name: snd.bt.name, powered: snd.bt.powered, pairing: !!snd.bt.pairUntil,
      pair_remaining_s: btLeft(), connected: c ? {address: c.address, name: c.name} : null,
      player: c && snd.bt.player ? {...snd.bt.player} : null, request: snd.bt.request ? {...snd.bt.request} : null,
      devices: [...snd.bt.devices].sort((a, b) => (b.connected - a.connected) || ((b.last_connected || 0) - (a.last_connected || 0))).map(d => ({...d})),
      busy: snd.bt.busy, error: snd.bt.error, rev: snd.bt.rev};
  };
  const btDev = a => snd.bt.devices.find(d => d.address === a.toUpperCase());
  const btExternal = () => {
    const c = btCon();
    if (c) return {source: 'bluetooth', available: {bluetooth: snd.bt.available}, now_playing: snd.bt.player ? {title: snd.bt.player.title, artist: snd.bt.player.artist} : null,
      controls: !!snd.bt.player, playing: snd.bt.player?.status === 'playing', bluetooth: btStatus()};
    return {...snd.ext, available: {bluetooth: snd.bt.available}, bluetooth: btStatus()};
  };
  const lockedErr = () => err(423, 'locked', 'MUSIK STOPP ist aktiv.');
  const usages = id => snd.board.tiles.filter(x => x.sound_id === id).map(x => ({tile_id: x.id, label: x.label}));
  const libView = () => ({sounds: snd.sounds.map(s => ({...s, used_by: usages(s.id).map(u => u.tile_id)})), free_bytes: 14.2e9});
  const USB = [{path: '/media/pi/HALLE-USB', label: 'HALLE-USB', free_bytes: 7.4e9}];
  const USB_TAGS = {'Musik/Pause/Mix Eishalle.mp3': ['Mix Eishalle', 'DJ Puck'], 'Intro.mp3': ['Einlauf Intro', 'Die Ärzte'], 'Musik/Tore/Torjubel 1.mp3': ['Torjubel', 'Fanchor Süd']};
  const USB_FILES = [['Musik/Tore/Torjubel 1.mp3', 4.1e6], ['Musik/Tore/Torjubel 2.mp3', 3.8e6], ['Musik/Tore/Torjubel 3.mp3', 5.2e6], ['Musik/Pause/Mix Eishalle.mp3', 9.9e6],
    ['Musik/Pause/Mix Aufwaermen.flac', 31e6], ['Effekte/Hupe lang.wav', 0.9e6], ['Effekte/Applaus.wav', 2.1e6], ['Intro.mp3', 3.3e6]].map(([path, size]) => ({path, size, title: USB_TAGS[path]?.[0] || '', artist: USB_TAGS[path]?.[1] || ''}));
  const addSound = (name, size) => {
    const ext = (name.split('.').pop() || 'mp3').toLowerCase();
    const s = {id: 's' + (snd.sounds.length + 20 + Math.floor(Math.random() * 999)), name: name.split('/').pop(), ext, size: Math.round(size), duration_ms: 20000 + Math.floor(Math.random() * 150000), added_at: now() / 1000};
    snd.sounds.push(s);
    return s;
  };
  const REPORT = {source_version: 3, matched: [{tile: 'Torlied', sound: 'Torlied Nord.mp3', by: 'Torlied Nord'}, {tile: 'Sirene', sound: 'Sirene kurz.mp3', by: 'Sirene'},
    {tile: 'Pausenmusik 1', sound: 'Pause Mix 1.mp3', by: 'Pausenmusik 1'}],
    unmatched: [{tile: 'Hupe Halle', reason: 'builtin_horn'}, {tile: 'Applaus Gast', reason: 'no_match'}, {tile: 'Leere Kachel', reason: 'no_sound'}],
    dropped: [{tile: 'Test (versteckt)', reason: 'hidden'}], notes: ["Kachel 'Torlied': Folge-Kachel (steps/then) wird nicht übernommen."], counts: {tiles: 6, playlists: 2}};

  const discoView = () => ({id: 'eisdisco', name: 'Eisdisco', shuffle: snd.disco.shuffle, repeat: snd.disco.repeat,
    tracks: snd.disco.sound_ids.map(id => ({tile_id: 'disco-' + id, sound_id: id, name: sndOf(id)?.name.replace(/\.[a-z0-9]+$/i, '') || '-', duration_ms: sndOf(id)?.duration_ms ?? null, missing: !sndOf(id)}))});
  const discoStart = (idx) => {
    const ids = snd.disco.sound_ids;
    if (!ids.length) return err(409, 'nothing_to_play', 'Die Eisdisco-Playlist hat keinen abspielbaren Titel.');
    const id = ids[((idx ?? 0) % ids.length + ids.length) % ids.length];
    snd.disco.tile = id;
    startVoice({id: 'disco-' + id, label: sndOf(id).name.replace(/\.[a-z0-9]+$/i, ''), sound_id: id, start_ms: 0, end_ms: null, kind: 'song'}, 'disco');
    return {ok: true, tile_id: 'disco-' + id};
  };
  // ---- playlists and the player (docs/SOUND.md): the Eisdisco list plus own lists; event lists come from the board ----
  snd.lists = [{id: 'eisdisco', name: 'Eisdisco', sound_ids: snd.disco.sound_ids, shuffle: false, repeat: true},
    {id: 'freierlauf', name: 'Freier Lauf', sound_ids: q === 'empty' ? [] : ['s8', 's9', 's3', 's11'], shuffle: true, repeat: true},
    {id: 'eiskunstlauf', name: 'Eiskunstlauf', sound_ids: q === 'empty' ? [] : ['s3', 's9'], shuffle: false, repeat: true},
    {id: 'training', name: 'Training', sound_ids: q === 'empty' ? [] : ['s8', 's3'], shuffle: true, repeat: true}];
  snd.player = {source: null, playlist_id: null, idx: -1, usb: null};
  snd.ext = {source: null, available: {bluetooth: false}, now_playing: null, controls: false, playing: false, bluetooth: {planned: true}};
  const trackOf = (pid, id) => ({tile_id: pid + '-t' + id, sound_id: id, name: sndOf(id)?.title || sndOf(id)?.name.replace(/\.[a-z0-9]+$/i, '') || '-',
    title: sndOf(id)?.title || '', artist: sndOf(id)?.artist || '', duration_ms: sndOf(id)?.duration_ms ?? null, missing: !sndOf(id)});
  const listView = l => ({id: l.id, name: l.name, shuffle: l.shuffle, repeat: l.repeat, bound: [], tracks: l.sound_ids.map(id => trackOf(l.id, id))});
  const eventLists = () => snd.board.playlists.map(p => ({id: p.id, name: p.name, shuffle: p.mode === 'shuffle', repeat: true,
    bound: Object.entries(snd.board.events).filter(([, b]) => b.playlist_id === p.id).map(([e]) => e),
    tracks: p.tile_ids.map(i => tile(i)).filter(Boolean).map(x => ({tile_id: x.id, sound_id: x.sound_id, name: x.label, title: sndOf(x.sound_id)?.title || x.label, artist: sndOf(x.sound_id)?.artist || '', duration_ms: sndOf(x.sound_id)?.duration_ms ?? null, missing: !x.sound_id}))}));
  const allLists = () => [...snd.lists.map(listView), ...eventLists()];
  const playIdx = (l, i) => {
    if (!l.sound_ids.length) return err(409, 'nothing_to_play', 'Die Playlist hat keinen abspielbaren Titel.');
    const k = ((i % l.sound_ids.length) + l.sound_ids.length) % l.sound_ids.length;
    const tr = trackOf(l.id, l.sound_ids[k]);
    Object.assign(snd.player, {source: 'playlist', playlist_id: l.id, idx: k});
    startVoice({id: tr.tile_id, label: tr.name, sound_id: l.sound_ids[k], start_ms: 0, end_ms: null, kind: 'song'}, 'player');
    return {ok: true, tile_id: tr.tile_id};
  };
  const playerSnap = () => ({source: snd.player.source, playlist_id: snd.player.playlist_id, volume: null, tile_id: snd.music?.tile_id || null,
    title: snd.music?.name || null, playing: !!snd.music && !snd.music.userPaused && !snd.held, paused: !!snd.music?.userPaused});
  snd.playerSnap = playerSnap;
  ROUTES.unshift(
    ['GET', /^\/api\/sound\/playlists$/, () => allLists()],
    ['POST', /^\/api\/sound\/playlists$/, (m, b) => { const l = {id: 'pl' + Math.random().toString(16).slice(2, 10), name: b.name, sound_ids: [], shuffle: false, repeat: true}; snd.lists.push(l); return listView(l); }],
    ['PUT', /^\/api\/sound\/playlists\/([^/]+)$/, (m, b) => {
      const l = snd.lists.find(x => x.id === m[1]);
      if (!l) return err(404, 'not_found', 'Playlist nicht gefunden.');
      if (b.name) l.name = b.name;
      if (b.tile_ids) l.sound_ids = b.tile_ids.map(t => t.split('-t').pop());
      for (const id of b.add_sound_ids || []) if (!l.sound_ids.includes(id)) l.sound_ids.push(id);
      if (b.shuffle !== undefined) l.shuffle = b.shuffle;
      if (b.repeat !== undefined) l.repeat = b.repeat;
      if (l.id === 'eisdisco') snd.disco.sound_ids = l.sound_ids;
      return listView(l);
    }],
    ['DELETE', /^\/api\/sound\/playlists\/([^/]+)$/, m => { snd.lists = snd.lists.filter(x => x.id !== m[1]); return {ok: true, deleted: m[1]}; }],
    ['POST', /^\/api\/sound\/player\/play$/, (m, b) => {
      if (snd.locked) return lockedErr();
      prune();
      if (b?.sound_id) {           // the Musik search: one library song, outside every playlist (issue #257)
        const sd = sndOf(b.sound_id);
        if (!sd) return err(404, 'not_found', 'Sound nicht gefunden.');
        const id = 'once-' + sd.id.slice(0, 12);
        startVoice({id, label: sd.title || sd.name, sound_id: sd.id, start_ms: 0, end_ms: null, kind: 'song'}, 'player');
        return {ok: true, tile_id: id};
      }
      if (b?.usb) {
        snd.player = {source: 'usb', playlist_id: null, idx: 0, usb: b.usb};
        const f = USB_FILES.find(x => x.path === b.usb.paths[0]);
        startVoice({id: 'usb:' + f.path, label: f.title || f.path.split('/').pop().replace(/\.[a-z0-9]+$/i, ''), sound_id: null, start_ms: 0, end_ms: 200000, kind: 'song'}, 'player');
        return {ok: true, tile_id: 'usb:' + f.path};
      }
      if (snd.music && !snd.held && (!b?.playlist_id || b.playlist_id === snd.player.playlist_id)) {
        if (snd.music.userPaused) { snd.music.userPaused = false; snd.music.t0 = now(); snd.music.pausedAt = null; }
        return {ok: true, tile_id: snd.music.tile_id};
      }
      const l = snd.lists.find(x => x.id === (b?.playlist_id || 'eisdisco'));
      return l ? playIdx(l, 0) : err(404, 'not_found', 'Playlist nicht gefunden.');
    }],
    ['POST', /^\/api\/sound\/player\/pause$/, () => ROUTES.find(r => r[1].test('/api/sound/disco/pause'))[2]()],
    ['POST', /^\/api\/sound\/player\/(next|prev)$/, m => {
      if (snd.locked) return lockedErr();
      const l = snd.lists.find(x => x.id === snd.player.playlist_id) || snd.lists[0];
      return playIdx(l, snd.player.idx + (m[1] === 'next' ? 1 : -1));
    }],
    ['GET', /^\/api\/sound\/external$/, () => btExternal()],
    ['POST', /^\/api\/sound\/external\/(prev|playpause|next)$/, m => {
      const c = btCon();
      if (!c || !snd.bt.player) return err(501, 'not_supported', 'Das externe Gerät wird über sein eigenes Telefon gesteuert.');
      const playing = snd.bt.player.status === 'playing';
      if (snd.locked && !(m[1] === 'playpause' && playing)) return lockedErr();
      if (m[1] === 'playpause') snd.bt.player.status = playing ? 'paused' : 'playing';
      else snd.bt.player.title = m[1] === 'next' ? 'Hells Bells' : 'Thunderstruck';
      snd.bt.rev++;
      return {ok: true, command: m[1] === 'playpause' ? (playing ? 'pause' : 'play') : m[1]};
    }],
    ['GET', /^\/api\/sound\/bluetooth$/, () => btStatus()],
    ['POST', /^\/api\/sound\/bluetooth\/pairing$/, (m, b) => {
      snd.bt.pairUntil = b?.on === false ? null : now() + 120000; snd.bt.rev++;
      return {ok: true, pairing: !!snd.bt.pairUntil, ...(snd.bt.pairUntil ? {pair_remaining_s: 120} : {})};
    }],
    ['POST', /^\/api\/sound\/bluetooth\/confirm$/, (m, b) => {
      const r = snd.bt.request;
      if (!r || r.id !== b.id) return err(409, 'stale', 'Die Kopplungsanfrage ist nicht mehr offen.');
      snd.bt.request = null;
      if (b.accept) { snd.bt.devices.push({address: r.address, name: r.name, connected: false, trusted: true, last_connected: null, icon: 'phone'}); snd.bt.pairUntil = null; }
      snd.bt.rev++;
      return {ok: true, accepted: !!b.accept};
    }],
    ['POST', /^\/api\/sound\/bluetooth\/devices\/([0-9A-Fa-f:]{17})\/(connect|disconnect)$/, m => {
      const d = btDev(m[1]);
      if (!d) return err(404, 'unknown_device', 'Dieses Gerät ist nicht gekoppelt.');
      if (m[2] === 'connect') { for (const o of snd.bt.devices) o.connected = false; d.connected = true; d.last_connected = Math.round(now() / 1000); }
      else d.connected = false;
      snd.bt.rev++;
      return m[2] === 'connect' ? {ok: true, connected: d.address} : {ok: true, connected: null};
    }],
    ['DELETE', /^\/api\/sound\/bluetooth\/devices\/([0-9A-Fa-f:]{17})$/, m => {
      const d = btDev(m[1]);
      if (!d) return err(404, 'unknown_device', 'Dieses Gerät ist nicht gekoppelt.');
      snd.bt.devices = snd.bt.devices.filter(x => x !== d); snd.bt.rev++;
      return {ok: true, removed: d.address};
    }],
    ['GET', /^\/api\/sound\/disco$/, () => discoView()],
    ['PUT', /^\/api\/sound\/disco$/, (m, b) => {
      for (const id of b.sound_ids) if (!sndOf(id)) return err(422, 'unknown_sound', 'Ein Titel ist nicht in der Bibliothek.');
      snd.disco.sound_ids = [...new Set(b.sound_ids)];
      if (b.shuffle !== undefined) snd.disco.shuffle = b.shuffle;
      if (b.repeat !== undefined) snd.disco.repeat = b.repeat;
      return discoView();
    }],
    ['POST', /^\/api\/sound\/disco\/play$/, () => {
      if (snd.locked) return lockedErr();
      prune();
      if (snd.music && !snd.held) { if (snd.music.userPaused) { snd.music.userPaused = false; snd.music.t0 = now(); snd.music.pausedAt = null; } return {ok: true, tile_id: snd.music.tile_id}; }
      return discoStart(0);
    }],
    ['POST', /^\/api\/sound\/disco\/pause$/, () => {
      prune();
      if (!snd.music || snd.held) return err(409, 'not_playing', 'Es läuft keine Musik.');
      if (!snd.music.userPaused) { snd.music.offset = pos(snd.music); snd.music.pausedAt = now(); snd.music.userPaused = true; }
      return {ok: true};
    }],
    ['POST', /^\/api\/sound\/disco\/next$/, () => {
      if (snd.locked) return lockedErr();
      const i = snd.disco.sound_ids.indexOf(snd.disco.tile);
      return discoStart(i + 1);
    }],
    ['GET', /^\/api\/sound\/status$/, () => snapshot()],
    ['POST', /^\/api\/sound\/play$/, (m, b) => {
      if (snd.locked) return lockedErr();
      const tl = tile(b.tile_id);
      if (!tl) return err(404, 'not_found', 'Kachel nicht gefunden.');
      if (!tl.sound_id) return err(409, 'no_sound', 'Die Kachel hat keine Sounddatei.');
      startVoice(tl, 'manual'); return {ok: true, tile_id: tl.id};
    }],
    ['POST', /^\/api\/sound\/play_event$/, (m, b) => {
      if (snd.locked) return lockedErr();
      const pl = snd.board.playlists.find(p => p.id === snd.board.events[b.event]?.playlist_id);
      const tl = pl && tile(pl.tile_ids[0]);
      if (!tl) return err(409, 'nothing_to_play', 'Dem Ereignis ist keine abspielbare Playlist zugeordnet.');
      startVoice(tl, 'event'); return {ok: true, event: b.event, tile_id: tl.id};
    }],
    ['POST', /^\/api\/sound\/stop$/, (m, b) => {
      const layer = b.layer || 'all';
      let n = 0;
      if (layer !== 'effects' && snd.music) { snd.music = null; snd.held = null; n++; }
      if (layer !== 'music') { n += snd.effects.length; snd.effects = []; }
      return {ok: true, stopped: n};
    }],
    ['POST', /^\/api\/sound\/lock$/, () => {
      prune(); snd.locked = true; snd.effects = [];
      if (snd.music && !snd.held) { snd.held = {pos: pos(snd.music)}; snd.music.offset = snd.held.pos; snd.music.pausedAt = now(); }
      return {ok: true, locked: true};
    }],
    ['POST', /^\/api\/sound\/unlock$/, (m, b) => {
      snd.locked = false;
      let resumed = false;
      if (snd.music && snd.held) {
        if (b.resume === false) snd.music = null;
        else { snd.music.t0 = now(); snd.music.pausedAt = null; resumed = true; }
        snd.held = null;
      }
      return {ok: true, locked: false, resumed};
    }],
    ['POST', /^\/api\/sound\/volume$/, (m, b) => { Object.assign(snd.volume, b); return {...snd.volume}; }],
    ['GET', /^\/api\/sound\/board$/, () => snd.board],
    ['GET', /^\/api\/sound\/notices$/, () => []],
    ['POST', /^\/api\/sound\/notices\/dismiss$/, () => ({ok: true})],
    ['PUT', /^\/api\/sound\/board$/, (m, b) => { snd.board = {...b, updated_at: Math.floor(now() / 1000)}; return snd.board; }],
    ['GET', /^\/api\/sound\/library$/, () => libView()],
    ['POST', /^\/api\/sound\/library\/upload$/, (m, b) => {
      const added = [], rejected = [];
      for (const f of b.getAll?.('files') || []) {
        if (/\.(exe|txt|pdf)$/i.test(f.name)) rejected.push({name: f.name, reason: 'bad_type'}); else added.push(addSound(f.name, f.size));
      }
      return {added, rejected};
    }],
    ['POST', /^\/api\/sound\/library\/zip$/, () => ({added: [addSound('Tore.zip/Torjubel A.mp3', 3e6), addSound('Tore.zip/Torjubel B.mp3', 3.4e6)], rejected: [{name: 'Notiz.txt', reason: 'bad_type'}]})],
    ['PATCH', /^\/api\/sound\/library\/([^/]+)$/, (m, b) => { const s = sndOf(m[1]); if (!s) return err(404, 'not_found', 'Sound nicht gefunden.'); s.name = b.name; return s; }],
    ['DELETE', /^\/api\/sound\/library\/([^/]+)$/, m => {
      const u = usages(m[1]);
      if (u.length) return err(409, 'in_use', 'Der Sound wird von Kacheln benutzt.', {usages: u});
      snd.sounds = snd.sounds.filter(s => s.id !== m[1]); return {ok: true};
    }],
    ['GET', /^\/api\/sound\/usb$/, () => ({volumes: params.get('usb') === '0' ? [] : USB})],
    ['GET', /^\/api\/sound\/usb\/files$/, () => ({files: USB_FILES})],
    ['POST', /^\/api\/sound\/usb\/import$/, (m, b) => ({added: b.paths.map(p => addSound(p, USB_FILES.find(f => f.path === p)?.size || 1e6)), rejected: []})],
    ['POST', /^\/api\/sound\/board\/import$/, (m, b) => ({applied: !b.dry_run, board: snd.board, report: REPORT})],
    ['GET', /^\/api\/sound\/settings$/, () => ({output_device: snd.device, duck_level: snd.duck, stoppage_delay_s: snd.delay, volume: {...snd.volume}})],
    ['PUT', /^\/api\/sound\/settings$/, (m, b) => {
      if (b.output_device !== undefined) snd.device = b.output_device;
      if (b.duck_level !== undefined) snd.duck = b.duck_level;
      if (b.stoppage_delay_s !== undefined) snd.delay = b.stoppage_delay_s;
      return {output_device: snd.device, duck_level: snd.duck, stoppage_delay_s: snd.delay, volume: {...snd.volume}};
    }],
    ['GET', /^\/api\/sound\/devices$/, () => ({devices: [{name: 'alsa_output.usb-Behringer_UCA202-00.analog-stereo', device: 'pipewire/alsa_output.usb-Behringer_UCA202-00.analog-stereo'},
      {name: 'alsa_output.platform-bcm2835_audio.stereo-fallback', device: 'pipewire/alsa_output.platform-bcm2835_audio.stereo-fallback'}]})],
    ['POST', /^\/api\/sound\/test_tone$/, () => { if (snd.locked) return lockedErr(); snd.effects.push({tile_id: 'test_tone', name: 'Testton', t0: now(), dur: 3000, offset: 0}); return {ok: true}; }],
  );
  const hooks = {
    snapshot, state: snd,
    play: id => { const tl = tile(id); if (tl) startVoice(tl, 'manual'); },
    lock: () => ROUTES.find(r => r[1].test('/api/sound/lock'))[2](),
    // external source for screenshots: setExternal({source: null, ...}) (without a connected Bluetooth phone)
    setExternal: o => Object.assign(snd.ext, o),
    // Bluetooth for screenshots: setBluetooth({available: false, reason: 'no_adapter'}), btRequest('Pixel 8', 482915)
    setBluetooth: o => { Object.assign(snd.bt, o); snd.bt.rev++; },
    btPairing: () => { snd.bt.pairUntil = now() + 120000; snd.bt.rev++; },
    btRequest: (name, passkey) => { snd.bt.pairUntil = snd.bt.pairUntil || now() + 120000;
      snd.bt.request = {id: 'r' + Math.floor(Math.random() * 1e6), kind: passkey == null ? 'authorize' : 'confirm', address: 'AA:BB:CC:DD:EE:09', name,
        passkey: passkey == null ? null : String(passkey).padStart(6, '0')}; snd.bt.rev++; },
    // upload with a simulated progress, used by admin-sound.js instead of XMLHttpRequest
    upload: (path, form, onProgress) => new Promise(resolve => {
      let p = 0;
      const timer = setInterval(() => {
        p += 0.12; onProgress(Math.min(1, p));
        if (p >= 1) { clearInterval(timer); const r = ROUTES.find(x => x[0] === 'POST' && x[1].test(path))[2]([], form); resolve(r); }
      }, window.__panelMock?.uploadMs ?? 180);
    }),
  };
  if (q === 'playing') { hooks.play('g2'); }
  return hooks;
}
