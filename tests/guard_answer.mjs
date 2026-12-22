// The checks' own requests answer the question before a game is replaced (#442), as guard_answer.py does for the Python tests: a mode, a reset
// and Eisdisco name the game on the board at once (no 409, which Chrome would log as an error), any other request goes again with what its
// 409 names. For a check that is about the question itself, use fetch.

/** Runs in the page as in Node: ``[url, body]`` -> ``{status, body}``. */
async function answered([url, body]) {
  const go = b => fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(b)});
  let b = body;
  if (/\/api\/(preset|reset|disco)$/.test(url)) b = {...body, confirm: (await (await fetch(url.replace(/\/api\/.*/, '/api/state'))).json()).game_token};
  let r = await go(b), out = await r.json().catch(() => null);
  if (r.status === 409 && out?.detail?.confirm) { r = await go({...b, confirm: out.detail.confirm}); out = await r.json().catch(() => null); }
  return {status: r.status, ok: r.ok, body: out};
}
/** From the page (its session): the status. */
export const post = (page, p, body = {}) => page.evaluate(answered, [p, body]).then(r => r.status);
/** From the page: ``{status, ok, body}``. */
export const postIn = (page, p, body = {}) => page.evaluate(answered, [p, body]);
/** From Node: ``{status, ok, body}``. */
export const postTo = (base, p, body = {}) => answered([base + p, body]);
