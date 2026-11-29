// Runs the real stadionuhr/web/panel/teamlib.js under node with stubbed browser modules and drives the "Eigenen Verein
// anlegen" form: usage `node teamlib_form_check.mjs <teamlib.js> <side> <name> <short> [<tile index>]`. Prints the JSON
// list of api calls the form made (path, body). No DOM, no network. With EXISTS_ID set, POST /api/teams answers 409
// ``exists`` naming that club id (server.py team_create).
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [src, side, name, short, tile] = process.argv.slice(2);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'teamlib-'));
const calls = [];
globalThis.__stub = {calls, dialog: null, exists: process.env.EXISTS_ID || null};
const stub = (file, body) => fs.writeFileSync(path.join(dir, file), body);
stub('core.js', `
const S = globalThis.__stub;
const node = (tag, props, kids) => ({tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null),
  value: (props && props.value) || '', style: {}, classList: {toggle() {}}, setAttribute() {}, addEventListener() {}, replaceChildren(...k) { this.kids = k; }, focus() {}});
export const h = (tag, ...rest) => {
  const props = rest[0] && typeof rest[0] === 'object' && !Array.isArray(rest[0]) && !rest[0].tag ? rest.shift() : {};
  return node(tag, props, rest);
};
export const t = key => key;
export class ApiError extends Error { constructor(status, detail) { super('api'); this.status = status; this.detail = detail; } }
export const api = async (url, body) => {
  S.calls.push({url, body});
  if (url === '/api/teams' && S.exists) throw new ApiError(409, {code: 'exists', id: S.exists, message: 'x'});
  return {id: 'x1'};
};
export const setState = () => {};
export const isAdmin = () => false;
export const confirmDialog = async () => false;
export const teamName = side => side;
export const openDialog = opts => { const el = node('div', {}, []); S.dialog = el; opts.body(el, () => {}); };
`);
stub('teamcolor.js', `export const applyTeamColor = () => {}; export const DEFAULT_COLORS = {home: '#1d5bd6', guest: '#eef4f9'};
export const PALETTE = [['blue', '#1d5bd6'], ['red', '#c8102e'], ['green', '#0a7d3e']];`);
stub('crests.js', 'export const crestPicker = () => {};');
stub('icons.js', 'export const icon = () => null;');
fs.copyFileSync(src, path.join(dir, 'teamlib.js'));
const {teamPicker} = await import(pathToFileURL(path.join(dir, 'teamlib.js')).href);

const walk = (n, fn) => { if (n && typeof n === 'object') { fn(n); (n.kids || []).forEach(k => walk(k, fn)); } };
const find = (root, pred) => { let hit = null; walk(root, n => { if (!hit && pred(n)) hit = n; }); return hit; };
const text = n => { let s = ''; walk(n, k => { if (typeof k.kids?.[0] === 'string') s += k.kids[0]; }); return s; };
const button = (root, label) => find(root, n => n.tag?.startsWith('button') && text(n).includes(label));

teamPicker(side);
await button(globalThis.__stub.dialog, 'teamlib.own').props.onclick();
const form = globalThis.__stub.dialog;
const inputs = [];
walk(form, n => { if (n.tag?.startsWith('input')) inputs.push(n); });
inputs[0].value = name;
inputs[1].value = short;
if (tile !== undefined) find(form, n => n.props['aria-label'] === 'color.red' && n.tag.includes('color-tile')).props.onclick();
calls.length = 0;
await button(form, 'teamlib.ownCreate').props.onclick();
fs.rmSync(dir, {recursive: true, force: true});
console.log(JSON.stringify(calls));
