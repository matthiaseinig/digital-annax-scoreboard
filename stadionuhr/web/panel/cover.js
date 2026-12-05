// The cover of a song, a square thumbnail with rounded corners: everywhere a song is shown (the player's now-playing, the list
// rows, the Spiel strip, the Eismeister, the trainer, the pregame). The picture is derived on the device from the song file and
// served by GET /api/sound/library/<id>/cover (docs/SOUND.md "Titelbilder"). Without a picture, or until it has loaded, the
// neutral music note shows: the square has its size from CSS, so nothing moves when the picture arrives.
import {h} from './core.js';
import {icon} from './icons.js';

// ``version`` (the server's ``cover`` / ``cover_v``, a hash of the stored picture) is in the URL, so a cover derived again is fetched at once
export const coverUrl = (id, version) => '/api/sound/library/' + encodeURIComponent(id) + '/cover' + (version ? '?v=' + encodeURIComponent(version) : '');
const NOTE = {sm: 22, md: 28, lg: 44};

/** A thumbnail. ``size``: sm (list rows), md (strips and cards), lg (the player's now-playing). ``set(soundId, hasCover)`` shows the
 * cover of a library sound; ``version`` is the picture's version string from the server (empty: the sound has no cover, the
 * placeholder stays and nothing is requested). With ``fetch: false`` the picture is never requested (the unpaired viewer, whom
 * the route answers 401); a trainer phone may read it. */
export function coverThumb(size = 'md', {fetch = true} = {}) {
  const el = h('span.cover.cover-' + size, {'aria-hidden': 'true'}, icon('music', NOTE[size] || NOTE.md));
  let shown = '';
  return {
    el,
    set(soundId, version) {
      const want = fetch && soundId && version ? String(soundId) + '|' + version : '';
      if (want === shown) return;
      shown = want;
      el.classList.remove('has');
      el.querySelector('img')?.remove();
      if (!want) return;
      const img = h('img', {alt: '', loading: 'lazy', decoding: 'async', draggable: 'false'});
      img.onload = () => { if (shown === want) el.classList.add('has'); };
      img.onerror = () => { if (shown === want) img.remove(); };
      const [sid, ver] = want.split('|');
      img.src = coverUrl(sid, ver);
      el.append(img);
    },
  };
}

/** A thumbnail for a row that never changes its song (a list row). */
export function coverEl(size, soundId, version) {
  const c = coverThumb(size);
  c.set(soundId, version);
  return c.el;
}
