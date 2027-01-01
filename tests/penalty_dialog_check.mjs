// Runs the real stadionuhr/web/panel/dialogs.js under node with a stubbed core.js and drives the "Strafe" dialog
// (penaltyDialog): usage `node penalty_dialog_check.mjs <dialogs.js> <team> <number digits or ""> <kind id>`, e.g.
// `... guest 17 2+10`. The number is typed on the dialog's keypad, then the kind button is tapped. Prints JSON
// {calls: [{url, body}], toasts: [{key, vars}], closed}. No DOM, no network.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [src, team, digits, kind] = process.argv.slice(2);
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pendialog-'));
const out = {calls: [], toasts: [], closed: false};
globalThis.__stub = {out, dialog: null};
fs.writeFileSync(path.join(dir, 'core.js'), `
const S = globalThis.__stub;
const node = (tag, props, kids) => ({tag, props: props || {}, kids: kids.flat(Infinity).filter(k => k != null),
  textContent: '', style: {}, dataset: (props && props.dataset) || {}, classList: {toggle() {}, add() {}, remove() {}},
  setAttribute() {}, addEventListener() {}, append(...k) { this.kids.push(...k); }, replaceChildren(...k) { this.kids = k; }});
export const h = (tag, ...rest) => {
  const props = rest[0] && typeof rest[0] === 'object' && !Array.isArray(rest[0]) && !rest[0].tag ? rest.shift() : {};
  return node(tag, props, rest);
};
export const t = key => key;
export const api = async (url, body) => { S.out.calls.push({url, body}); return {ok: true}; };
export class ApiError extends Error {}
export const confirmDialog = async () => false;
export const onState = () => () => {};
export const setState = () => {};
export const state = null;
export const teamName = side => side;
export const toast = (msg, vars) => { S.out.toasts.push({msg, vars: vars || null}); };
export const dialogKeys = () => {};
export const mm_ss = s => String(s);
export const repeatOnHold = el => el;
export const typedTime = () => ({});
export const local = {get: (k, d) => d, set() {}};
export const openDialog = opts => { const el = node('div', {}, []); S.dialog = el; opts.body(el, () => { S.out.closed = true; }); };
`);
fs.copyFileSync(src, path.join(dir, 'dialogs.js'));
const {penaltyDialog} = await import(pathToFileURL(path.join(dir, 'dialogs.js')).href);

const walk = (n, fn) => { if (n && typeof n === 'object') { fn(n); (n.kids || []).forEach(k => walk(k, fn)); } };
const find = (root, pred) => { let hit = null; walk(root, n => { if (!hit && pred(n)) hit = n; }); return hit; };

penaltyDialog(team);
const dlg = globalThis.__stub.dialog;
for (const d of digits) find(dlg, n => n.tag?.startsWith('button.btn.key') && n.kids[0] === d).props.onclick();
await find(dlg, n => n.tag?.includes('pen-kind') && n.props.dataset?.kind === kind).props.onclick();
fs.rmSync(dir, {recursive: true, force: true});
console.log(JSON.stringify(out));
