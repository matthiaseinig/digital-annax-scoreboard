// Runs the real stadionuhr/web/panel/teamedit.js under node with stubbed browser modules and a small fake of the team
// routes (POST /api/team/{side}, PATCH /api/teams/{club_id}), and drives the dialog the way a user does: typing, Tab,
// "In der Bibliothek speichern", "Farbe als Heim-/Auswärtstrikot speichern". Usage `node teamedit_club_check.mjs
// <teamedit.js>`. Prints {<scenario>: {calls, toasts, clubs, side, fields, ...}} as JSON. No DOM, no network.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [src] = process.argv.slice(2);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'teamedit-check-'));
const S = globalThis.__stub = {calls: [], toasts: [], listeners: [], handle: null, inflight: 0};
globalThis.document = {activeElement: null};
const stub = (file, body) => fs.writeFileSync(path.join(dir, file), body);
stub('core.js', `
const S = globalThis.__stub;
const node = (tag, props, kids) => {
  const n = {tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null), value: '', ev: {}, style: {},
    classList: {toggle() {}}, setAttribute() {}, focus() {}, blur() {}};
  n.addEventListener = (type, fn) => { (n.ev[type] = n.ev[type] || []).push(fn); };
  return n;
};
export const h = (tag, ...rest) => {
  const props = rest[0] && typeof rest[0] === 'object' && !Array.isArray(rest[0]) && !rest[0].tag ? rest.shift() : {};
  return node(tag, props, rest);
};
export const t = key => key;
export let state = null;
export const setState = s => { state = s; S.listeners.forEach(fn => fn(s)); };
export const onState = fn => { S.listeners.push(fn); return () => {}; };
export const toast = (msg, kind) => S.toasts.push(msg);
export const teamName = s => s;
export const openDialog = opts => { const el = node('div', {}, []); el.append = (...k) => { el.kids.push(...k); }; S.dialog = el; opts.body(el, () => {}); };
export const api = async (url, body, opts = {}) => {
  const method = opts.method || (body === undefined ? 'GET' : 'POST');
  // inflight: requests sent and not answered yet when this one was sent (a library save must wait for the name saves)
  S.calls.push({url, method, body: body === undefined ? null : body, inflight: S.inflight});
  S.inflight += 1;
  await new Promise(r => setTimeout(r, 5));          // the network: answers come later
  try { return S.handle(url, method, body); } finally { S.inflight -= 1; }
};
`);
stub('crests.js', 'export const crestPicker = () => {};');
stub('teamcolor.js', 'export const colorDialog = () => {};');
stub('teamlib.js', 'export const teamPicker = () => {};');
stub('ho.js', 'export const provenanceRow = () => ({el: null, update() {}});');
fs.copyFileSync(src, path.join(dir, 'teamedit.js'));
const {teamEditDialog} = await import(pathToFileURL(path.join(dir, 'teamedit.js')).href);
const core = await import(pathToFileURL(path.join(dir, 'core.js')).href);

// ---- a fake of the server's team routes: one side (home) and the clubs of the library -----------------------------
function fakeServer(clubs, side, {failName = false} = {}) {
  const srv = {clubs, side};
  const view = () => {
    const c = side.club_id ? clubs[side.club_id] : null;
    return {clock: {}, color_clash: false, guest: {name: null, short: null, club_id: null, abbr: '', aliases: [], jersey: null, color: '#eef4f9', jerseys: null},
      home: {name: side.name, short: side.short, club_id: side.club_id, jersey: side.jersey, color: side.color,
        abbr: c ? c.abbr : '', aliases: c ? [...c.aliases] : [], jerseys: c ? {home: c.color, away: c.color_away} : null}};
  };
  srv.view = view;
  srv.handle = (url, method, body) => {
    if (method === 'POST' && url === '/api/team/home') {
      if ('name' in body) {
        if (failName) throw {status: 503, detail: {code: 'library_unavailable', message: 'x'}};
        const nm = body.name.trim();
        if (nm !== (side.name || '')) {
          if (!nm) Object.assign(side, {name: null, club_id: null});
          else {
            let id = Object.keys(clubs).find(k => clubs[k].name === nm);
            if (!id) {               // a new name: a new club (server.py team_set), short only when typed with it on an empty side
              id = 'idC';
              clubs[id] = {name: nm, short: side.name ? '' : body.short || '', abbr: '', aliases: [], color: side.color, color_away: null};
            }
            Object.assign(side, {name: nm, club_id: id, short: clubs[id].short || null, jersey: 'home'});
          }
        }
        if ('short' in body && body.short !== (side.short || '')) side.short = body.short || null;
      }
      if (body.jersey) {
        const c = clubs[side.club_id];
        side.jersey = body.jersey;
        if (body.jersey !== 'custom') side.color = body.jersey === 'home' ? c.color : c.color_away;
      }
      return view();
    }
    const m = /^\/api\/teams\/(\w+)$/.exec(url);
    if (method === 'PATCH' && m) {
      const c = clubs[m[1]];
      if (!c) throw {status: 404, detail: {code: 'unknown_club', message: 'x'}};
      if ('short' in body) c.short = body.short.trim();
      if ('abbr' in body) c.abbr = body.abbr.trim();
      if ('aliases' in body) c.aliases = [...body.aliases];
      if ('color_home' in body) c.color = body.color_home;
      if ('color_away' in body) c.color_away = body.color_away;
      if (side.club_id === m[1] && 'short' in body) side.short = c.short || null;
      return {team: {id: m[1], ...c}, state: view()};
    }
    throw {status: 500, detail: 'unexpected ' + method + ' ' + url};
  };
  return srv;
}

// ---- driving the dialog --------------------------------------------------------------------------------------------
const walk = (n, fn) => { if (n && typeof n === 'object') { fn(n); (n.kids || []).forEach(k => walk(k, fn)); } };
const button = label => { let hit = null; walk(S.dialog, n => { if (!hit && n.tag?.startsWith('button') && n.kids.includes(label)) hit = n; }); return hit; };
const inputs = () => { const out = []; walk(S.dialog, n => { if (n.tag?.startsWith('input')) out.push(n); }); return out; };
const fire = (n, type) => (n.ev[type] || []).forEach(fn => fn({key: ''}));
const tick = (ms = 1) => new Promise(r => setTimeout(r, ms));
let focusValue = null;
const focus = n => { document.activeElement = n; focusValue = n ? n.value : null; };
const type = (n, text) => { focus(n); n.value = text; fire(n, 'input'); };
const tab = (n, next = null) => { const changed = n.value !== focusValue; focus(next); if (changed) fire(n, 'change'); };
const tap = label => { const b = button(label); return b.disabled ? Promise.resolve('disabled') : b.props.onclick(); };
const until = async cond => { for (let i = 0; i < 200 && !cond(); i++) await tick(); };

async function scenario(clubs, side, opts, drive) {
  S.calls = []; S.toasts = []; S.listeners = [];
  const srv = fakeServer(clubs, side, opts);
  S.handle = srv.handle;
  core.setState(srv.view());
  teamEditDialog('home');
  const out = await drive(inputs());
  await tick(40);
  const [name, short, abbr, aliases] = inputs();
  return {calls: S.calls, toasts: S.toasts, clubs, side: srv.view().home,
    fields: {name: name.value, short: short.value, abbr: abbr.value, aliases: aliases.value}, ...out};
}

const results = {};
const empty = () => ({name: null, short: null, club_id: null, jersey: null, color: '#1d5bd6'});

// the review's flow: empty side, "Neuer Club", Tab, "NEU", Tab, abbreviation "NC", save
results.new_club = await scenario({}, empty(), {}, async ([name, short, abbr]) => {
  const disabledBefore = button('tedit.saveLib').disabled === true;
  type(name, 'Neuer Club'); tab(name, short);            // name save 1 in flight
  type(short, 'NEU'); tab(short, null);                  // name save 2 queued behind it
  await until(() => !abbr.disabled);                     // the club exists once save 1 answered
  type(abbr, 'NC');
  await tap('tedit.saveLib');                            // save 2 may still be in flight: the PATCH waits for it
  return {disabled_before: disabledBefore};
});

// a push puts club B on the side while the short field has the focus; the saves go to B
const clubAB = () => ({idA: {name: 'Club A', short: 'A', abbr: '', aliases: [], color: '#c8102e', color_away: '#eef4f9'},
  idB: {name: 'Club B', short: 'B', abbr: 'CB', aliases: ['Bee'], color: '#0b2a5b', color_away: '#ffd700'}});
{
  const clubs = clubAB();
  const side = {name: 'Club A', short: 'A', club_id: 'idA', jersey: 'custom', color: '#123456'};
  results.pushed_club = await scenario(clubs, side, {}, async ([, short]) => {
    focus(short);
    Object.assign(side, {name: 'Club B', short: 'B', club_id: 'idB'});      // another panel loaded club B
    core.setState(fakeServer(clubs, side).view());
    await tap('tedit.saveLib');
    side.jersey = 'custom';
    await tap('tedit.saveHome');
    side.jersey = 'custom'; side.color = '#123456';
    core.setState(fakeServer(clubs, side).view());
    await tap('tedit.saveAway');
    return {};
  });
}

// the rename to a new name fails: no library write lands on the club still on the side
{
  const clubs = clubAB();
  const side = {name: 'Club A', short: 'A', club_id: 'idA', jersey: 'home', color: '#c8102e'};
  results.failed_name = await scenario(clubs, side, {failName: true}, async ([name, , abbr]) => {
    type(name, 'Club Z'); tab(name, abbr);
    type(abbr, 'ZZ');
    await tap('tedit.saveLib');
    return {};
  });
}

// an alias with a comma round-trips: the field joins with "; " and splits on newlines and semicolons only
{
  const clubs = {idB: {name: 'Club B', short: 'B', abbr: 'CB', aliases: ['Bee, Inc', 'Bumble'], color: '#0b2a5b', color_away: '#ffd700'}};
  const side = {name: 'Club B', short: 'B', club_id: 'idB', jersey: 'home', color: '#0b2a5b'};
  results.comma_alias = await scenario(clubs, side, {}, async ([, , , aliases]) => {
    const shown = aliases.value;
    type(aliases, shown + '; Hum, Bug\nWasp');
    await tap('tedit.saveLib');
    return {shown};
  });
}

console.log(JSON.stringify(results));
fs.rmSync(dir, {recursive: true, force: true});
