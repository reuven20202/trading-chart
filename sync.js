/* Sync between his devices. Everything is encrypted here, with a key made from his secret code, before it leaves the
   browser; the server (cloudflare/sync-worker.js) can't read it. Each value carries the time it changed: newest wins.
   Trades (fills / removed) are merged one by one, so two devices never overwrite each other's trades. */
(() => {
'use strict';
const URL_ = 'https://trading-chart-sync.reuven20202.workers.dev/s/';
const WHOLE = ['favs', 'risk', 'tdKey', 'fhKey', 'ghToken', 'freeOrders', 'recent', 'rulesSent'], PREFIX = ['plan_', 'alerts_'];
const ABC = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';   // no 0/O/1/I
const get = k => { try { return localStorage.getItem(k); } catch { return null; } };
const parse = (s, d) => { try { return JSON.parse(s) ?? d; } catch { return d; } };
let applying = false, keys = null, busy = false, again = false, timer = 0, status = { state: 'off' };

const rawSet = Storage.prototype.setItem, rawDel = Storage.prototype.removeItem;
const mine = k => WHOLE.includes(k) || k === 'fills' || k === 'notTaken' || PREFIX.some(p => k.startsWith(p));
const poke = k => { if (!applying && mine(String(k)) && get('syncCode')) { clearTimeout(timer); timer = setTimeout(run, 700); } };
Storage.prototype.setItem = function (k, v) { rawSet.call(this, k, v); if (this === localStorage) poke(k); };
Storage.prototype.removeItem = function (k) { rawDel.call(this, k); if (this === localStorage) poke(k); };

function flat() {   // {name: string value}
  const o = {};
  for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (WHOLE.includes(k) || PREFIX.some(p => k.startsWith(p))) o[k] = get(k); }
  for (const [id, v] of Object.entries(parse(get('fills'), {}))) o['fills/' + id] = JSON.stringify(v);
  for (const id of parse(get('notTaken'), [])) o['notTaken/' + id] = '1';
  return o;
}
function apply(doc, before) {   // write what changed on the other device; returns the changed storage keys
  const changed = new Set(), fills = {}, gone = [];
  applying = true;
  try {
    for (const [k, e] of Object.entries(doc)) {
      if (k.startsWith('fills/')) { if (e.v != null) fills[k.slice(6)] = parse(e.v, null); }
      else if (k.startsWith('notTaken/')) { if (e.v != null) gone.push(k.slice(9)); }
      else if (!mine(k)) continue;
      else if ((before[k] ?? null) !== e.v) { if (e.v == null) localStorage.removeItem(k); else localStorage.setItem(k, e.v); changed.add(k); continue; }
      if ((before[k] ?? null) !== e.v) changed.add(k.split('/')[0]);
    }
    if (changed.has('fills')) localStorage.setItem('fills', JSON.stringify(fills));
    if (changed.has('notTaken')) localStorage.setItem('notTaken', JSON.stringify(gone));
  } finally { applying = false; }
  return changed;
}

const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
const b64 = u => { let s = ''; for (let i = 0; i < u.length; i += 8192) s += String.fromCharCode(...u.subarray(i, i + 8192)); return btoa(s); };
const un64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const clean = c => String(c || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
async function derive(code) {
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(code), 'PBKDF2', false, ['deriveBits']);
  const bits = new Uint8Array(await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: new TextEncoder().encode('trading-chart-sync-v1'), iterations: 200000 }, base, 512));
  return { code, id: hex(bits.slice(0, 32)), aes: await crypto.subtle.importKey('raw', bits.slice(32), 'AES-GCM', false, ['encrypt', 'decrypt']) };
}
async function seal(k, o) { const iv = crypto.getRandomValues(new Uint8Array(12)); return b64(iv) + '.' + b64(new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k.aes, new TextEncoder().encode(JSON.stringify(o))))); }
async function unseal(k, s) { const [iv, d] = s.split('.'); return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: un64(iv) }, k.aes, un64(d)))); }
async function read(k, v) { const r = await fetch(URL_ + k.id + '?v=' + v, { cache: 'no-store' }); if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }

const say = s => { status = s; window.dispatchEvent(new CustomEvent('sync-status', { detail: s })); };
async function run() {
  const code = get('syncCode'); if (!code) return say({ state: 'off' });
  if (busy) { again = true; return; }
  busy = true;
  try {
    if (!keys || keys.code !== code) keys = await derive(code);
    for (let n = 0; n < 5; n++) {
      const sh = parse(get('syncDoc'), { v: 0, doc: {} }), now = Date.now(), f = flat(), doc = { ...sh.doc };
      let dirty = !!sh.dirty;
      for (const k of new Set([...Object.keys(f), ...Object.keys(doc)])) {
        const v = f[k] ?? null; if (doc[k] ? doc[k].v === v : v == null) continue;
        doc[k] = { v, t: sh.join ? 1 : Math.max(now, (doc[k] ? doc[k].t : 0) + 1) }; dirty = true;   // joining device: its old values lose
      }
      const r = await read(keys, sh.v);
      let v = r.v;
      if (r.data) {
        const other = await unseal(keys, r.data); dirty = false;
        for (const k in other) if (!doc[k] || other[k].t > doc[k].t || (other[k].t === doc[k].t && String(other[k].v) > String(doc[k].v))) doc[k] = other[k];
        for (const k in doc) if (!other[k] || other[k].t !== doc[k].t || other[k].v !== doc[k].v) dirty = true;
      } else if (r.v === 0) dirty = true;
      if (dirty) {
        const p = await fetch(URL_ + keys.id, { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ base: v, data: await seal(keys, doc) }) });
        if (p.status === 409) continue;   // the other device wrote in between: read again and merge
        if (!p.ok) throw new Error('HTTP ' + p.status);
        v = (await p.json()).v;
      }
      if (get('syncCode') !== code) return;   // disconnected meanwhile
      const live = flat(); let moved = false;   // edited while we were talking to the server? keep the edit, sync it next
      for (const k of new Set([...Object.keys(f), ...Object.keys(live)])) if (f[k] !== live[k]) moved = true;
      if (moved) { again = true; if (n < 4) continue; }
      const ch = apply(doc, f);
      rawSet.call(localStorage, 'syncDoc', JSON.stringify({ v, doc }));
      say({ state: 'ok', at: Date.now() });
      if (ch.size) window.dispatchEvent(new CustomEvent('sync-applied', { detail: ch }));
      return;
    }
    throw new Error('conflict');
  } catch (e) { say({ state: 'err', why: e.message }); }
  finally { busy = false; if (again) { again = false; clearTimeout(timer); timer = setTimeout(run, 500); } }
}

window.Sync = {
  code: () => get('syncCode'), status: () => status, now: run,
  pretty: c => (c.match(/.{1,4}/g) || []).join('-'),
  async start() {
    const r = crypto.getRandomValues(new Uint8Array(20)), c = [...r].map(x => ABC[x % 32]).join('');
    localStorage.removeItem('syncDoc'); localStorage.setItem('syncCode', c); await run(); return c;
  },
  async join(raw) {   // returns an error text, or null when connected
    const c = clean(raw); if (c.length !== 20) return 'הקוד צריך להכיל 20 אותיות ומספרים.';
    try {
      const k = await derive(c), r = await read(k, -1);
      if (!r.v) return 'הקוד לא נמצא. בדוק שהעתקת אותו במדויק מהמכשיר השני.';
      keys = k;
    } catch { return 'אין חיבור לשרת הסנכרון. נסה שוב.'; }
    localStorage.setItem('syncDoc', JSON.stringify({ v: 0, doc: {}, join: true })); localStorage.setItem('syncCode', c);
    await run(); return status.state === 'ok' ? null : 'החיבור נכשל. נסה שוב.';
  },
  stop() { localStorage.removeItem('syncCode'); localStorage.removeItem('syncDoc'); keys = null; say({ state: 'off' }); },
};
document.addEventListener('visibilitychange', () => { if (!document.hidden) run(); });
window.addEventListener('online', run);
setInterval(() => { if (!document.hidden && get('syncCode')) run(); }, 15000);
if (get('syncCode')) run();
})();
