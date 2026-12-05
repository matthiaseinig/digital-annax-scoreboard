// The touch picker for a playlist (issue #179, docs/SOUND.md "Playlist picker"): one button that shows the current list; a tap opens a
// sheet with large rows (70 px at least), the current list marked, the number of songs on each row and group headings (Spiel, Eisdisco,
// Weitere, Eigene) in the stored order (player-math.js orderedLists). It replaces the native dropdown on every page that picks a playlist
// (Musik, the music modes, pregame, Eismeister, trainer phone). ``manage`` (optional) adds the way to create, rename and delete lists.
import {h, openDialog, t} from './core.js';
import {icon} from './icons.js';
import {groupedLists} from './player-math.js';

/** playlistPicker({cls, label, onPick, manage, empty, labelOf, hintOf}) -> {el, set(lists, id), setDisabled(bool), open()}.
 * ``label``: the aria label and the sheet's title; ``onPick(id)`` is called once per tap on another or the same row (the sheet closes);
 * ``manage()`` (optional) is called from the sheet's "Playlists verwalten"; ``labelOf(list)`` the row's name (default the list's name);
 * ``empty``: the button's text without a list; ``hintOf(list)`` the small text right of it (default the number of songs).
 * ``none`` (optional, a text): a first row without a list (id "") that picks "nothing" (Admin > Sounds, an event without music). */
export function playlistPicker({cls = '', label, onPick, manage = null, none = null, empty = t('player.noPlaylist'), labelOf = p => p.name, hintOf = p => t('player.count', {n: p.tracks?.length ?? 0})}) {
  let lists = [], sel = null;
  const name = h('span.plp-name');
  const el = h('button.pl-picker.plp-btn' + (cls ? '.' + cls.split(' ').join('.') : ''), {type: 'button', 'aria-label': label, 'aria-haspopup': 'dialog', title: label, onclick: () => open()},
    name, h('span.plp-chev', {'aria-hidden': 'true'}, icon('up', 22)));

  function open() {
    if (el.disabled) return;
    openDialog({
      title: label, className: 'pl-sheet', onClose: () => el.focus(),      // the focus goes back to the button
      body: (box, close) => {
        const groups = groupedLists(lists);
        const headings = groups.length > 1;
        const list = h('div.pl-sheet-list', {role: 'listbox', 'aria-label': label});
        if (none) list.append(h('button.pl-sheet-row', {type: 'button', role: 'option', 'aria-selected': String(!sel), dataset: {id: ''}, onclick: () => { close(); onPick(''); }},
          h('span.pl-sheet-check', {'aria-hidden': 'true'}, !sel ? icon('check', 26) : null), h('span.pl-sheet-name', none), h('span.pl-sheet-count')));
        for (const g of groups) {
          if (headings) list.append(h('h3.pl-sheet-group', {dataset: {group: g.group}}, t('player.group.' + g.group)));
          for (const p of g.items) {
            const on = p.id === sel;
            list.append(h('button.pl-sheet-row', {type: 'button', role: 'option', 'aria-selected': String(on), dataset: {id: p.id},
              onclick: () => { close(); onPick(p.id); }},
            h('span.pl-sheet-check', {'aria-hidden': 'true'}, on ? icon('check', 26) : null),
            h('span.pl-sheet-name', labelOf(p)), h('span.pl-sheet-count', h('span.pl-sheet-sep', {'aria-hidden': 'true'}, '\u00b7 '), h('span.sr-only', ', '), hintOf(p))));
          }
        }
        box.append(list);
        if (manage) box.append(h('div.pl-sheet-foot', h('button.btn.btn-large', {type: 'button', onclick: () => { close(); manage(); }},
          icon('edit', 24), h('span', t('player.manage')))));
        const cur = list.querySelector('[aria-selected="true"]');
        if (cur) list.scrollTop = Math.max(0, cur.offsetTop - list.clientHeight / 2 + cur.offsetHeight / 2);
        // the keys: up and down (also Home and End) move between the rows; the focus starts on the current list
        list.addEventListener('keydown', e => {
          const rows = [...list.querySelectorAll('.pl-sheet-row')];
          const at = rows.indexOf(document.activeElement);
          const to = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: rows.length - 1}[e.key];
          if (to === undefined || !rows.length) return;
          e.preventDefault();
          rows[Math.max(0, Math.min(rows.length - 1, to))].focus();
        });
        (cur || list.querySelector('.pl-sheet-row'))?.focus({preventScroll: true});
      },
    });
  }

  return {
    el, open,
    /** The lists to offer and the selected id (the button shows its name; none: the placeholder). */
    set(next, id) {
      lists = next;
      sel = id;
      const p = lists.find(x => x.id === id);
      name.textContent = p ? labelOf(p) : none && !id ? none : empty;
      el.dataset.value = id || '';
    },
    setDisabled(v) { el.disabled = !!v; },
  };
}
