/* הגרף של ראובן — live charts (Binance / Finnhub / Twelve Data) + Claude's analysis overlay */
(() => {
'use strict';
const LW = window.LightweightCharts;
const $ = id => document.getElementById(id);
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} }
};

// ---------- symbols ----------
const CRYPTO = ['BTC','ETH','SOL','XRP','BNB','ADA','DOGE','AVAX','DOT','LINK','POL','LTC','TRX','SHIB','TON','SUI','PEPE','NEAR','ATOM','UNI','ARB','OP','APT','XLM','BCH','HBAR','FIL','INJ','RNDR','RENDER','WIF','BONK','SEI','TIA','FET'];
const ALIAS = {'ביטקוין':'BTC','אתריום':'ETH','סולנה':'SOL','ריפל':'XRP','דוג':'DOGE','טסלה':'TSLA','אפל':'AAPL','אנבידיה':'NVDA','מיקרוסופט':'MSFT','אמזון':'AMZN','גוגל':'GOOGL','מטא':'META','נטפליקס':'NFLX','פלנטיר':'PLTR','אסאנדפי':'SPY','נאסדק':'QQQ'};
const DEFAULT_WATCH = ['BTC','ETH','SOL','TSLA','NVDA','AAPL','SPY','QQQ'];

function resolve(raw) {
  let s = (raw || '').trim();
  s = (ALIAS[s] || s).toUpperCase().replace(/[^A-Z0-9.\-^]/g, '');
  if (!s) return null;
  if (s.endsWith('USDT')) s = s.slice(0, -4);
  if (s.endsWith('-USD')) s = s.slice(0, -4);
  if (CRYPTO.includes(s)) return { key: s, kind: 'crypto', display: s + '/USDT', binance: s + 'USDT' };
  return { key: s, kind: 'stock', display: s, td: s };
}

// ---------- timeframes ----------
const TFS = [
  { id: '1m', label: '1m', bn: '1m', td: '1min', sec: 60 },
  { id: '5m', label: '5m', bn: '5m', td: '5min', sec: 300 },
  { id: '15m', label: '15m', bn: '15m', td: '15min', sec: 900 },
  { id: '1h', label: '1H', bn: '1h', td: '1h', sec: 3600 },
  { id: '4h', label: '4H', bn: '4h', td: '4h', sec: 14400 },
  { id: '1d', label: '1D', bn: '1d', td: '1day', sec: 86400 },
  { id: '1w', label: '1W', bn: '1w', td: '1week', sec: 604800 },
];
const IND = [
  { id: 'ema', label: 'EMA' }, { id: 'bb', label: 'BB' }, { id: 'vol', label: 'Vol' },
  { id: 'rsi', label: 'RSI' }, { id: 'macd', label: 'MACD' }, { id: 'ana', label: 'ניתוח' },
];

const state = {
  sym: null, tf: store.get('tf', '4h'),
  on: store.get('ind', { ema: true, bb: false, vol: true, rsi: true, macd: false, ana: true }),
  bars: [], ws: null, poll: null, gen: 0, analysis: null, index: {},
  // favorites (⭐): his own list, kept in this browser. First time: start from the old chips bar so nothing disappears.
  favs: store.get('favs', null) || store.get('watch', DEFAULT_WATCH),
};

// ---------- icons (self-hosted sprite in index.html) ----------
function icon(name, cls) {
  const NS = 'http://www.w3.org/2000/svg';
  const s = document.createElementNS(NS, 'svg'); s.setAttribute('class', 'ic' + (cls ? ' ' + cls : '')); s.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS(NS, 'use'); u.setAttribute('href', '#i-' + name); s.append(u); return s;
}
const add = (p, tag, cls, t) => { const x = document.createElement(tag); if (cls) x.className = cls; if (t != null) x.textContent = t; p.append(x); return x; };
const usd = v => '\u200e' + (v < 0 ? '-' : '+') + '$' + Math.abs(v).toFixed(2);   // the mark keeps the sign on the left inside Hebrew text

// ---------- theme: dark (default) / light / auto ----------
const THEME = {
  dark: { bg: '#161a22', ink: '#c7cdd8', grid: '#1f2430', border: '#2a3040', page: '#0f1115' },
  light: { bg: '#ffffff', ink: '#3a4250', grid: '#eef1f5', border: '#d9dee7', page: '#f3f5f9' },
};
const themePref = () => store.get('theme', 'dark');
const themeNow = () => { const t = themePref(); return t === 'auto' ? (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark') : (t === 'light' ? 'light' : 'dark'); };
const chartLook = T => ({
  layout: { background: { color: T.bg }, textColor: T.ink, panes: { separatorColor: T.border } },
  grid: { vertLines: { color: T.grid }, horzLines: { color: T.grid } },
  rightPriceScale: { borderColor: T.border }, timeScale: { borderColor: T.border },
});
function applyTheme() {
  const t = themeNow(), T = THEME[t];
  document.documentElement.setAttribute('data-theme', t);
  const m = document.querySelector('meta[name=theme-color]'); if (m) m.setAttribute('content', T.page);
  try { chart.applyOptions(chartLook(T)); } catch {}   // chart exists from the first call on
}
try { matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => { if (themePref() === 'auto') applyTheme(); }); } catch {}

// ---------- chart ----------
const C = { up: '#26a69a', dn: '#ef5350' };
// chart times in Israel time (summer/winter clock handled by the browser). Daily and weekly bars are dates, not hours.
const ilFmt = o => { const f = new Intl.DateTimeFormat('he-IL', { timeZone: 'Asia/Jerusalem', hourCycle: 'h23', ...o }); return t => f.format(new Date(t * 1000)); };
const IL = {
  time: ilFmt({ hour: '2-digit', minute: '2-digit' }), day: ilFmt({ day: 'numeric' }), month: ilFmt({ month: 'short' }), year: ilFmt({ year: 'numeric' }),
  date: ilFmt({ day: '2-digit', month: '2-digit', year: '2-digit' }),
};
const chart = LW.createChart($('chart'), {
  autoSize: true,
  layout: { fontFamily: 'Heebo, system-ui, sans-serif' },
  timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 8,
    tickMarkFormatter: (t, type) => type === LW.TickMarkType.Year ? IL.year(t) : type === LW.TickMarkType.Month ? IL.month(t) : type === LW.TickMarkType.DayOfMonth ? IL.day(t) : IL.time(t) },
  crosshair: { mode: LW.CrosshairMode.Normal },
  localization: { locale: 'he-IL', timeFormatter: t => state.tf === '1d' || state.tf === '1w' ? IL.date(t) : IL.date(t) + ' ' + IL.time(t) },
});
applyTheme();
const candles = chart.addSeries(LW.CandlestickSeries, {
  upColor: C.up, downColor: C.dn, borderUpColor: C.up, borderDownColor: C.dn, wickUpColor: C.up, wickDownColor: C.dn,
});
let ind = {};       // indicator series
let ana = { lines: [], series: [], markers: null };

// ---------- math ----------
function emaArr(v, n) { const k = 2 / (n + 1); const o = []; let p; v.forEach((x, i) => { p = i === 0 ? x : x * k + p * (1 - k); o.push(i < n - 1 ? null : p); }); return o; }
function rsiArr(c, n = 14) {
  const o = [null]; let g = 0, l = 0;
  for (let i = 1; i < c.length; i++) {
    const d = c[i] - c[i - 1], up = Math.max(d, 0), dn = Math.max(-d, 0);
    if (i <= n) { g += up / n; l += dn / n; o.push(i < n ? null : 100 - 100 / (1 + g / (l || 1e-12))); }
    else { g = (g * (n - 1) + up) / n; l = (l * (n - 1) + dn) / n; o.push(100 - 100 / (1 + g / (l || 1e-12))); }
  }
  return o;
}
function bbArr(c, n = 20, k = 2) {
  const u = [], m = [], d = [];
  for (let i = 0; i < c.length; i++) {
    if (i < n - 1) { u.push(null); m.push(null); d.push(null); continue; }
    const s = c.slice(i - n + 1, i + 1), mean = s.reduce((a, b) => a + b, 0) / n;
    const sd = Math.sqrt(s.reduce((a, b) => a + (b - mean) ** 2, 0) / n);
    m.push(mean); u.push(mean + k * sd); d.push(mean - k * sd);
  }
  return { u, m, d };
}
const toLine = (vals) => state.bars.map((b, i) => vals[i] == null ? { time: b.time } : { time: b.time, value: vals[i] });

// ---------- indicators ----------
function clearInd() { Object.values(ind).forEach(s => { try { chart.removeSeries(s); } catch {} }); ind = {}; }
function buildInd() {
  clearInd();
  let pane = 1;
  const add = (key, type, opt, p = 0) => (ind[key] = chart.addSeries(type, Object.assign({ priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, opt), p));
  if (state.on.ema) {
    add('e20', LW.LineSeries, { color: '#ffca28', lineWidth: 1 });
    add('e50', LW.LineSeries, { color: '#42a5f5', lineWidth: 1 });
    add('e200', LW.LineSeries, { color: '#ab47bc', lineWidth: 2 });
  }
  if (state.on.bb) {
    add('bbu', LW.LineSeries, { color: '#78909c', lineWidth: 1, lineStyle: 2 });
    add('bbd', LW.LineSeries, { color: '#78909c', lineWidth: 1, lineStyle: 2 });
  }
  if (state.on.vol) {
    add('vol', LW.HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' } });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  }
  if (state.on.rsi) {
    add('rsi', LW.LineSeries, { color: '#ce93d8', lineWidth: 1, lastValueVisible: true }, pane);
    ind.rsi.createPriceLine({ price: 70, color: '#ef535088', lineStyle: 2, lineWidth: 1, axisLabelVisible: false });
    ind.rsi.createPriceLine({ price: 30, color: '#26a69a88', lineStyle: 2, lineWidth: 1, axisLabelVisible: false });
    pane++;
  }
  if (state.on.macd) {
    add('mh', LW.HistogramSeries, {}, pane);
    add('m', LW.LineSeries, { color: '#42a5f5', lineWidth: 1 }, pane);
    add('ms', LW.LineSeries, { color: '#ff9100', lineWidth: 1 }, pane);
    pane++;
  }
  const sizePanes = () => { try { const ps = chart.panes(), h = $('chart').clientHeight, sub = Math.max(90, Math.round(h * 0.17)); for (let i = 1; i < ps.length; i++) ps[i].setHeight(sub); } catch {} };
  sizePanes(); requestAnimationFrame(sizePanes); setTimeout(sizePanes, 300);
  updInd();
}
function updInd() {
  const b = state.bars; if (!b.length) return;
  const c = b.map(x => x.close);
  if (ind.e20) { ind.e20.setData(toLine(emaArr(c, 20))); ind.e50.setData(toLine(emaArr(c, 50))); ind.e200.setData(toLine(emaArr(c, 200))); }
  if (ind.bbu) { const k = bbArr(c); ind.bbu.setData(toLine(k.u)); ind.bbd.setData(toLine(k.d)); }
  if (ind.vol) ind.vol.setData(b.map(x => ({ time: x.time, value: x.volume, color: x.close >= x.open ? '#26a69a55' : '#ef535055' })));
  if (ind.rsi) ind.rsi.setData(toLine(rsiArr(c)));
  if (ind.m) {
    const e12 = emaArr(c, 12), e26 = emaArr(c, 26);
    const m = c.map((_, i) => e12[i] != null && e26[i] != null ? e12[i] - e26[i] : null);
    const first = m.findIndex(v => v != null);
    const sig = Array(c.length).fill(null);
    if (first >= 0) emaArr(m.slice(first), 9).forEach((v, i) => sig[first + i] = v);
    ind.m.setData(toLine(m)); ind.ms.setData(toLine(sig));
    ind.mh.setData(b.map((x, i) => m[i] == null || sig[i] == null ? { time: x.time } : { time: x.time, value: m[i] - sig[i], color: m[i] - sig[i] >= 0 ? '#26a69a99' : '#ef535099' }));
  }
}

// ---------- NYSE clock (regular session, New York time, holidays and 13:00 early closes from nyse.com) ----------
const NYSE_OFF = ['2026-12-25','2027-01-01','2027-01-18','2027-02-15','2027-03-26','2027-05-31','2027-06-18','2027-07-05','2027-09-06','2027-11-25','2027-12-24'];
const NYSE_EARLY = ['2026-12-24','2027-11-26'];
const NY = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hourCycle: 'h23', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' });
let nyCache = { min: -1 };
function session(ms) {   // everything in UTC seconds; `day` = the New York date at 00:00Z, the way daily bars are stamped
  const min = Math.floor(ms / 60000);
  if (nyCache.min === min) return nyCache;
  const p = {}; NY.formatToParts(min * 60000).forEach(x => p[x.type] = +x.value);
  const off = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - min * 60000;
  const day = Date.UTC(p.year, p.month - 1, p.day), iso = new Date(day).toISOString().slice(0, 10), dow = new Date(day).getUTCDay();
  const open = (day - off) / 1000 + 9.5 * 3600, close = (day - off) / 1000 + (NYSE_EARLY.includes(iso) ? 13 : 16) * 3600;
  nyCache = { min, day: day / 1000, dow, open, close, trading: dow > 0 && dow < 6 && !NYSE_OFF.includes(iso) };
  return nyCache;
}
const inSession = ms => { const s = session(ms); return s.trading && ms / 1000 >= s.open && ms / 1000 < s.close; };
function stockBucket(ms, tf) {   // the start time of the bar a trade belongs to (bars are anchored to 09:30 New York)
  const s = session(ms);
  if (tf.id === '1d') return s.day;
  if (tf.id === '1w') return s.day - ((s.dow + 6) % 7) * 86400;
  return s.open + Math.floor((ms / 1000 - s.open) / tf.sec) * tf.sec;
}

// ---------- data: Binance ----------
const BN_REST = ['https://api.binance.com', 'https://data-api.binance.vision'];
const BN_WS = ['wss://stream.binance.com:9443/ws/', 'wss://data-stream.binance.vision/ws/'];
async function bnHistory(sym, tf) {
  let lastErr;
  for (const base of BN_REST) {
    try {
      const r = await fetch(`${base}/api/v3/klines?symbol=${sym}&interval=${tf.bn}&limit=1000`);
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const j = await r.json();
      return { bars: j.map(k => ({ time: k[0] / 1000, open: +k[1], high: +k[2], low: +k[3], close: +k[4], volume: +k[5] })), base };
    } catch (e) { lastErr = e; }
  }
  throw lastErr;
}
// three streams on one socket: every trade (price the moment it happens), the official candle, and the exact 24h change
let bnHost = 0;   // the address that worked last, tried first
function bnStream(sym, tf, gen, i = bnHost, again = false) {
  if (i >= BN_WS.length) i = 0;
  const s = sym.toLowerCase();
  const ws = new WebSocket(`${BN_WS[i]}${s}@aggTrade/${s}@kline_${tf.bn}/${s}@ticker`);
  let opened = false, seen = Date.now(), dead = false;
  state.ws = ws;
  const watch = setInterval(() => { if (Date.now() - seen > (opened ? 20000 : 6000)) drop(); }, 2000);   // a phone can kill a socket silently
  const drop = () => {
    if (dead) return; dead = true; clearInterval(watch); try { ws.onmessage = null; ws.close(); } catch {}
    if (gen !== state.gen) return;
    setLive('off');
    setTimeout(() => gen === state.gen && bnStream(sym, tf, gen, opened ? i : i + 1, true), opened ? 1000 : 2000);
  };
  ws.onopen = async () => {
    opened = true; bnHost = i;
    if (!again) return;
    try { const h = await bnHistory(sym, tf); if (gen === state.gen) mergeBars(h.bars); } catch {}   // fill what was missed while disconnected
  };
  ws.onmessage = ev => {
    if (gen !== state.gen) { dead = true; clearInterval(watch); ws.close(); return; }
    seen = Date.now();
    const d = JSON.parse(ev.data);
    if (d.e === 'aggTrade') {
      const last = state.bars[state.bars.length - 1], p = +d.p, t = d.T / 1000;
      state.tradeAt = d.T; setLive('on');
      if (last && t >= last.time && t < last.time + tf.sec) tick({ ...last, high: Math.max(last.high, p), low: Math.min(last.low, p), close: p });
    } else if (d.e === 'kline') {
      const k = d.k; state.tradeAt = d.E; setLive('on');
      tick({ time: k.t / 1000, open: +k.o, high: +k.h, low: +k.l, close: +k.c, volume: +k.v });
    } else if (d.e === '24hrTicker') { state.ch24 = +d.P; }
  };
  ws.onclose = drop; ws.onerror = drop;
}

// ---------- data: Twelve Data (official candles) ----------
async function tdFetch(sym, tf, size) {
  const key = store.get('tdKey', '');
  if (!key) throw new Error('NOKEY');
  const r = await fetch(`https://api.twelvedata.com/time_series?symbol=${encodeURIComponent(sym)}&interval=${tf.td}&outputsize=${size}&timezone=UTC&order=ASC&apikey=${encodeURIComponent(key)}`);
  const j = await r.json();
  if (j.status === 'error') throw new Error(j.message || 'Twelve Data error');
  return (j.values || []).map(v => ({
    time: Date.parse(v.datetime.length > 10 ? v.datetime.replace(' ', 'T') + 'Z' : v.datetime + 'T00:00:00Z') / 1000,
    open: +v.open, high: +v.high, low: +v.low, close: +v.close, volume: +(v.volume || 0),
  }));
}
// 4 seconds after each minute ends, replace the candles built from live trades with the official ones.
// Only while the market is open (plus 10 minutes for the closing auction): free plan is 800 requests/day.
function tdPoll(sym, tf, gen) {
  const every = tf.sec >= 86400 && store.get('fhKey', '') ? 300000 : 60000;
  const next = () => { state.poll = setTimeout(run, every - (Date.now() % every) + 4000); };
  const run = async () => {
    if (gen !== state.gen) return;
    const s = session(Date.now()), now = Date.now() / 1000;
    if (!document.hidden && s.trading && now >= s.open && now < s.close + 600) {
      try { const rows = await tdFetch(sym, tf, 50); if (gen !== state.gen) return; mergeBars(rows); state.tdOk = true; }
      catch { if (gen !== state.gen) return; state.tdOk = false; }
    }
    stockLive(); next();
  };
  state.tdOk = true; stockLive(); next();
}

// ---------- data: Finnhub (every stock trade, live) ----------
// A socket can die silently (sleep, Wi-Fi change, the same key open on another device): it still looks open but no trade arrives.
// seen = last trade from the socket, okAt = last time any Finnhub source confirmed the price, drop = kill this socket and reconnect.
const FH = { open: false, recent: [], odd: null, pc: null, pcDay: 0, seen: 0, okAt: 0, drop: null };
const FH_SILENT = 4000, FH_DEAD = 15000;   // no trade for 4s: ask for the price directly. 15s while others did trade: the socket is dead
async function fhQuote(sym) {
  const r = await fetch(`https://finnhub.io/api/v1/quote?symbol=${encodeURIComponent(sym)}&token=${encodeURIComponent(store.get('fhKey', ''))}`);
  if (r.status === 401 || r.status === 403) throw new Error('BADKEY');
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}
function fhStart(sym, tf, gen) {
  Object.assign(FH, { open: false, recent: [], odd: null, pc: null, pcDay: 0, seen: 0, okAt: 0, drop: null });
  if (!store.get('fhKey', '')) return;
  const silent = () => !FH.open || Date.now() - FH.seen > FH_SILENT;
  const quote = async () => {   // previous close, and the price itself whenever the socket is down or silent
    try {
      const q = await fhQuote(sym); if (gen !== state.gen) return true;
      if (q.pc && inSession(Date.now())) { FH.pc = q.pc; FH.pcDay = session(Date.now()).day; }
      if (q.c && q.t && silent()) {
        FH.okAt = Date.now();
        if (FH.open && Date.now() - FH.seen > FH_DEAD && q.t * 1000 > FH.seen + 5000 && FH.drop) FH.drop();   // trades are happening and the socket didn't deliver them
        if (q.t * 1000 > (state.tradeAt || 0)) fhTrade(q.c, q.t * 1000, 0, tf);
      }
      return true;
    } catch (e) {
      if (e.message === 'BADKEY' && gen === state.gen) { msg('מפתח Finnhub לא תקין, ולכן המניות מתעדכנות רק פעם בדקה. בדוק אותו בהגדרות.'); stockLive(); return false; }
      return true;
    }
  };
  quote().then(ok => {
    if (!ok || gen !== state.gen) return;
    fhSocket(sym, tf, gen, 0);
    state.fhTimer = setInterval(() => {
      if (document.hidden || !inSession(Date.now())) return stockLive();
      if (silent() || FH.pcDay !== session(Date.now()).day) quote();
      stockLive();
    }, 3000);   // at most 20 of the 60 free requests a minute
  });
}
function fhSocket(sym, tf, gen, fails) {
  if (gen !== state.gen) return;
  const ws = new WebSocket(`wss://ws.finnhub.io?token=${encodeURIComponent(store.get('fhKey', ''))}`);
  state.ws = ws;
  ws.onopen = () => { FH.open = true; FH.seen = Date.now(); ws.send(JSON.stringify({ type: 'subscribe', symbol: sym })); stockLive(); };
  ws.onmessage = ev => {
    if (gen !== state.gen) { ws.close(); return; }
    const d = JSON.parse(ev.data); if (d.type !== 'trade') return;
    fails = 0; FH.seen = FH.okAt = Date.now();
    (d.data || []).filter(x => x.s === sym && x.p > 0).sort((a, b) => a.t - b.t).forEach(x => fhTrade(x.p, x.t, x.v || 0, tf));
  };
  let dead = false;
  const drop = () => {
    if (dead) return; dead = true;
    try { ws.onmessage = ws.onopen = null; ws.close(); } catch {}
    if (gen !== state.gen) return;
    FH.open = false; stockLive();
    if (document.hidden) return;   // resume() reconnects when he comes back; two open devices don't fight over the key
    state.fhRetry = setTimeout(() => fhSocket(sym, tf, gen, fails + 1), Math.min(60000, 1000 * 2 ** fails));
  };
  FH.drop = drop; ws.onclose = drop;
}
function fhTrade(p, ms, v, tf) {
  if (!inSession(ms)) {           // before the open / after the close: shown next to the status, never drawn as a candle
    if (!state.ext || ms > state.ext.ms) state.ext = { p, ms };
    return stockLive();
  }
  const b = state.bars, last = b[b.length - 1]; if (!last) return;
  // a single print more than 1% away from the previous trade must be confirmed by the next one (filters bad prints)
  const prev = FH.recent.length ? FH.recent[FH.recent.length - 1].p : null;
  if (prev && Math.abs(p / prev - 1) > 0.01 && !(FH.odd && Math.abs(p / FH.odd - 1) < 0.005)) { FH.odd = p; return; }
  FH.odd = null;
  const t = stockBucket(ms, tf); if (t < last.time) return;
  FH.recent.push({ p, ms, t }); while (FH.recent[0].ms < ms - 90000) FH.recent.shift();
  state.tradeAt = ms; candleTrade(p, ms);
  if (t > last.time) tick({ time: t, open: p, high: p, low: p, close: p, volume: v });
  else tick({ ...last, high: Math.max(last.high, p), low: Math.min(last.low, p), close: p, volume: last.volume + v });
  stockLive();
}
function stockLive() {
  if (!state.sym || state.sym.kind !== 'stock') return;
  if (!inSession(Date.now())) return setLive('closed');
  if (store.get('fhKey', '') && Date.now() - Math.max(FH.okAt, state.tradeAt || 0) < 20000) return setLive('on');
  setLive(state.tdOk ? 'poll' : 'off');
}

// ---------- live updates ----------
let rafPending = false, flushPending = false, dirty = null, tickHi = -Infinity, tickLo = Infinity;
function tick(bar) {
  const b = state.bars, last = b[b.length - 1];
  if (!last || bar.time > last.time) b.push(bar);
  else if (bar.time === last.time) b[b.length - 1] = bar;
  else return;
  dirty = dirty == null ? bar.time : Math.min(dirty, bar.time);
  tickHi = Math.max(tickHi, bar.close); tickLo = Math.min(tickLo, bar.close);
  if (!flushPending) { flushPending = true; setTimeout(flush, 80); }   // many trades a second: draw at most ~12 times
}
function flush() {
  flushPending = false; if (dirty == null || !state.bars.length) return;
  let i = state.bars.length - 1; while (i > 0 && state.bars[i - 1].time >= dirty) i--;
  for (; i < state.bars.length; i++) candles.update(state.bars[i]);
  const h = tickHi, l = tickLo; dirty = null; tickHi = -Infinity; tickLo = Infinity;
  checkAlerts(h); if (l !== h) checkAlerts(l);
  showQuote(); decideSoon();
  if (!rafPending) { rafPending = true; setTimeout(() => { rafPending = false; updInd(); drawAnalysisLines(); }, 1000); }
}
// official candles replace ours; a trade newer than the official data stays on top of them
function mergeBars(rows) {
  if (!rows.length || !state.bars.length) return;
  const old = state.bars, R = { ...rows[rows.length - 1] }, rec = state.sym.kind === 'stock' ? FH.recent.filter(x => x.t === R.time && x.ms > Date.now() - 90000) : [];
  if (rec.length) { R.high = Math.max(R.high, ...rec.map(x => x.p)); R.low = Math.min(R.low, ...rec.map(x => x.p)); R.close = rec[rec.length - 1].p; }
  state.bars = old.filter(x => x.time < rows[0].time).concat(rows.slice(0, -1), [R], old.filter(x => x.time > R.time));
  const ts = chart.timeScale(), range = ts.getVisibleLogicalRange(), added = state.bars.length - old.length;
  const atEdge = range && range.to >= old.length - 1;
  candles.setData(state.bars);
  if (range) ts.setVisibleLogicalRange(atEdge ? { from: range.from + added, to: range.to + added } : range);
  dirty = null; tickHi = -Infinity; tickLo = Infinity;
  checkAlerts(R.close); showQuote(); updInd(); drawAnalysisLines();
}
function setLive(m) {
  // status in words, not only by the dot's color; "live" also shows the time of the last trade
  state.live = m; decideSoon(); renderLive();
}
function renderLive() {
  const m = state.live; if (!m) return;
  const el = $('live'), on = m === 'on', clock = new Date(realNow()).toLocaleTimeString('he-IL', { hour12: false });
  const age = on && state.tradeAt ? Math.floor((realNow() - state.tradeAt) / 1000) : 0;   // the clock always runs, so say when the price itself is older
  const ext = m === 'closed' && state.ext && Date.now() - state.ext.ms < 3600000 ? ` · מחוץ לשעות ${fmt(state.ext.p)}` : '';
  const t = '● ' + (on ? 'חי ' + clock + (age >= 3 ? ` · לפני ${age} שנ׳` : '') : m === 'poll' ? 'כל דקה ' + clock : m === 'wait' ? 'מתחבר' : m === 'closed' ? 'השוק סגור' + ext : 'מנותק');
  if (el.textContent === t) return;
  el.className = 'live ' + (on ? 'on' : m === 'poll' ? 'poll' : ''); el.textContent = t;
  el.title = on ? 'חי. השעון מסונכרן לשרת של בורסת Binance. עסקה אחרונה: ' + (state.tradeAt ? new Date(state.tradeAt).toLocaleTimeString('he-IL', { hour12: false }) : '—') : m === 'poll' ? 'מתעדכן כל דקה. למחיר חי הוסף מפתח Finnhub בהגדרות' : m === 'closed' ? 'המסחר בארה"ב סגור' : 'לא מחובר';
}
// the real time: the computer's clock can be off, so measure its error against a server (best of 3 by round trip)
let clockOff = 0;
const realNow = () => Date.now() + clockOff;
async function syncClock() {
  let best = Infinity, off = 0;
  for (let i = 0; i < 3; i++) {
    for (const h of BN_REST) {
      try {
        const a = Date.now(), t = (await (await fetch(h + '/api/v3/time', { cache: 'no-store' })).json()).serverTime, b = Date.now();
        if (t > 0 && b - a < best) { best = b - a; off = t - (a + b) / 2; }
        break;
      } catch {}
    }
  }
  if (best < 3000) clockOff = off;
}
syncClock(); setInterval(() => { if (!document.hidden) syncClock(); }, 5 * 60 * 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) syncClock(); });
(function clockTick() { renderLive(); setTimeout(clockTick, 1005 - (Math.floor(realNow()) % 1000)); })();   // redraw right after each new second
// back to the page / back online: reconnect and fill the gap at once, instead of showing an old price
let hiddenAt = 0;
function resume() { if (state.sym && !document.hidden) load(state.sym.key, null, true); }
document.addEventListener('visibilitychange', () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (Date.now() - hiddenAt > 5000 || !state.ws || state.ws.readyState > 1) resume();
});
window.addEventListener('online', resume);

function changePct() {   // crypto: rolling 24h from Binance. stocks: since the previous close, like every broker shows it
  const b = state.bars, L = b[b.length - 1];
  if (state.sym.kind === 'crypto') {
    return state.ch24 != null ? [state.ch24, '24 שעות'] : null;   // arrives within a second of connecting
  }
  if (FH.pc && FH.pcDay === session(Date.now()).day) return [(L.close / FH.pc - 1) * 100, 'היום'];
  if (state.tf === '1w') return b.length > 1 ? [(L.close / b[b.length - 2].close - 1) * 100, 'השבוע'] : null;
  const start = state.tf === '1d' ? L.time : session(L.time * 1000).open;   // last bar before the current trading day
  const p = b.findLast(x => x.time < start);
  if (p) return [(L.close / p.close - 1) * 100, 'היום'];
  return null;
}
function showQuote() {
  const b = state.bars; if (!b.length) return;
  const last = b[b.length - 1].close, r = changePct(), cg = $('chg');
  $('lastPrice').textContent = fmt(last);
  cg.textContent = r ? (r[0] >= 0 ? '+' : '') + r[0].toFixed(2) + '%' : '';
  cg.className = 'chg ' + (r && r[0] < 0 ? 'dn' : 'up'); $('chgRef').textContent = r ? r[1] : '';
  document.title = `${state.sym.key} ${fmt(last)} · הגרף של ראובן`;
}
const fmt = p => p == null || isNaN(p) ? '—' : p >= 1000 ? p.toLocaleString('en-US', { maximumFractionDigits: 2 }) : p >= 1 ? p.toFixed(2) : p.toPrecision(4);

// ---------- load ----------
let fhHint = false;
function msg(t, info, act) {   // act = [text, icon, what to do]
  const m = $('msg'); m.hidden = !t; m.className = 'msg' + (info ? ' info' : ''); m.textContent = t || '';
  if (act) { const b = add(m, 'button', 'ghost sm'); b.type = 'button'; b.append(icon(act[1], 'sm'), act[0]); b.onclick = act[2]; }
}
function loadError(e, sym) {   // [what failed, seconds until the next try; 0 = trying again won't help]
  const t = String(e.message || '');
  if (/credit|limit/i.test(t)) return ['נגמרו הבקשות החינמיות ל-Twelve Data. האתר ינסה שוב בעוד דקה.', 60];
  if (/api ?key/i.test(t)) return ['מפתח Twelve Data לא תקין. בדוק אותו בהגדרות.', 0];
  if (/symbol|figi|HTTP 4|אין נתונים/i.test(t)) return [`לא נמצאו נתונים ל-${sym.key}. בדוק שהסמל נכון.`, 0];
  return ['אין חיבור לנתונים כרגע. האתר ינסה שוב לבד.', 15];
}
async function load(raw, tfId, keep) {   // keep = same symbol, just reconnecting: don't blank or move the chart
  const sym = resolve(raw); if (!sym) return;
  if (tfId) state.tf = tfId;
  const tf = TFS.find(t => t.id === state.tf) || TFS[4];
  state.gen++; const gen = state.gen;
  if (state.ws) { try { state.ws.onclose = null; state.ws.close(); } catch {} state.ws = null; }
  clearTimeout(state.poll); clearInterval(state.fhTimer); clearTimeout(state.fhRetry);
  dirty = null; tickHi = -Infinity; tickLo = Infinity;
  if (!keep) { state.ch24 = null; state.tradeAt = 0; state.ext = null; }
  if (!state.sym || state.sym.key !== sym.key) { state.noAna = false; if (state.analysis && state.analysis.key !== sym.key) state.analysis = null; }
  state.sym = sym; store.set('last', sym.key); decideSoon(); store.set('tf', state.tf);
  if (location.hash !== '#' + sym.key) history.replaceState(null, '', '#' + sym.key);
  const st = $('symTitle'); st.textContent = sym.key;
  if (sym.kind === 'crypto') { const pr = document.createElement('small'); pr.textContent = '/USDT'; st.append(pr); }
  if (!keep) { $('lastPrice').textContent = '…'; $('chg').textContent = $('chgRef').textContent = ''; }
  $('askCmd').textContent = 'נתח ' + sym.key;
  renderTf(); renderWatch(); if (!keep) { msg(''); renderDecision(); renderEvents(); } setLive('wait'); try { watchPending(); } catch {}
  try {
    let bars;
    if (sym.kind === 'crypto') bars = (await bnHistory(sym.binance, tf)).bars;
    else bars = await tdFetch(sym.td, tf, 1000);
    if (gen !== state.gen) return;
    if (!bars.length) throw new Error('אין נתונים לסמל הזה');
    const id = sym.key + '|' + tf.id;   // whose candles are on screen: never merge one symbol's candles into another's
    if (keep && state.bars.length && state.barsId === id) { FH.recent = []; mergeBars(bars); }
    else {
    state.bars = bars; state.barsId = id; msg('');
    candles.priceScale().applyOptions({ autoScale: true });   // dragging the price axis locks its range; a new chart must find its own candles
    candles.setData(bars);
    candles.applyOptions({ priceFormat: { type: 'price', precision: bars[bars.length - 1].close < 1 ? 6 : 2, minMove: bars[bars.length - 1].close < 1 ? 0.000001 : 0.01 } });
    buildInd(); showQuote(); try { fitChart(); } catch {}
    chart.timeScale().setVisibleLogicalRange({ from: bars.length - 160, to: bars.length + (isPhone() ? 6 : 20) });   // on a wide screen the level names get their own space
    }
    if (sym.kind === 'crypto') bnStream(sym.binance, tf, gen); else {
      tdPoll(sym.td, tf, gen); fhStart(sym.td, tf, gen);
      if (!store.get('fhKey', '') && !fhHint) { fhHint = true; msg('המניות מתעדכנות עכשיו פעם בדקה. למחיר חי בכל עסקה: הגדרות (גלגל השיניים) ← מפתח Finnhub.', true); }
    }
  } catch (e) {
    if (gen !== state.gen) return;
    if (keep && sym.kind === 'stock' && e.message !== 'NOKEY' && state.bars.length && state.barsId === sym.key + '|' + tf.id) {
      tdPoll(sym.td, tf, gen); state.tdOk = false; fhStart(sym.td, tf, gen); return;   // candles source is down or out of quota: the live price must still run
    }
    if (keep && state.bars.length) { setLive('off'); state.poll = setTimeout(() => gen === state.gen && resume(), 15000); return; }
    state.bars = []; candles.setData([]); clearInd(); setLive('off');
    if (e.message === 'NOKEY') msg('כדי לראות מניות חיות צריך להדביק פעם אחת מפתח Twelve Data.', true, ['פתח הגדרות', 'settings', () => $('settingsBtn').click()]);
    else {
      const [why, wait] = loadError(e, sym); msg(why, false, ['נסה שוב', 'retry', () => load(sym.key)]);
      if (wait) state.poll = setTimeout(() => gen === state.gen && resume(), wait * 1000);
    }
  }
  loadAnalysis(sym.key, gen);
}

// ---------- analysis overlay ----------
async function loadIndex() {
  try { const r = await fetch('analysis/index.json?v=' + Date.now()); if (r.ok) (await r.json()).forEach(x => state.index[x.key] = x); } catch {}
  renderWatch();
}
async function loadAnalysis(key, gen) {
  clearAnalysis(); if (!state.analysis || state.analysis.key !== key) { state.analysis = null; state.noAna = false; renderDecision(); }
  try {
    const r = await fetch(`analysis/${encodeURIComponent(key)}.json?v=${Date.now()}`);
    if (!r.ok) throw 0;
    const a = await r.json();
    if (gen !== state.gen) return;
    state.analysis = a; state.noAna = false;
  } catch { if (gen === state.gen) { state.analysis = null; state.noAna = true; $('ana').hidden = true; $('anaEmpty').hidden = false; drawAnalysis(); renderDecision(); } return; }
  renderPanel(state.analysis);
  drawAnalysis();
  restorePlan();
  refreshTrack(true); renderDecision();
}
function clearAnalysis() {
  ana.lines.forEach(l => { try { candles.removePriceLine(l); } catch {} });
  ana.series.forEach(s => { try { chart.removeSeries(s); } catch {} });
  if (ana.markers) ana.markers.setMarkers([]);
  ana = { lines: [], series: [], markers: ana.markers };
}
function drawAnalysis() {
  clearAnalysis();
  const a = state.analysis, dip = state.sym && dipTrade(state.sym.key); if (!state.bars.length) return;
  if (dip) [[dip.status === 'order' ? 'לימיט' : 'קנייה', dip.entry, '#2962ff'], ['סטופ', dip.stop, '#ff1744']].forEach(([title, price, color]) =>
    ana.lines.push(candles.createPriceLine({ price, color, lineWidth: 2, lineStyle: 0, axisLabelVisible: true, title })));
  if (!a || !state.on.ana) return;
  // the closest levels on each side get a label (one for levels that are almost the same price); the full list is in the analysis
  const lastC = state.bars[state.bars.length - 1].close, phone = isPhone(), side = up => (a.levels || []).filter(l => l.price >= lastC === up && !(phone && l.type === 'fib'))
    .sort((x, y) => Math.abs(x.price - lastC) - Math.abs(y.price - lastC))
    .reduce((o, l) => o.some(x => Math.abs(l.price / x.price - 1) < .006) ? o : o.concat(l), []).slice(0, phone ? 2 : 3);
  const near = new Set([...side(true), ...side(false)]);
  (a.levels || []).filter(l => !phone || near.has(l)).forEach(l => ana.lines.push(candles.createPriceLine({
    price: l.price, color: l.type === 'resistance' ? '#ef5350' : l.type === 'support' ? '#26a69a' : '#90a4ae',
    lineWidth: 1, lineStyle: l.type === 'fib' ? 3 : 2, axisLabelVisible: near.has(l), title: !phone && near.has(l) ? l.label || '' : '',
  })));
  (a.trendlines || []).filter(t => Math.abs(t.p2 / lastC - 1) < 0.15).forEach(t => {
    const s = chart.addSeries(LW.LineSeries, { color: t.color || (t.kind === 'support' ? '#00e5ff' : '#ff9100'), lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, autoscaleInfoProvider: () => null });
    s._t = t; ana.series.push(s);
  });
  drawAnalysisLines();
  const times = state.bars.map(b => b.time);
  const snap = t => { if (t <= times[0]) return null; let lo = 0, hi = times.length - 1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (times[m] <= t) lo = m; else hi = m - 1; } return times[lo]; };
  const mk = (a.markers || []).map(m => ({ time: snap(m.time), position: m.position || 'aboveBar', color: m.color || '#ffca28', shape: m.shape || 'circle', text: m.text || '' })).filter(m => m.time != null).sort((x, y) => x.time - y.time);
  if (!ana.markers) ana.markers = LW.createSeriesMarkers(candles, mk); else ana.markers.setMarkers(mk);
}
function drawAnalysisLines() {
  ana.series.forEach(s => {
    const t = s._t, slope = (t.p2 - t.p1) / (t.t2 - t.t1);
    const pts = state.bars.filter(b => b.time >= t.t1).map(b => ({ time: b.time, value: t.p1 + slope * (b.time - t.t1) }));
    s.setData(pts);
  });
}
function renderPanel(a) {
  $('anaEmpty').hidden = true; $('ana').hidden = false;
  const bias = a.bias || 'neutral';
  const bb = $('biasBadge');
  bb.className = 'badge ' + (bias === 'bullish' ? 'bull' : bias === 'bearish' ? 'bear' : 'neu');
  bb.textContent = { bullish: 'נטייה שורית', bearish: 'נטייה דובית', neutral: 'ניטרלי' }[bias] + (a.bias_strength != null ? ` · ${a.bias_strength}%` : '');
  const when = a.updated ? new Date(a.updated) : null;
  const [, kind, body] = (a.headline || '').match(/^((?:[⚡\s]*(?:ניתוח מהיר|ניתוח מלא|מסחר יומי|סווינג|טווח ארוך)[\s|·:]*)*)([^]*)$/);
  const text = body.startsWith(a.key + ':') ? body.slice(a.key.length + 1).trim() : body, cut = text.match(/^([^]*?[.!?])\s+([^]+)$/) || [0, text, ''];
  $('headline').textContent = cut[1]; $('headRest').textContent = cut[2];
  $('anaMeta').textContent = [...kind.split(/[|·:⚡]/).map(x => x.trim()).filter(Boolean), when ? 'עודכן ' + when.toLocaleString('he-IL', { dateStyle: 'short', timeStyle: 'short' }) : '', 'במחיר ' + fmt(a.price)].filter(Boolean).join(' · ');
  const score = a.score == null ? 50 : Math.max(0, Math.min(100, a.score));
  $('meterFill').style.left = score + '%';
  const sc = $('scenarios'); sc.textContent = '';
  (a.scenarios || []).forEach(s => {
    const d = document.createElement('div'); d.className = 'sc ' + (s.side === 'bull' ? 'bull' : s.side === 'bear' ? 'bear' : '');
    const t = document.createElement('b'); t.textContent = s.title; d.append(t);
    [['טריגר', s.trigger], ['יעדים', (s.targets || []).map(fmt).join(' ← ')], ['ביטול', s.invalidation], ['', s.text]].forEach(([k, v]) => {
      if (!v) return; const p = document.createElement('div'); p.className = k ? 'k' : '';
      p.textContent = k ? `${k}: ${v}` : v; d.append(p);
    });
    if (s.entry && s.stop && s.side === 'bull') {
      const btn = document.createElement('button'); btn.className = 'sm act'; btn.textContent = 'תוכנית עסקה'; btn.append(icon('next', 'sm'));
      btn.onclick = () => openPlan({ entry: s.entry, stop: s.stop, target: bestTarget(s.entry, s.stop, s.targets).t || (s.targets || [])[0], targets: s.targets || [] }, true);
      d.append(btn);
    } else if (s.entry && s.side === 'bear') {
      const p = document.createElement('div'); p.className = 'k';
      p.textContent = `אם אתה בעסקה לונג: סגירה ${s.entry_op === 'below' ? 'מתחת ל' : 'מעל '}-${fmt(s.entry)} היא סימן יציאה.`;
      d.append(p);
    }
    sc.append(d);
  });
  const lv = $('levels'); lv.textContent = '';
  (a.levels || []).filter(l => l.type !== 'fib').sort((x, y) => y.price - x.price).forEach(l => {
    const d = document.createElement('div'); d.className = 'lv ' + (l.type === 'resistance' ? 'res' : 'sup');
    const n = document.createElement('span'); n.textContent = l.label || (l.type === 'resistance' ? 'התנגדות' : 'תמיכה');
    const p = document.createElement('span'); p.className = 'p'; p.textContent = fmt(l.price);
    d.append(n, p); lv.append(d);
  });
  const ss = $('sections'); ss.textContent = '';
  (a.sections || []).forEach(s => {
    const w = document.createElement('div'); w.className = 'sect';
    const h = document.createElement('h3'); h.textContent = s.title; w.append(h);
    if (s.items) { const ul = document.createElement('ul'); s.items.forEach(i => { const li = document.createElement('li'); li.textContent = i; ul.append(li); }); w.append(ul); }
    (s.body || '').split('\n').filter(Boolean).forEach(par => { const p = document.createElement('p'); p.textContent = par; w.append(p); });
    ss.append(w);
  });
}

// ---------- alerts ----------
function alertKey() { return 'alerts_' + state.sym.key; }
function renderAlerts() {
  const ul = $('alertList'); ul.textContent = '';
  store.get(alertKey(), []).forEach((a, i) => {
    const li = document.createElement('li'); const s = document.createElement('span');
    s.textContent = `${a.dir === 'up' ? '↑ מעל' : '↓ מתחת'} ${fmt(a.price)}${a.hit ? ' · הופעלה' : ''}`;
    const x = document.createElement('button'); x.textContent = 'מחק';
    x.onclick = () => { const l = store.get(alertKey(), []); l.splice(i, 1); store.set(alertKey(), l); renderAlerts(); };
    li.append(s, x); ul.append(li);
  });
}
let audio;
function beep() { try { audio = audio || new AudioContext(); const o = audio.createOscillator(), g = audio.createGain(); o.connect(g); g.connect(audio.destination); o.frequency.value = 880; g.gain.value = 0.15; o.start(); o.stop(audio.currentTime + 0.4); } catch {} }
function checkAlerts(price) {
  if (!state.sym) return;
  const l = store.get(alertKey(), []); let changed = false;
  l.forEach(a => {
    if (a.hit) return;
    if ((a.dir === 'up' && price >= a.price) || (a.dir === 'down' && price <= a.price)) {
      a.hit = true; changed = true; beep();
      const t = `${state.sym.key} ${a.dir === 'up' ? 'עלה מעל' : 'ירד מתחת'} ${fmt(a.price)}`;
      try { if (Notification.permission === 'granted') new Notification('התראת מחיר', { body: t }); } catch {}
      msg('התראת מחיר: ' + t, true);
    }
  });
  if (changed) { store.set(alertKey(), l); renderAlerts(); }
}
$('alertForm').addEventListener('submit', e => {
  e.preventDefault();
  const p = parseFloat($('alertPrice').value); if (!p || !state.bars.length) return;
  const last = state.bars[state.bars.length - 1].close;
  const l = store.get(alertKey(), []); l.push({ price: p, dir: p > last ? 'up' : 'down' }); store.set(alertKey(), l);
  $('alertPrice').value = ''; renderAlerts();
  try { if (window.Notification && Notification.permission === 'default') Notification.requestPermission(); } catch {}
});

// ---------- UI ----------
function renderTf() {
  const w = $('tfs'); w.textContent = '';
  TFS.forEach(t => { const b = document.createElement('button'); b.textContent = t.label; b.className = t.id === state.tf ? 'on' : ''; b.setAttribute('aria-pressed', t.id === state.tf); b.onclick = () => load(state.sym.key, t.id); w.append(b); });
}
function renderToggles() {
  const w = $('toggles'); w.textContent = '';
  IND.forEach(t => {
    const b = document.createElement('button'); b.textContent = t.label; b.className = state.on[t.id] ? 'on' : ''; b.setAttribute('aria-pressed', !!state.on[t.id]);
    b.onclick = () => { state.on[t.id] = !state.on[t.id]; store.set('ind', state.on); renderToggles(); if (t.id === 'ana') drawAnalysis(); else { buildInd(); } };
    w.append(b);
  });
}
$('indBtn').onclick = () => { const o = $('bar').classList.toggle('open'); $('indBtn').setAttribute('aria-expanded', o); fitChart(); };
function renderWatch() {
  const w = $('watch'); w.textContent = '';
  const chip = (k, fav) => {
    const b = document.createElement('button');
    b.className = state.sym && state.sym.key === k ? 'on' : '';
    b.append(document.createTextNode(k));
    const ix = state.index[k];
    if (ix) {
      // bias shown by shape AND color (not color alone): ▲ bullish, ▼ bearish, ● neutral
      const [sym, cls, word] = ix.bias === 'bullish' ? ['▲', 'up', 'נטייה שורית'] : ix.bias === 'bearish' ? ['▼', 'dn', 'נטייה דובית'] : ['●', 'neu', 'ניטרלי'];
      const d = document.createElement('span'); d.className = 'bias ' + cls; d.textContent = sym; d.setAttribute('aria-hidden', 'true'); b.append(d);
      b.title = `${k}: ${word}`; b.setAttribute('aria-label', `${k}${fav ? ', מועדף' : ''}, ${word}`);
    }
    b.onclick = () => load(k);
    w.append(b);
  };
  if (!state.favs.length) {
    const h = document.createElement('span'); h.className = 'favHint'; h.textContent = 'אין עדיין מועדפים: פתח סמל ולחץ על הכוכב ליד המחיר';
    w.append(h);
  }
  state.favs.forEach(k => chip(k, true));
  // symbols Claude analyzed that aren't favorites, after a divider
  const rest = Object.keys(state.index).filter(k => !state.favs.includes(k));
  if (rest.length) {
    const sep = document.createElement('span'); sep.className = 'sep'; sep.textContent = 'נותחו:'; w.append(sep);
    rest.forEach(k => chip(k, false));
  }
  renderFav();
  try { fitChart(); } catch {}
}
// ---------- favorites (⭐) ----------
function renderFav() {
  const b = $('favBtn'); if (!b) return;
  const on = !!state.sym && state.favs.includes(state.sym.key);
  b.classList.toggle('on', on);
  b.setAttribute('aria-pressed', on ? 'true' : 'false');
  const t = on ? 'הסר מהמועדפים' : 'הוסף למועדפים';
  b.title = t; b.setAttribute('aria-label', t);
}
let toastT = 0;
function toast(t, ms = 1800) {
  let el = $('toast');
  if (!el) { el = document.createElement('div'); el.id = 'toast'; el.className = 'toast'; el.setAttribute('role', 'status'); document.body.append(el); }
  el.textContent = t; el.classList.add('show');
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('show'), ms);
}
$('favBtn').onclick = () => {
  if (!state.sym) return;
  const k = state.sym.key, was = state.favs.includes(k);
  state.favs = was ? state.favs.filter(x => x !== k) : [k, ...state.favs];   // newest first
  store.set('favs', state.favs);
  renderWatch();
  toast(was ? `${k} הוסר מהמועדפים` : `${k} נוסף למועדפים`);
};
// ---------- advanced search (autocomplete over every US stock/ETF + crypto) ----------
const SEARCH = { list: null, loading: null, items: [], act: -1, timer: 0, remoteGen: 0 };
const HEB_BY_SYM = Object.fromEntries(Object.entries(ALIAS).map(([h, s]) => [s, h]));
function loadSymbols() {
  if (SEARCH.list) return Promise.resolve(SEARCH.list);
  if (!SEARCH.loading) SEARCH.loading = fetch('data/symbols.json').then(r => r.ok ? r.json() : []).catch(() => []).then(rows => {
    const crypto = CRYPTO.filter(c => c !== 'RNDR').map(c => [c, (HEB_BY_SYM[c] || '') + ' קריפטו', 'C']);
    const seen = new Set(crypto.map(r => r[0]));
    SEARCH.list = crypto.concat(rows.filter(r => !seen.has(r[0]))).map(r => ({ s: r[0], n: r[1] || '', t: r[2], ln: (r[1] || '').toLowerCase(), h: HEB_BY_SYM[r[0]] || '' }));
    return SEARCH.list;
  });
  return SEARCH.loading;
}
function scoreItem(it, qU, qL) {
  if (it.s === qU) return 0;
  if (it.h && it.h.startsWith(qL)) return 0.5;
  if (it.s.startsWith(qU)) return 1 + it.s.length / 10;
  if (qL.length >= 2) {
    if (it.ln.startsWith(qL)) return 2 + it.ln.length / 200;
    const i = it.ln.indexOf(qL);
    if (i > 0 && /[\s.,&(-]/.test(it.ln[i - 1])) return 3 + it.ln.length / 200;
    if (qL.length >= 3 && i > 0) return 4;
  }
  return -1;
}
function searchLocal(q) {
  const qL = q.trim().toLowerCase(), qU = qL.toUpperCase().replace(/\s+/g, '');
  if (!qL || !SEARCH.list) return [];
  const aliasSym = ALIAS[q.trim()];
  const out = [];
  for (const it of SEARCH.list) {
    let sc = aliasSym === it.s ? -1 : scoreItem(it, qU, qL);
    if (sc < 0 && aliasSym !== it.s) continue;
    if (it.t === 'C' && sc >= 1) sc -= 0.3;               // crypto slightly preferred on ticker matches
    if (DEFAULT_WATCH.includes(it.s) || state.favs.includes(it.s)) sc -= 0.2;
    out.push([sc, it]);
  }
  out.sort((a, b) => a[0] - b[0] || a[1].s.length - b[1].s.length);
  return out.slice(0, 14).map(x => x[1]);
}
const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
function hi(text, q) {
  if (!q) return esc(text);
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  return i < 0 ? esc(text) : esc(text.slice(0, i)) + '<mark>' + esc(text.slice(i, i + q.length)) + '</mark>' + esc(text.slice(i + q.length));
}
// logos: stocks from FMP → Parqet, crypto from cryptocurrency-icons; letter badge if none load
function logoSrcs(it) {
  const s = encodeURIComponent(it.s);
  if (it.t === 'C') return [`https://cdn.jsdelivr.net/gh/spothq/cryptocurrency-icons@master/svg/color/${it.s.toLowerCase()}.svg`, `https://assets.coincap.io/assets/icons/${it.s.toLowerCase()}@2x.png`];
  return [`https://assets.parqet.com/logos/symbol/${s}?format=png`, `https://financialmodelingprep.com/image-stock/${s}.png`];
}
function logoHtml(it) {
  const src = logoSrcs(it);
  return `<span class="lg" data-l="${esc(it.s.replace(/[^A-Z0-9]/g, '').slice(0, 2))}"><img alt="" loading="lazy" referrerpolicy="no-referrer" src="${esc(src[0])}" data-alt="${esc(src.slice(1).join('|'))}"></span>`;
}
document.addEventListener('error', e => {
  const img = e.target; if (!(img instanceof HTMLImageElement) || !img.closest('.lg')) return;
  const rest = (img.dataset.alt || '').split('|').filter(Boolean);
  if (rest.length) { img.dataset.alt = rest.slice(1).join('|'); img.src = rest[0]; } else img.remove();
}, true);
function renderSugg(q, header) {
  const ul = $('sugg'); ul.innerHTML = '';
  const qt = (q || '').trim();
  if (header) { const h = document.createElement('li'); h.className = 'hd'; h.textContent = header; ul.append(h); }
  if (!SEARCH.items.length) {
    if (!qt) { closeSugg(); return; }
    const li = document.createElement('li'); li.className = 'none';
    li.textContent = SEARCH.list ? `לא נמצא "${qt}". לחץ "פתח" כדי לנסות בכל זאת.` : 'טוען רשימת מניות…';
    ul.append(li);
  }
  SEARCH.items.forEach((it, i) => {
    const li = document.createElement('li'); li.setAttribute('role', 'option'); li.id = 'sg' + i;
    if (i === SEARCH.act) { li.className = 'act'; li.setAttribute('aria-selected', 'true'); }
    const tag = it.t === 'C' ? '<span class="tg c">קריפטו</span>' : it.t === 'E' ? '<span class="tg e">ETF</span>' : it.ex ? `<span class="tg">${esc(it.ex)}</span>` : '<span class="tg">מניה</span>';
    const done = state.index[it.s] ? '<span class="tg a">נותח</span>' : '';
    li.innerHTML = logoHtml(it) + `<span class="sy">${hi(it.s, qt.toUpperCase())}</span><span class="nm">${hi(it.h ? it.h + ' · ' + it.n : it.n, qt)}</span>${done}${tag}`;
    li.addEventListener('pointerdown', e => { e.preventDefault(); pick(it); });
    ul.append(li);
  });
  ul.hidden = false; $('symInput').setAttribute('aria-expanded', 'true');
  $('symInput').setAttribute('aria-activedescendant', SEARCH.act >= 0 ? 'sg' + SEARCH.act : '');
  const a = ul.querySelector('.act'); if (a) a.scrollIntoView({ block: 'nearest' });
}
function closeSugg() { $('sugg').hidden = true; $('symInput').setAttribute('aria-expanded', 'false'); SEARCH.act = -1; }
function showRecent() {
  const rec = store.get('recent', []);
  const lookup = s => (SEARCH.list || []).find(x => x.s === s) || { s, n: '', t: CRYPTO.includes(s) ? 'C' : 'S', h: HEB_BY_SYM[s] || '' };
  SEARCH.items = rec.slice(0, 8).map(lookup); SEARCH.act = -1;
  if (SEARCH.items.length) renderSugg('', 'חיפושים אחרונים'); else closeSugg();
}
async function searchRemote(q, gen) {  // fallback for symbols not in the US list (OTC etc.)
  try {
    const key = store.get('tdKey', '');
    const r = await fetch(`https://api.twelvedata.com/symbol_search?symbol=${encodeURIComponent(q)}&outputsize=20${key ? '&apikey=' + encodeURIComponent(key) : ''}`);
    const j = await r.json(); if (gen !== SEARCH.remoteGen) return;
    const have = new Set(SEARCH.items.map(x => x.s));
    const extra = (j.data || []).filter(d => d.country === 'United States' && !have.has(d.symbol))
      .slice(0, 8).map(d => ({ s: d.symbol, n: d.instrument_name, t: /ETF/i.test(d.instrument_type) ? 'E' : 'S', ex: d.exchange, h: '' }));
    if (extra.length) { SEARCH.items = SEARCH.items.concat(extra); renderSugg(q); }
  } catch {}
}
async function onType() {
  const q = $('symInput').value;
  if (!q.trim()) { showRecent(); return; }
  if (!SEARCH.list) { SEARCH.items = []; renderSugg(q); await loadSymbols(); if ($('symInput').value !== q) return; }
  SEARCH.items = searchLocal(q); SEARCH.act = SEARCH.items.length ? 0 : -1; renderSugg(q);
  clearTimeout(SEARCH.timer); const gen = ++SEARCH.remoteGen;
  if (SEARCH.items.length < 4 && q.trim().length >= 2) SEARCH.timer = setTimeout(() => searchRemote(q.trim(), gen), 350);
}
function pick(it) {
  const s = resolve(it.s); if (!s) return;
  const rec = store.get('recent', []).filter(x => x !== s.key); rec.unshift(s.key); store.set('recent', rec.slice(0, 10));
  $('symInput').value = ''; closeSugg(); $('symInput').blur(); searchMode(false); load(s.key);
}
function searchMode(on) {
  $('top').classList.toggle('searching', on);
  const b = $('searchBtn'); b.setAttribute('aria-expanded', on); b.setAttribute('aria-label', on ? 'סגור חיפוש' : 'חיפוש מניה או מטבע');
  b.querySelector('use').setAttribute('href', on ? '#i-close' : '#i-search');
  if (on) $('symInput').focus(); else $('symInput').value = '';
}
$('searchBtn').onclick = () => searchMode(!$('top').classList.contains('searching'));
$('symInput').addEventListener('input', onType);
$('symInput').addEventListener('focus', () => { loadSymbols(); onType(); });
$('symInput').addEventListener('blur', () => setTimeout(closeSugg, 150));
$('symInput').addEventListener('keydown', e => {
  const n = SEARCH.items.length; if ($('sugg').hidden || !n) return;
  if (e.key === 'ArrowDown') { e.preventDefault(); SEARCH.act = (SEARCH.act + 1) % n; renderSugg($('symInput').value); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); SEARCH.act = (SEARCH.act - 1 + n) % n; renderSugg($('symInput').value); }
  else if (e.key === 'Escape') { closeSugg(); }
});
$('searchForm').addEventListener('submit', e => {
  e.preventDefault();
  const q = $('symInput').value.trim(); if (!q) return;
  const exact = SEARCH.items.find(x => x.s === q.toUpperCase());
  const chosen = SEARCH.act >= 0 && !$('sugg').hidden ? SEARCH.items[SEARCH.act] : null;
  pick(exact || chosen || { s: q });
});
$('settingsBtn').onclick = () => {
  fillSettings(); syncUi(); rulesUi(); repoJson('rules.json').then(R => { if (R) TRACK.rules = R; rulesUi(); });
  $('themeSel').value = themePref();
  $('settings').showModal();
};
$('settings').addEventListener('close', () => {
  if ($('settings').returnValue === 'save') {
    const n = (id, d) => { const v = parseFloat($(id).value); return isFinite(v) && v >= 0 ? v : d; };
    store.set('risk', { acct: n('sAcct', 1000), riskPct: n('sRiskPct', 2), cps: n('sCps', 0.01), cmin: n('sCmin', 1.5), fee: n('sFee', 0.1), minRR: n('sMinRR', 2), cAcct: n('cAcct', 0), cRiskPct: n('cRiskPct', 0) });
    if (!$('plan').hidden && state.sym) $('pRisk').value = defRisk();
    store.set('ghToken', $('ghToken').value.trim());
    store.set('theme', $('themeSel').value); applyTheme();
    const old = store.get('tdKey', ''), k = $('tdKey').value.trim(); store.set('tdKey', k);
    const oldF = store.get('fhKey', ''), f = $('fhKey').value.trim(); store.set('fhKey', f);
    if (state.sym && (k !== old || f !== oldF)) load(state.sym.key); else if (!$('plan').hidden) calcPlan();
    sendRules(true);
  }
});
// ---------- sync between devices (sync.js) ----------
function syncUi(note) {
  const c = Sync.code(), s = Sync.status();
  $('syncOff').hidden = !!c; $('syncOn').hidden = !c; $('syncCode').textContent = c ? Sync.pretty(c) : '';
  $('syncMsg').textContent = note || (!c ? '' : s.state === 'ok' ? 'מסונכרן. עדכון אחרון ' + new Date(s.at).toLocaleTimeString('he-IL', { hour12: false }) : s.state === 'err' ? 'הסנכרון לא הצליח כרגע. האתר ינסה שוב לבד.' : 'מתחבר…');
}
window.addEventListener('sync-status', () => syncUi());
$('syncStart').onclick = async () => { $('syncStart').disabled = true; syncUi('מפעיל…'); await Sync.start(); $('syncStart').disabled = false; syncUi(); };
$('syncJoin').onclick = async () => { $('syncJoin').disabled = true; syncUi('מתחבר…'); const e = await Sync.join($('syncIn').value); $('syncJoin').disabled = false; if (!e) $('syncIn').value = ''; syncUi(e); };
$('syncIn').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); $('syncJoin').click(); } });
$('syncCopy').onclick = async () => { try { await navigator.clipboard.writeText(Sync.pretty(Sync.code())); syncUi('הקוד הועתק.'); } catch { syncUi('לא הצלחתי להעתיק. סמן את הקוד והעתק ידנית.'); } };
$('syncStop').onclick = () => { Sync.stop(); syncUi('המכשיר הזה נותק. הנתונים שבו נשארו.'); };
function fillSettings() {
  $('tdKey').value = store.get('tdKey', ''); $('fhKey').value = store.get('fhKey', ''); $('ghToken').value = store.get('ghToken', '');
  const r = risk(); $('sAcct').value = r.acct; $('sRiskPct').value = r.riskPct; $('sCps').value = r.cps; $('sCmin').value = r.cmin; $('sFee').value = r.fee; $('cAcct').value = r.cAcct || ''; $('cRiskPct').value = r.cRiskPct || ''; $('sMinRR').value = r.minRR;
}
// ---------- his settings -> Telegram and the analyses: they all work by one file, rules.json ----------
// Sent only from the device he changed them on. sync-rules.yml checks the numbers and writes the file, in less than a minute.
function myRules() {
  const r = risk(), usdAt = (acct, pct) => +(acct * pct / 100).toFixed(2), coins = r.cAcct || r.acct;
  return { account: r.acct, risk_usd: usdAt(r.acct, r.riskPct), crypto_account: coins, crypto_risk_usd: usdAt(coins, r.cRiskPct || r.riskPct),
    stock_commission_per_share: r.cps, stock_commission_min: r.cmin, free_orders: $('pFree').checked, crypto_fee_pct_per_side: r.fee, min_reward_risk: r.minRR };
}
const sameRules = () => { const m = myRules(), R = TRACK.rules; return !!R && Object.keys(m).every(k => m[k] === R[k]); };
const onTheWay = () => Date.now() - store.get('rulesAt', 0) < 180000;   // sent, and the file may still be the old one
function rulesUi() {
  $('rulesMsg').textContent = !TRACK.rules ? '' : sameRules() ? 'מסונכרן: טלגרם והניתוחים מחשבים לפי המספרים האלה.'
    : onTheWay() ? 'נשלח לטלגרם ולניתוחים. מתעדכן תוך כדקה.' : 'טלגרם והניתוחים עוד לא מעודכנים במספרים האלה. לחץ "שמור" כדי לעדכן אותם.';
}
let rulesBusy = false;
async function sendRules(byHim) {
  if (byHim) {
    store.set('rulesPending', true);   // until it is really sent: if it fails, the site tries again by itself
    const R = await repoJson('rules.json');
    if (R) { TRACK.rules = R; if (sameRules() && !onTheWay()) { localStorage.removeItem('rulesPending'); return; } }
  }
  if (rulesBusy) return;   // the request that is running sends the newest numbers when it ends
  rulesBusy = true;
  const rules = JSON.stringify(myRules()), why = await runWorkflow('sync-rules.yml', { rules });
  rulesBusy = false;
  if (!why) {
    store.set('rulesAt', Date.now());
    if (rules !== JSON.stringify(myRules())) return sendRules(byHim);
    localStorage.removeItem('rulesPending');
  }
  if (byHim) toast(why ? `נשמר באתר, אבל טלגרם לא עודכן. ${why}` : 'נשמר. מעדכן גם את טלגרם ואת הניתוחים.', why ? 9000 : 3500);
}
const retryRules = () => { if (store.get('rulesPending', false)) sendRules(); };
window.addEventListener('online', retryRules);
// something changed on the other device: show it here right away
window.addEventListener('sync-applied', ev => {
  const ch = ev.detail, has = k => ch.has(k);
  if (has('favs')) { state.favs = store.get('favs', null) || DEFAULT_WATCH; renderWatch(); }
  if ($('settings').open && (has('tdKey') || has('fhKey') || has('ghToken') || has('risk'))) fillSettings();
  if (has('freeOrders')) $('pFree').checked = store.get('freeOrders', true);
  if (!state.sym) return;
  if (has(alertKey())) renderAlerts();
  const typing = $('plan').contains(document.activeElement) && document.activeElement.type === 'number';
  if (has('plan_' + state.sym.key) && !typing) restorePlan(); else if ((has('risk') || has('freeOrders')) && !$('plan').hidden && !typing) calcPlan();
  if (state.sym.kind === 'stock' && (has('tdKey') || has('fhKey'))) load(state.sym.key);
});
window.addEventListener('hashchange', () => { const k = location.hash.slice(1); if (k && (!state.sym || k !== state.sym.key)) load(decodeURIComponent(k)); });
chart.subscribeCrosshairMove(p => {
  const el = $('legend'); el.textContent = '';
  const d = p && p.seriesData && p.seriesData.get(candles); if (!d) return;
  [['O', d.open], ['H', d.high], ['L', d.low], ['C', d.close]].forEach(([k, v]) => { const i = document.createElement('i'); i.textContent = `${k} ${fmt(v)}`; el.append(i); });
});
document.addEventListener('visibilitychange', () => { if (!document.hidden && state.sym && state.sym.kind === 'crypto' && (!state.ws || state.ws.readyState > 1)) load(state.sym.key); });

// ---------- risk settings + trade plan ----------
const RISK_DEF = { acct: 1000, riskPct: 2, cps: 0.01, cmin: 1.5, fee: 0.1, minRR: 2 };   // stocks: cps $ per share, at least cmin $ per order, once the free orders are used up
// crypto has its own account (Binance); an empty field falls back to the stock account's value
const acctOf = () => { const r = risk(), c = state.sym && state.sym.kind === 'crypto'; return { acct: c && r.cAcct || r.acct, pct: c && r.cRiskPct || r.riskPct }; };
const defRisk = () => { const a = acctOf(); return +(a.acct * a.pct / 100).toFixed(2); };
const risk = () => Object.assign({}, RISK_DEF, store.get('risk', {}));
let planLines = [];
function clearPlanLines() { planLines.forEach(l => { try { candles.removePriceLine(l); } catch {} }); planLines = []; }
function openPlan(p, byTap) {
  $('pEntry').value = p.entry; $('pStop').value = p.stop; $('pTarget').value = p.target || '';
  $('pRisk').value = p.risk || defRisk();
  $('plan').hidden = false; $('plan').dataset.targets = JSON.stringify(p.targets || []);
  calcPlan();
  if (byTap) { if (isPhone()) setTab('plan'); else $('plan').scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
}
// how many units risk at most R dollars at the stop, commissions included, and never more than the account can buy
function sizeFor(E, S, R) {
  const r = risk(), acct = acctOf().acct, crypto = state.sym.kind === 'crypto', free = !crypto && $('pFree').checked;
  const stockFee = q => free ? 0 : Math.max(r.cmin, r.cps * q), feeOf = (price, q) => crypto ? price * q * r.fee / 100 : stockFee(q);
  let q, capped = false;
  if (crypto) q = R / ((E - S) + (E + S) * r.fee / 100);
  else {
    q = Math.floor((R - 2 * stockFee(0)) / (E - S));
    while (q > 0 && (E - S) * q + 2 * stockFee(q) > R + 1e-9) q--;
  }
  const maxQ = crypto ? acct / (E * (1 + r.fee / 100)) : Math.floor((acct - stockFee(Math.floor(acct / E))) / E);
  if (q > maxQ) { q = maxQ; capped = true; }
  if (crypto) q = Math.floor(q * 1e6) / 1e6;
  return { q, capped, feeOf, stockFee };
}
// reward:risk after commissions, for the first target that meets his minimum (of the first two), else the better one
function bestTarget(E, S, targets) {
  const T = (targets || []).filter(t => t > E).sort((a, b) => a - b).slice(0, 2);
  if (!(E > S) || !T.length) return {};
  const { q, feeOf } = sizeFor(E, S, defRisk());
  if (!(q > 0)) return { q: 0 };
  const loss = (E - S) * q + feeOf(E, q) + feeOf(S, q);
  const L = T.map(t => { const prof = (t - E) * q - feeOf(E, q) - feeOf(t, q); return { t, q, loss, prof, rr: prof / loss }; });
  return L.find(x => x.rr >= risk().minRR) || L.reduce((a, b) => b.rr > a.rr ? b : a);
}
function calcPlan() {
  if (!state.sym) return;
  const r = { ...risk(), acct: acctOf().acct }, crypto = state.sym.kind === 'crypto';
  decideSoon();
  const E = +$('pEntry').value, S = +$('pStop').value, T = +$('pTarget').value, R = +$('pRisk').value;
  const out = $('pOut'); out.textContent = '';
  // the decision goes on top, then the risk/reward bar, then the numbers
  const top = document.createElement('div'), rows = document.createElement('div');
  top.style.display = rows.style.display = 'grid'; top.style.gap = '6px'; rows.style.gap = '4px';
  out.append(top, rows);
  const row = (k, v) => { const d = document.createElement('div'); d.className = 'row2'; const a = document.createElement('span'); a.textContent = k; const b = document.createElement('span'); b.textContent = v; d.append(a, b); rows.append(d); };
  const note = t => { const d = document.createElement('div'); d.className = 'planNote'; d.textContent = t; rows.append(d); };
  const verdict = (ok, t) => { const d = document.createElement('div'); d.className = 'verdict ' + (ok ? 'ok' : 'bad'); d.setAttribute('role', 'status'); d.append(icon(ok ? 'check' : 'alert')); const sp = document.createElement('span'); sp.textContent = t; d.append(sp); top.append(d); };
  clearPlanLines();
  if (!(E > 0 && S > 0)) return;
  if (S >= E) { verdict(false, 'בעסקת לונג הסטופ חייב להיות מתחת למחיר הכניסה.'); return; }
  const free = !crypto && $('pFree').checked;
  $('pFreeRow').hidden = crypto;
  const { q, capped, feeOf, stockFee } = sizeFor(E, S, R);
  const fq = v => crypto ? v.toFixed(6).replace(/0+$/, '').replace(/\.$/, '') : String(v);
  planLines.push(candles.createPriceLine({ price: E, color: '#2962ff', lineWidth: 2, lineStyle: 0, title: 'כניסה' }));
  planLines.push(candles.createPriceLine({ price: S, color: '#ff1744', lineWidth: 2, lineStyle: 0, title: 'סטופ' }));
  if (T > 0) planLines.push(candles.createPriceLine({ price: T, color: '#00e676', lineWidth: 2, lineStyle: 0, title: 'יעד' }));
  store.set('plan_' + state.sym.key, { entry: E, stop: S, target: T, risk: R, targets: JSON.parse($('plan').dataset.targets || '[]') });
  if (!(q > 0)) {
    const one = (E - S) + (crypto ? 0 : 2 * stockFee(1));
    verdict(false, crypto ? 'הסיכון קטן מדי לעסקה הזו.' : `הסיכון לא מספיק אפילו למניה אחת: מניה אחת מסכנת ${fmt(one)}$ כולל עמלות.`);
    return;
  }
  const loss = (E - S) * q + feeOf(E, q) + feeOf(S, q);
  row(crypto ? 'כמות' : 'מספר מניות', fq(q));
  row('שווי הפוזיציה', `${fmt(E * q)}$ (${(E * q / r.acct * 100).toFixed(0)}% מהחשבון)`);
  row('הפסד אם הסטופ נוגע (נטו)', `-${loss.toFixed(2)}$`);
  if (!crypto) row('עמלות (קנייה + מכירה)', free ? `0$ (בלי ההטבה: ${(2 * Math.max(r.cmin, r.cps * q)).toFixed(2)}$)` : `${(2 * stockFee(q)).toFixed(2)}$`);
  let rr = null;
  const tg = [...new Set([T, ...JSON.parse($('plan').dataset.targets || '[]')].filter(x => x > E))].sort((a, b) => a - b);
  tg.forEach((t, i) => {
    const prof = (t - E) * q - feeOf(E, q) - feeOf(t, q), x = prof / loss;
    if (t === T || (rr == null && !(T > 0))) rr = x;
    row(`רווח ביעד ${fmt(t)} (נטו)`, `${prof >= 0 ? '+' : ''}${prof.toFixed(2)}$ · ${x.toFixed(2)}R`);
  });
  if (T > E) top.append(rrBar(E, S, T, rr));
  if (capped) note('לידיעה, לא חוסם: הכמות הוקטנה לסכום שיש בחשבון, ולכן ההפסד האפשרי קטן מהמקסימום שהגדרת.');
  if (rr != null && rr < r.minRR) verdict(false, `לא להיכנס במספרים האלה: על כל 1$ סיכון מרוויחים רק ${rr.toFixed(2)}$, והמינימום שלך הוא ${r.minRR}$.`);
  else if (rr != null) verdict(true, `המספרים עומדים בכללים שלך: סיכון ${loss.toFixed(2)}$, יחס ${rr.toFixed(2)}. מתי להיכנס? רק כשהתשובה למעלה ירוקה.`);
}
// risk vs reward at a glance: red = distance to the stop, green = distance to the target
function rrBar(E, S, T, rr) {
  const w = document.createElement('div'); w.className = 'rr';
  w.setAttribute('aria-label', `סטופ ${fmt(S)}, כניסה ${fmt(E)}, יעד ${fmt(T)}`);
  const tr = document.createElement('div'); tr.className = 'track';
  const span = T - S, rk = Math.max(8, Math.min(92, (E - S) / span * 100));
  const a = document.createElement('i'); a.className = 'risk'; a.style.width = rk + '%';
  const m = document.createElement('i'); m.className = 'entry';
  const b = document.createElement('i'); b.className = 'rew'; b.style.flex = '1';
  tr.append(a, m, b);
  const lb = document.createElement('div'); lb.className = 'lbl';
  [['סטופ', S], ['כניסה', E], ['יעד', T]].forEach(([k, v]) => { const s = document.createElement('span'); s.textContent = k + ' '; const bb = document.createElement('b'); bb.textContent = fmt(v); s.append(bb); lb.append(s); });
  w.append(tr, lb);
  if (rr != null) { const r = document.createElement('div'); r.className = 'ratio'; r.textContent = `על כל 1$ סיכון, ${rr.toFixed(2)}$ רווח אפשרי (אחרי עמלות)`; w.append(r); }
  return w;
}
['pEntry', 'pStop', 'pTarget', 'pRisk'].forEach(id => $(id).addEventListener('input', calcPlan));
$('pFree').checked = store.get('freeOrders', true);
$('pFree').addEventListener('change', () => { store.set('freeOrders', $('pFree').checked); calcPlan(); sendRules(true); });
$('planClear').onclick = () => { clearPlanLines(); $('plan').hidden = true; try { localStorage.removeItem('plan_' + state.sym.key); } catch {} };
function restorePlan() {
  clearPlanLines(); $('plan').hidden = true;
  const p = state.sym && store.get('plan_' + state.sym.key, null);
  if (p && state.bars.length) openPlan(p);
}

// ---------- "נתח עכשיו": GitHub Actions -> Claude routine ----------
const REPO = 'reuven20202/trading-chart';
async function runWorkflow(file, inputs) {   // null = started, or what went wrong
  const tok = store.get('ghToken', ''); if (!tok) return 'צריך להגדיר פעם אחת טוקן גיטהאב בהגדרות.';
  try {
    const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${file}/dispatches`, {
      method: 'POST',
      headers: { Authorization: 'Bearer ' + tok, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', 'Content-Type': 'application/json' },
      body: JSON.stringify({ ref: 'main', inputs }),
    });
    return r.status === 204 ? null : r.status === 401 ? 'טוקן הגיטהאב לא תקין או שפג תוקפו.' : (r.status === 403 || r.status === 404) ? 'לטוקן אין הרשאת Actions (Read and write) למאגר trading-chart.' : 'שגיאה ' + r.status + '.';
  } catch { return 'אין חיבור לאינטרנט?'; }
}

// ---------- the answer: enter / wait / don't enter ----------
// Same rules as monitor/monitor.py (the Telegram alerts): a candle must close past the trigger, no chasing, stop and targets.
const TF_HE = { '15m': 'רבע שעה', '1h': 'שעה', '4h': '4 שעות', '1d': 'יום' };
const TF_S = { '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };
const MAX_AGE_H = { '15m': 24, '1h': 24, '4h': 120, '1d': 336 };   // after this an analysis is too old to act on
const FRESH_R = 0.25;
const TRACK = { id: '', at: 0, busy: false, st: null, journal: null, rules: null, stateOk: false };
const repoJson = p => fetch(`https://raw.githubusercontent.com/${REPO}/main/${p}?v=${Math.floor(Date.now() / 10000)}`).then(r => r.ok ? r.json() : null).catch(() => null);
// what this kind of trade did in the past, on his account (rules.json: tested). no = it lost money, so it is not approved
function tested(kind, tf) {
  const R = TRACK.rules, t = R && R.tested && (R.tested[kind] || {})[tf]; if (!t) return null;
  const paid = t.length > 3 && !$('pFree').checked, avg = paid ? t[3] : t[2];
  return { n: t[0], win: t[1], avg, paid, risk: R.tested_risk_usd || 20, no: !!R.only_tested_winners && avg <= 0 };
}
// His discipline break (rules.json), counted from HIS trades: the ones he was told to enter ("ok"), without those he deleted on the
// results page ("לא נכנסתי"), and the ones he recorded himself, by his own result. Read on every render, so deleting a trade there changes the answer here.
function myPause(journal, rules, gone, fills, now = Date.now()) {
  const R = { max_consecutive_losses: 2, pause_hours_after_streak: 24, max_weekly_loss_usd: 60, ...rules }, off = new Set(gone);
  const closed = (journal || []).filter(j => !off.has(j.id) && (j.ok || fills[j.id])).map(j => {
    const v = fills[j.id], at = Date.parse(j.closed || v && v.at || j.triggered || j.published);
    if (!v) return { at, res: j.outcome, pnl: j.pnl || 0 };
    if (v.x == null) return { at, res: 'open', pnl: 0 };
    const pnl = (v.x - v.e) * v.q - (v.fee || 0);
    return { at, res: pnl > 0 ? 'win' : 'loss', pnl };
  }).filter(j => j.res === 'win' || j.res === 'loss').sort((a, b) => b.at - a.at);   // newest first
  const w = closed.findIndex(j => j.res === 'win'), n = w < 0 ? closed.length : w;
  if (R.max_consecutive_losses && n >= R.max_consecutive_losses) {
    const until = closed[0].at + R.pause_hours_after_streak * 3600000;
    if (now < until) {
      const d = new Date(until), p = x => String(x).padStart(2, '0');
      return `${n} הפסדים ברצף. הפסקה עד ${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
    }
  }
  const sun = new Date(now); sun.setHours(0, 0, 0, 0); sun.setDate(sun.getDate() - sun.getDay());
  const wk = closed.filter(j => j.at >= sun.getTime()).reduce((a, j) => a + j.pnl, 0);
  return R.max_weekly_loss_usd && wk <= -R.max_weekly_loss_usd ? `הפסד שבועי של $${Math.abs(wk).toFixed(0)} (המגבלה $${R.max_weekly_loss_usd}). הפסקה עד יום ראשון` : null;
}
const lsJson = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
const bullOf = a => { const i = (a && a.scenarios || []).findIndex(s => s.side === 'bull' && s.entry && s.stop && (s.entry_op || 'above') === 'above'); return i < 0 ? null : { ...a.scenarios[i], i, tf: a.scenarios[i].entry_tf || '4h' }; };

// what already happened to the scenario since it was published
function replay(bars, sc, upd, now) {
  const sec = TF_S[sc.tf], T1 = Math.min(...(sc.targets || []).filter(t => t > sc.entry));
  let st = { status: 'waiting' };
  for (const b of bars) {
    const end = b.end || b.time + sec;
    if (st.status === 'waiting') {
      if (end <= upd || end > now || b.wait) continue;
      if (b.close > sc.entry) st = { status: 'triggered', P: b.close };
      else if (b.close < sc.stop) return { status: 'cancelled' };
    } else {
      if (b.low <= sc.stop) return { status: 'stopped' };
      if (b.high >= T1) return { status: 'hit', P: st.P };
    }
  }
  return st;
}
// ---------- stocks: did the candle close past the trigger? checked here, on the phone, the moment it closes ----------
// The server (monitor.py) needs about half a minute after each quarter hour. Until its answer arrives this is what the card uses:
// first the candle built from the live trades, and 4 seconds later the official candle from Twelve Data, which replaces it.
const CND = { id: '', tf: null, rows: [], made: [], live: null, at: 0, tryAt: 0, busy: false };
const CLOSE_CALL = 0.0002;   // a home-made close this near the trigger or the stop (0.02%) waits for the official candle
const LAST_TRADE = 10;       // seconds: a home-made candle counts only if trades were still arriving this close to its end
function candleEnd(time, tf) {   // the last candle of the day ends with the session, even if it is shorter
  const s = session((tf.sec >= 86400 ? time + 16 * 3600 : time) * 1000);
  return tf.sec >= 86400 ? s.close : Math.min(time + tf.sec, s.close);
}
function candleNow(tf, now = realNow() / 1000) {   // when the last candle ended (today) and when the current one ends
  const s = session(now * 1000);
  if (!s.trading || now < s.open) return { last: 0, next: 0 };
  if (now >= s.close) return { last: s.close, next: 0 };
  if (tf.sec >= 86400) return { last: 0, next: s.close };
  const start = stockBucket(now * 1000, tf);
  return { last: start > s.open ? start : 0, next: candleEnd(start, tf) };
}
function candleSetup() {   // the candles follow the plan's timeframe, not the one shown on the chart
  const a = state.analysis, sc = bullOf(a), y = state.sym;
  const id = a && sc && y && y.kind === 'stock' && a.key === y.key ? `${a.key}|${a.updated}|${sc.tf}` : '';
  if (CND.id !== id) Object.assign(CND, { id, tf: id ? TFS.find(t => t.id === sc.tf) || null : null, rows: [], made: [], live: null, at: 0, tryAt: 0, busy: false });
  return !!CND.tf;
}
function candleTrade(p, ms) {
  if (!candleSetup()) return;
  const t = stockBucket(ms, CND.tf), l = CND.live;
  if (l && t === l.time) { l.high = Math.max(l.high, p); l.low = Math.min(l.low, p); l.close = p; l.ms = ms; return; }
  if (l && t < l.time) return;
  if (l) CND.made = CND.made.concat(l).slice(-5);
  CND.live = { time: t, end: candleEnd(t, CND.tf), high: p, low: p, close: p, ms };
}
async function refreshCandles() {
  if (!candleSetup() || CND.busy || document.hidden || !store.get('tdKey', '')) return;
  const now = realNow() / 1000, { last } = candleNow(CND.tf, now);
  // once when the plan is opened, 4 seconds after each close, and once more 40 seconds after it in case the first answer was early
  const due = !CND.at || (last && [4, 40].some(d => now >= last + d && CND.at < last + d));
  if (!due || now - CND.tryAt < 20) return;
  const id = CND.id, tf = CND.tf; CND.busy = true; CND.tryAt = now;
  try {
    const rows = await tdFetch(state.sym.td || state.sym.key, tf, 50);
    if (CND.id !== id) return;
    // a row fetched before its candle ended is only partial, so it must not decide anything
    CND.rows = rows.map(b => ({ ...b, end: candleEnd(b.time, tf) })).filter(b => b.end + 3 <= now);
    CND.at = now;
  } catch {} finally { if (CND.id === id) CND.busy = false; }
  renderDecision();
}
function localTrack(a, sc, now = realNow() / 1000) {   // null = not enough information here, use the server's answer
  if (!candleSetup()) return null;
  const upd = Date.parse(a.updated) / 1000, off = CND.rows, lastOff = off.length ? off[off.length - 1].time : 0;
  const sure = b => b.end - b.ms / 1000 <= LAST_TRADE && [sc.entry, sc.stop].every(x => Math.abs(b.close / x - 1) >= CLOSE_CALL);
  const mine = CND.made.concat(CND.live || []).filter(b => b.time > lastOff).map(b => ({ ...b, wait: !sure(b) }));
  const bars = off.concat(mine); if (!bars.length) return null;
  const st = replay(bars, sc, upd, now);
  // "waiting" is only a fact when the official candles cover the whole time since the analysis
  return st.status === 'waiting' || off.length && off[0].time <= upd ? st : null;
}
// the server's record and the check made here: whichever is further along wins; the server's entry price is kept when it has one
function pickTrack(srv, loc) {
  if (!loc || loc.status === 'waiting') return srv || (loc && CND.at ? loc : null);
  if (!srv || srv.status === 'waiting') return loc;
  if (srv.status === 'triggered' && (loc.status === 'hit' || loc.status === 'stopped')) return { ...loc, P: srv.P };
  return srv;
}
async function refreshTrack(force) {
  const a = state.analysis, sc = bullOf(a), sym = state.sym; if (!a || !sc || !sym) return;
  const id = a.key + '|' + a.updated, now = Date.now() / 1000, sec = TF_S[sc.tf] || 14400;
  const newCandle = Math.floor((now - 3) / sec) !== Math.floor((TRACK.at - 3) / sec);
  // the server's answer to a stock candle arrives 20-60 seconds after the quarter hour: ask often until then
  const every = sym.kind === 'stock' && now % 900 < 150 && session(now * 1000).trading ? 10 : 60;
  if (TRACK.id !== id) Object.assign(TRACK, { id, at: 0, st: null, stateOk: false, busy: false });
  else if (TRACK.busy || (!force && !newCandle && now - TRACK.at < every)) return;
  TRACK.busy = true; TRACK.at = now;
  const upd = Date.parse(a.updated) / 1000;
  const [mon, journal, rules, bars] = await Promise.all([repoJson('monitor/state.json'), repoJson('monitor/journal.json'), repoJson('rules.json'),
    sym.kind !== 'crypto' ? null : (async () => {
      for (const base of BN_REST) try {
        const r = await fetch(`${base}/api/v3/klines?symbol=${sym.binance}&interval=${sc.tf}&startTime=${Math.floor((upd - sec) * 1000)}&limit=1000`);
        if (r.ok) return (await r.json()).map(k => ({ time: k[0] / 1000, high: +k[2], low: +k[3], close: +k[4] }));
      } catch {}
      return null;
    })(),
  ]);
  if (journal) TRACK.journal = journal;
  if (rules) TRACK.rules = rules;
  if (TRACK.id !== id) return;
  TRACK.busy = false;
  TRACK.stateOk = !!mon;
  if (sym.kind === 'crypto') TRACK.st = bars ? replay(bars, sc, upd, Date.now() / 1000) : null;
  else {   // stocks: the server's record; decide() adds the check made here (localTrack)
    const m = mon && mon[`${id}|${sc.i}`];
    TRACK.st = !m ? null : m.status === 'triggered' ? { status: (m.hit || []).length ? 'hit' : 'triggered', P: m.trig_price } : { status: m.status === 'done' ? 'hit' : m.status };
  }
  renderDecision();
}
// the highest entry price at which the reward:risk still meets his minimum
function maxEntry(sc, hi) {
  const ok = e => (bestTarget(e, sc.stop, sc.targets).rr || 0) >= risk().minRR;
  if (ok(hi)) return hi;
  let lo = sc.stop + (hi - sc.stop) * 0.02; if (!ok(lo)) return null;
  for (let i = 0; i < 40; i++) { const m = (lo + hi) / 2; if (ok(m)) lo = m; else hi = m; }
  return lo;
}
const down = (p, ref) => { const k = ref >= 1000 ? 1 : ref >= 1 ? 100 : 1e6; return Math.floor(p * k) / k; };
// stocks: the orders to type in Blink. One limit price, the highest that still fits his rules with this target, and a quantity that keeps his
// risk even if the order is filled exactly there. So the numbers stay put while he types them. From heyblink.com/support-category/investments:
// Take Profit / Stop works only on shares he already has, and a Limit stays open for up to 90 days.
function blinkOrder(sc, t, P) {
  const hi = t && state.sym.kind === 'stock' && maxEntry({ ...sc, targets: [t] }, P + FRESH_R * (P - sc.stop)); if (!hi) return null;
  const lim = down(hi, hi), b = bestTarget(lim, sc.stop, [t]);
  // \u00a0: a number stays on the same line as its name
  return { ...b, lim, steps: [`קנייה מסוג Limit, כמות\u00a0${b.q}, מחיר\u00a0${fmt(lim)}$.`, `מיד אחרי שנקנתה: Take Profit / Stop, כמות\u00a0${b.q}, רווח\u00a0${fmt(t)}$, סטופ\u00a0${fmt(sc.stop)}$.`] };
}
// when the answer can change: the price may already be above the trigger, but only the close counts
function candleNote(sc, price) {
  const tf = TFS.find(t => t.id === sc.tf); if (!tf) return '';
  const now = realNow() / 1000, stock = state.sym.kind === 'stock';
  const c = stock ? candleNow(tf, now) : { last: Math.floor(now / tf.sec) * tf.sec, next: (Math.floor(now / tf.sec) + 1) * tf.sec };
  if (c.last && now - c.last < (stock && !store.get('tdKey', '') ? 60 : 8)) return '. נר נסגר הרגע, בודק אותו';
  if (!c.next || c.next - now > 86400) return '';
  const d = new Date(c.next * 1000), p = x => String(x).padStart(2, '0');
  return `${price > sc.entry ? ', כבר מעל, אבל קובעת רק הסגירה' : ''}. הנר הנוכחי נסגר ב-${p(d.getHours())}:${p(d.getMinutes())}`;
}
// returns { c, t: the answer, why: one sentence, short: the same in one line of numbers, next: what to do, order: { t, steps } for Blink, checks: [[ok, text]], nums, past }
// c: go = enter, wait = not yet, no = a real "don't enter", na = nothing to judge by (missing, old, or still checking). Red is only for "no".
function decide() {
  const dip = dipAnswer(state.sym.key); if (dip) return dip;
  const a = state.analysis, B = state.bars, price = B.length ? B[B.length - 1].close : null;
  const loading = { c: 'na', t: 'בודק…', why: 'טוען את הניתוח.' };   // the card keeps its place, so nothing jumps when the answer arrives
  if (a && a.key !== state.sym.key) return loading;
  if (!a) return state.noAna ? { c: 'na', t: 'אין עדיין ניתוח', why: `אין על מה לבסס תשובה ל-${state.sym.key}.`, next: 'לחץ "נתח עכשיו" בלשונית ניתוח.' } : loading;
  const sc = bullOf(a);
  if (!sc) return { c: 'no', t: 'לא להיכנס', why: 'בניתוח הנוכחי אין תוכנית קנייה.', next: 'חכה לניתוח חדש.' };
  const age = (Date.now() - Date.parse(a.updated)) / 3600000;
  if (age > (MAX_AGE_H[sc.tf] || 120)) return { c: 'na', t: 'צריך ניתוח חדש', why: `הניתוח מלפני ${age > 48 ? Math.round(age / 24) + ' ימים' : Math.round(age) + ' שעות'}, והשוק כבר השתנה.`, next: 'לחץ "נתח עכשיו" כדי לקבל תשובה מעודכנת.' };
  if (price == null) return { c: 'na', t: 'אין תשובה כרגע', why: 'אין מחיר חי, ולכן אי אפשר לבדוק.', next: 'אל תיכנס עד שהמחיר יחזור.' };
  const srv = TRACK.id === a.key + '|' + a.updated ? TRACK.st : null;
  const st = state.sym.kind === 'stock' ? pickTrack(srv, localTrack(a, sc)) : srv;
  const again = 'לחץ "נתח עכשיו" כדי לחפש הזדמנות חדשה.', tfn = TF_HE[sc.tf] || sc.tf, past = tested(state.sym.kind, sc.tf);
  if (!st && TRACK.busy) return { c: 'na', t: 'בודק…', why: 'בודק מה קרה מאז הניתוח.' };
  if (st && st.status === 'cancelled') return { c: 'no', t: 'לא להיכנס', why: `התוכנית בוטלה: נר נסגר מתחת ל-${fmt(sc.stop)}.`, next: again };
  if (st && st.status === 'stopped') return { c: 'no', t: 'לא להיכנס', why: `התוכנית נגמרה: המחיר ירד לסטופ (${fmt(sc.stop)}).`, next: again };
  if (st && st.status === 'sold') return { c: 'no', t: 'לא להיכנס', why: 'התוכנית נגמרה: העסקה נמכרה לפני הדוח הכספי.', next: 'חכה ליום שאחרי הדוח, ואז הרץ ניתוח חדש.' };
  if (st && st.status === 'hit') return { c: 'no', t: 'לא להיכנס', why: 'איחרת: המחיר כבר הגיע ליעד הראשון.', next: again };
  if (past && past.no) return { c: 'no', t: 'לא להיכנס', why: `פריצות בנר של ${tfn} הפסידו בבדיקה${past.paid ? ' כשמשלמים עמלה' : ''}: ${past.win}% הצליחו, ${usd(past.avg)} לעסקה (${past.n.toLocaleString('en-US')} עסקאות).`,
    next: past.paid && tested('stock', '1d') ? 'חכה לחודש הבא, כשיהיו שוב פעולות בלי עמלה.' : 'חפש עסקה בנר יומי (ניתוח מסוג סווינג), או בדוק את "עסקת היום".' };
  if (state.sym.kind === 'stock' && !EV.d) return { c: 'na', t: 'בודק…', why: 'בודק אם יש דוח כספי בקרוב.' };   // never green before this is known
  // the company's reports, like report_block in monitor.py: none since the analysis and none soon. A day trade only stays away from the day itself, a long-term plan only gets a warning
  const ev = state.sym.kind === 'stock' && EV.d && EV.d[state.sym.key], rd = daysToReport(ev), lim = { day: 0, long: -1 }[styleOf(a)] ?? (TRACK.rules || {}).report_days_swing ?? 14;
  if (ev && Math.max(ev.last || 0, ev.next < realNow() / 1000 ? ev.next : 0) * 1000 > Date.parse(a.updated)) return { c: 'na', t: 'צריך ניתוח חדש', why: 'פורסם דוח כספי אחרי הניתוח, ולכן הוא כבר לא מעודכן.', next: 'לחץ "נתח עכשיו" כדי לקבל תשובה מעודכנת.' };
  if (rd != null && rd <= lim) return { c: 'no', t: 'לא להיכנס', short: `דוח כספי ב-${reportText(ev)}`, why: `דוח כספי ב-${reportText(ev)}. לא נכנסים כל כך קרוב לדוח, כי המניה יכולה לקפוץ אחריו מעבר לסטופ.`, next: 'חכה ליום שאחרי הדוח, ואז הרץ ניתוח חדש.' };
  // a stock's first check is done by the server right after the analysis is published (or at the next quarter hour): waiting, not an error
  if (!st && state.sym.kind === 'stock' && TRACK.stateOk && age < 0.75) {
    const q = new Date(Math.ceil(Date.now() / 900000) * 900000 + 180000), p = x => String(x).padStart(2, '0');
    return { c: 'na', t: 'ממתין לבדיקה הראשונה', why: 'הניתוח חדש, והשרת עוד לא סיים לבדוק את תנאי הכניסה.',
      next: `אל תיכנס בינתיים. התשובה תופיע כאן לבד, ${age < 0.07 ? 'בדרך כלל תוך כמה דקות' : `בערך עד ${p(q.getHours())}:${p(q.getMinutes())}`}.` };
  }
  if (!st || !TRACK.rules) return { c: 'na', t: 'אין תשובה כרגע', why: 'לא הצלחתי לבדוק אם תנאי הכניסה התקיים.', next: 'אל תיכנס בינתיים. האתר ינסה שוב לבד.' };

  const trig = st.status === 'triggered', min = risk().minRR;
  const E = trig ? price : sc.entry, b = bestTarget(E, sc.stop, sc.targets), chase = trig ? st.P + FRESH_R * (st.P - sc.stop) : null;
  const near = !trig || price <= chase, rrOk = (b.rr || 0) >= min;
  const cap = maxEntry(sc, trig ? chase : sc.entry), capTxt = cap && fmt(down(cap, cap));
  const o = blinkOrder(sc, b.t, trig ? st.P : sc.entry);
  const order = o && { t: `עכשיו לא שולחים כלום${!trig && price <= o.lim ? ', כי Limit תקנה מיד' : ''}. כשהתשובה תהיה ירוקה, לפי הסדר:`, steps: o.steps };
  const checks = [
    [trig, trig ? `נר של ${tfn} נסגר מעל ${fmt(sc.entry)}` : `עוד לא: נר של ${tfn} צריך להיסגר מעל ${fmt(sc.entry)}. המחיר עכשיו ${fmt(price)}${candleNote(sc, price)}`],
    [rrOk, b.q === 0 ? 'הסיכון שהגדרת קטן מדי לעסקה הזו' : b.rr == null ? 'אין יעד מעל המחיר הזה' : `על כל 1$ סיכון, רווח אפשרי של ${b.rr.toFixed(2)}$. צריך לפחות ${min}$`],
  ];
  if (trig) checks.push([near, near ? 'המחיר עדיין קרוב לנקודת הכניסה' : `המחיר כבר ברח: ${fmt(price)}`]);
  if (rd > SOON) checks.push([true, `אין דוח כספי בשבועיים הקרובים. הבא: ${reportText(ev)}`]);
  const look = lookNews(EV.d && EV.d[state.sym.key]);
  const first = [look && { t: `יש כותרת מהשבוע האחרון על ${look.tag}. קרא אותה לפני שאתה נכנס:`, n: look },
    soonText(ev),
    rd == null && state.sym.kind === 'stock' && !(ev && ev.fund) && 'לא מצאתי את תאריך הדוח הבא. בדוק אותו לפני הקנייה.'].filter(Boolean);
  if (price <= sc.stop) return { c: 'no', t: 'לא להיכנס', why: `המחיר (${fmt(price)}) נמצא מתחת לסטופ (${fmt(sc.stop)}).`, next: trig ? again : `חכה. התוכנית חוזרת להיות רלוונטית רק אם נר של ${tfn} נסגר מעל ${fmt(sc.entry)}.`, checks };
  if (!TRACK.journal) return { c: 'na', t: 'אין תשובה כרגע', why: 'לא הצלחתי לבדוק אם אתה בהפסקה אחרי הפסדים.', next: 'אל תיכנס בינתיים. האתר ינסה שוב לבד.', checks };
  const pause = myPause(TRACK.journal, TRACK.rules, lsJson('notTaken', []), lsJson('fills', {}));
  if (pause) return { c: 'no', t: 'לא להיכנס', why: pause + '.', next: 'זה כלל המשמעת שלך: חכה לסוף ההפסקה. לא נכנסת לעסקאות האלה? מחק אותן בדף התוצאות.', checks };
  if (!rrOk && !cap) return { c: 'no', t: 'לא להיכנס', why: b.q === 0 ? 'הסיכון שהגדרת קטן מדי בשביל העסקה הזו.' : 'הרווח האפשרי קטן מדי לעומת הסיכון.', next: again, checks };
  if (!trig) {
    if (!rrOk) return { c: 'no', t: 'לא להיכנס', why: `הקנייה עוד לא אושרה, וגם במחיר ${fmt(sc.entry)} הרווח האפשרי קטן מדי לעומת הסיכון.`,
      next: `חכה לשני דברים, לפי הסדר: נר של ${tfn} שנסגר מעל ${fmt(sc.entry)}, ואז ירידה של המחיר ל-${capTxt} או פחות. אל תשים פקודת קנייה לפני כן.`, checks };
    return { c: 'wait', t: 'לחכות', short: `נכנסים רק אם נר של ${tfn} נסגר מעל ${fmt(sc.entry)}`, why: 'המספרים עומדים בכללים שלך, אבל הקנייה עוד לא אושרה.', next: `נכנסים רק אחרי שנר של ${tfn} נסגר מעל ${fmt(sc.entry)}. אם זה לא קורה, לא עושים כלום.`, order, checks, past };
  }
  if (!near || !rrOk) return { c: 'wait', t: 'לחכות, לא לרדוף', short: cap ? `נכנסים רק אם המחיר חוזר ל-${capTxt} או פחות` : '', why: !near ? 'הקנייה אושרה, אבל המחיר כבר ברח למעלה.' : 'הקנייה אושרה, אבל במחיר של עכשיו הרווח האפשרי קטן מדי.',
    next: cap ? `נכנסים רק אם המחיר חוזר ל-${capTxt} או פחות, כל עוד הוא מעל ${fmt(sc.stop)}.` : again, order, checks };
  if (state.sym.kind === 'stock' && !inSession(Date.now())) return { c: 'wait', t: 'לחכות', why: 'התנאים מתקיימים, אבל המסחר בארה"ב סגור עכשיו.', next: 'בדוק שוב כשהמסחר נפתח. המחיר יכול לקפוץ בפתיחה.', order, checks };
  if (!TRACK.stateOk || !['on', 'poll'].includes(state.live)) return { c: 'wait', t: 'לחכות', why: 'התנאים נראים טוב, אבל אין כרגע חיבור מלא לנתונים.', next: 'אל תיכנס עד שהחיבור חוזר.', order, checks };
  const sell = state.sym.kind === 'stock' && styleOf(a) === 'swing' ? 'ביעד, בסטופ, או יום לפני דוח כספי. תקבל הודעה בטלגרם' : 'ביעד או בסטופ', n = o || b;
  return { c: 'go', t: first.length ? 'אפשר להיכנס, אבל קודם בדוק' : 'אפשר להיכנס', short: `קנייה עד ${o ? fmt(o.lim) : capTxt} · סטופ ${fmt(sc.stop)} · יעד ${fmt(b.t)}`, why: 'כל התנאים בתוכנית ובכללים שלך מתקיימים עכשיו.',
    next: o ? `קונים לפי הפקודות כאן למטה, ומוכרים רק ${sell}.` : `לא לקנות מעל ${capTxt}. שים סטופ מיד עם הקנייה, ומכור רק ${sell}.`, checks, past,
    order: o && { t: 'אם אתה נכנס, שלח אותן לפי הסדר.', steps: [...o.steps, 'לא נקנתה היום? בטל אותה. בבלינק היא נשארת פתוחה עד 90 יום.'] },
    nums: [o ? ['לימיט', fmt(o.lim)] : ['קנייה', fmt(price)], ['סטופ', fmt(sc.stop)], ['יעד', fmt(b.t)], ['כמות', String(n.q)], ['הפסד אפשרי', usd(-n.loss)], ['רווח אפשרי', usd(n.prof)]],
    warn: [...first, a.bias === 'bearish' ? 'שים לב: הכיוון הכללי בניתוח הוא ירידה, אז זו עסקה נגד המגמה.' : a.bias === 'neutral' ? 'שים לב: הניתוח ניטרלי, אין יתרון ברור לעלייה.' : ''].filter(Boolean) };
}
let decT = 0, decSig = '';
function decideSoon() { if (!decT) decT = setTimeout(() => { decT = 0; refreshTrack(); refreshCandles(); renderDecision(); }, 1000); }
const ICON = { go: 'check', wait: 'clock', no: 'x', na: 'info' };
function answerHead(el, d, label) {   // the same card for "enter or not" and for today's trade
  const h = add(el, 'div', 'dHead'); h.append(icon(ICON[d.c]));
  const tx = add(h, 'div', 'dText'); if (label) add(tx, 'small', '', label); add(tx, 'strong', '', d.t);
  if (d.short) add(tx, 'p', 'dShort', d.short);   // the one-line version above the chart on a phone: the numbers themselves
  if (d.why) add(tx, 'p', 'dWhy', d.why);
  return h;
}
function numGrid(el, nums) { const g = add(el, 'div', 'dNums'); nums.forEach(([k, v]) => { const c = add(g, 'div'); add(c, 'span', '', k); add(c, 'b', '', v); }); }
function stepList(el, steps) { const ol = add(el, 'ol', 'steps'); steps.forEach(q => add(ol, 'li', '', q)); }
function warnLines(el, list) { (list || []).forEach(w => { const p = add(el, 'p', 'dWarn'); p.append(icon('alert', 'sm')); const s = add(p, 'span', '', w.t || w); if (w.n) newsLink(s, w.n); }); }
function renderDecision() {
  const el = $('decision'), d = state.sym ? decide() : null, sig = JSON.stringify(d);
  if (sig === decSig) return;   // redraw only when something really changed
  decSig = sig; const was = el.offsetHeight;
  el.hidden = !d; el.textContent = '';
  if (d) {
    el.className = 'decision ' + d.c;
    const go = add(answerHead(el, d, d.label || `${state.sym.key}: להיכנס עכשיו?`), 'button', 'dGo'); go.type = 'button'; go.setAttribute('aria-label', 'כל הפרטים'); go.append(icon('next'));
    const more = add(el, 'div', 'dMore');
    warnLines(more, d.warn);
    if (d.next) { const n = add(more, 'p', 'dNext'); add(n, 'b', '', 'מה עושים: '); n.append(d.next); }
    if (d.order) { const p = add(more, 'p', 'dNext'); add(p, 'b', '', 'הפקודות בבלינק: '); p.append(d.order.t); stepList(more, d.order.steps); }
    if (d.nums) numGrid(more, d.nums);
    if (d.checks) { const ul = add(more, 'ul', 'dChecks'); d.checks.forEach(([ok, t]) => { const li = add(ul, 'li', ok ? 'y' : 'n'); li.append(icon(ok ? 'check' : 'x', 'sm')); add(li, 'span', '', t); }); }
    if (d.past) add(more, 'p', 'dSmall', `מה קרה בעבר לעסקאות כאלה: ${d.past.win}% הצליחו, ${usd(d.past.avg)} לעסקה${d.past.paid ? ' אחרי עמלה' : state.sym.kind === 'stock' ? ' בלי עמלה' : ' אחרי עמלה'} (${d.past.n.toLocaleString('en-US')} עסקאות, בסיכון של ${d.past.risk}$).`);
    add(more, 'p', 'dSmall', 'התשובה בודקת את התנאים והכללים שלך. היא לא מבטיחה רווח, וההחלטה שלך.');
  }
  if (el.offsetHeight !== was) fitChart();
}
$('decision').onclick = () => { if (isPhone() && document.body.dataset.tab === 'chart') setTab(dipAnswer(state.sym.key) ? 'today' : 'ana'); };
setInterval(() => { if (!document.hidden) { decideSoon(); refreshDip(); } }, 15000);
// ---------- the company's next report and the latest headlines (monitor/events.py -> monitor/events.json) ----------
const EV = { d: null }, SOON = 14;   // d: null = not loaded yet. SOON, in days: from here on the next report gets a warning sign
const styleOf = a => a.style || (/טווח ארוך/.test(a.headline) ? 'long' : /מסחר יומי/.test(a.headline) ? 'day' : 'swing');
const daysToReport = e => { if (!e || !e.next) return null; const d = Math.round((session(e.next * 1000).day - session(realNow()).day) / 86400); return d >= 0 ? d : null; };
const reportText = e => { const d = daysToReport(e), t = new Date(session(e.next * 1000).day * 1000); return `${t.getUTCDate()}.${t.getUTCMonth() + 1}${e.sure ? '' : ' (משוער)'}, ${d === 0 ? 'היום' : d === 1 ? 'מחר' : `בעוד ${d} ימים`}`; };
const soonText = e => { const d = daysToReport(e); return d != null && d <= SOON ? `דוח כספי ב-${reportText(e)}. המניה יכולה לקפוץ אחריו מעבר לסטופ.` : ''; };
const newsOf = e => (e && e.news || []).filter(n => /^https?:\/\//.test(n.url)), lookNews = e => newsOf(e).find(n => n.look);
function newsLink(p, n) { const a = add(p, 'a'); a.href = n.url; a.target = '_blank'; a.rel = 'noopener'; add(a, 'span', '', n.title).dir = 'ltr'; return a; }   // English titles, so left to right
const ago = s => {
  const m = Math.max(1, Math.round((realNow() / 1000 - s) / 60)), [n, one, two, many] = m < 60 ? [m, 'דקה', '2 דקות', 'דקות'] : m < 1440 ? [Math.round(m / 60), 'שעה', 'שעתיים', 'שעות'] : [Math.round(m / 1440), 'יום', 'יומיים', 'ימים'];
  return 'לפני ' + (n === 1 ? one : n === 2 ? two : `${n} ${many}`);
};
function newsList(el, key, coin) {   // the same lines in the analysis and in today's trade
  const e = EV.d && EV.d[key], d = daysToReport(e), url = 'https://finance.yahoo.com/quote/' + encodeURIComponent(coin ? key + '-USD' : key.replace('.', '-'));
  if (!e) return false;
  const p = add(el, 'p', 'rep'); if (d != null && d <= SOON) p.append(icon('alert', 'sm'));
  if (coin) p.append('למטבע אין דוחות כספיים.'); else if (e.fund) p.append('זו קרן, ואין לה דוח כספי משלה.');
  else if (d != null) { p.append('הדוח הכספי הבא: '); add(p, 'b', '', reportText(e)); } else { p.append('לא מצאתי את תאריך הדוח הבא. '); const a = add(p, 'a', '', 'בדוק ב-Yahoo'); a.href = url; a.target = '_blank'; a.rel = 'noopener'; }
  const N = newsOf(e), ul = add(el, 'ul', 'news');
  N.forEach(n => {
    const m = add(newsLink(add(ul, 'li'), n), 'small'); if (n.look) m.append(icon('alert', 'sm')); m.append([n.tag, n.src && `\u2066${n.src}\u2069`, ago(n.t)].filter(Boolean).join(' · '));   // the marks keep names like "24/7 Wall St." in order
  });
  if (!N.length) add(ul, 'li', 'hint', 'אין כותרות מהשבוע האחרון.');
  add(el, 'p', 'hint', `הכותרות נבדקו ${ago(e.news_at || e.dates_at || 0)}. הסימון הוא לפי מילים בכותרת, אז פתח וקרא.`);
  return true;
}
let evSig = '';
function renderEvents() {
  const el = $('events'), y = state.sym; if (!y) return;
  const sig = y.key + JSON.stringify(EV.d && EV.d[y.key]) + Math.floor(realNow() / 300000); if (sig === evSig) return;
  evSig = sig; el.textContent = ''; add(el, 'h3', '', 'דוחות וחדשות'); el.hidden = !newsList(el, y.key, y.kind === 'crypto');
}

// ---------- today's trade: the tested dip rule, found and followed by the server (monitor/dips.py -> monitor/dip.json) ----------
const DIP = { at: 0, d: null };
async function refreshDip(force) {
  if (!force && (document.hidden || Date.now() - DIP.at < 120000)) return;
  DIP.at = Date.now();
  const [d, rules, journal, ev] = await Promise.all([repoJson('monitor/dip.json'), TRACK.rules || repoJson('rules.json'), TRACK.journal || repoJson('monitor/journal.json'), repoJson('monitor/events.json')]);
  EV.d = ev || EV.d || {};
  const lines = JSON.stringify(DIP.d && DIP.d.trades) !== JSON.stringify(d && d.trades);
  if (d) DIP.d = d;
  if (d && lines) drawAnalysis();
  renderEvents();
  TRACK.rules = TRACK.rules || rules; TRACK.journal = TRACK.journal || journal;
  renderToday(); decideSoon();
}
function dipDay(t) {   // the day of an order or a sale, in Israel time. Stocks: from the opening bell. Coins: their day starts at night
  const at = t.kind === 'stock' ? session(Date.parse(t.on + 'T17:00:00Z')).open * 1000 : Date.parse(t.on + 'T00:00:00Z');
  const f = o => new Intl.DateTimeFormat('he-IL', { timeZone: 'Asia/Jerusalem', hourCycle: 'h23', ...o }).format(at);
  return { at, txt: `${f({ weekday: 'long' })} ${f({ day: 'numeric', month: 'numeric' })}, מ-${f({ hour: '2-digit', minute: '2-digit' })}` };
}
function dipCard(t) {   // one order or open trade of the rule: the answer, and the steps
  const coin = t.kind === 'crypto', dist = (t.entry - t.stop) * t.qty, nums = [[t.status === 'order' ? 'לימיט' : 'קנייה', fmt(t.entry)], ['סטופ', fmt(t.stop)], ['כמות', String(t.qty)]];
  const soon = soonText(EV.d && EV.d[t.symbol]), warn = soon && [soon];   // only a warning: in the test these trades did not do worse
  if (t.status === 'order') {
    const day = dipDay({ ...t, on: t.day }), pause = TRACK.journal && myPause(TRACK.journal, TRACK.rules, lsJson('notTaken', []), lsJson('fills', {}));
    if (pause) return { c: 'no', t: 'לא להיכנס', why: `יש עסקה לפי הכלל, אבל ${pause}.`, next: 'חכה לסוף ההפסקה.', nums };
    return { c: 'go', t: soon ? 'יש עסקה, אבל יש דוח קרוב' : 'יש עסקה: קנייה בלימיט', warn, short: `לימיט ${fmt(t.entry)} · סטופ ${fmt(t.stop)} · רק ב-${day.txt.split(',')[0].split(' ').pop()}`, why: `ירידה חדה במגמה חזקה. הפקודה רק ל${day.txt}.`, next: 'עקוב אחרי הצעדים בלשונית "עסקת היום".',
      nums: [...nums, ['סכום', '$' + Math.round(t.entry * t.qty)], ['הפסד בסטופ', usd(-dist)], ['מוכרים', 'תקבל הודעה']],
      steps: [coin ? 'מוותרים אם יש חדשות על פריצה למטבע או מחיקה מבורסה.' : 'מוותרים אם לא נשארו לך 2 פעולות בלי עמלה החודש, או אם הכותרות כאן למטה מדברות על הונאה או רכישה.',
        `שים פקודת קנייה בלימיט ${fmt(t.entry)}, רק ליום הזה.`, `שים סטופ ${fmt(t.stop)} ${coin ? 'יחד עם הקנייה' : 'מיד אחרי שנקנתה'}.`, 'לא נקנתה באותו יום? מבטלים ולא רודפים.'] };
  }
  if (t.sell) {
    const day = dipDay({ ...t, on: t.sell });
    return { c: 'wait', t: Date.now() < day.at ? 'למכור בפתיחה' : 'למכור עכשיו', why: `לפי הכלל מוכרים ביום ${day.txt.replace(/^יום /, '')}.`, next: 'מוכרים את הכול. עד אז הסטופ נשאר.', nums };
  }
  return { c: 'wait', t: 'להחזיק', warn, why: `אם קנית ב-${fmt(t.entry)}: הסטופ ${fmt(t.stop)} נשאר פעיל.`, next: 'לא עושים כלום. תקבל הודעה בטלגרם כשצריך למכור.', nums };
}
const dipTrade = key => DIP.d && (DIP.d.trades || []).find(x => x.symbol === key);
const dipAnswer = key => { const t = dipTrade(key); return t ? { ...dipCard(t), label: `${key}: עסקת היום` } : null; };
function renderToday() {
  const el = $('today'), d = DIP.d, T = TRACK.rules && TRACK.rules.tested && TRACK.rules.tested.dip, tr = d && d.trades || [];
  const wasOpen = el.querySelector('details') && el.querySelector('details').open; el.textContent = '';
  document.body.classList.toggle('has-today', tr.length > 0);
  const card = (x, label) => { const c = add(el, 'div', 'decision ' + x.c); answerHead(c, x, label); return c; };
  if (!d) { card(DIP.at ? { c: 'na', t: 'אין תשובה כרגע', why: 'לא הצלחתי לבדוק אם יש עסקה היום. האתר ינסה שוב לבד.' } : { c: 'na', t: 'בודק…' }, 'עסקת היום'); return; }
  tr.forEach(t => {
    const x = dipCard(t), c = card(x, `${t.symbol} · ${t.name}\u200e`);   // the mark keeps the dot of "Inc." in its place
    warnLines(c, x.warn); numGrid(c, x.nums);
    if (x.steps) stepList(c, x.steps); else { const n = add(c, 'p', 'dNext'); add(n, 'b', '', 'מה עושים: '); n.append(x.next); }
    if (t.status === 'order' && !newsList(c, t.symbol, t.kind === 'crypto')) add(c, 'p', 'rep', 'לא הצלחתי לבדוק דוחות וכותרות. בדוק אותם לפני הקנייה.');
    const row = add(c, 'div', 'row'), b = add(row, 'button', 'ghost sm', 'פתח גרף'); b.type = 'button'; b.onclick = () => { load(t.symbol); setTab('chart'); };
    if (t.kind === 'stock' && t.status === 'order') { const a = add(row, 'a', 'btn ghost sm', 'חדשות ודוחות'); a.href = 'https://finance.yahoo.com/quote/' + encodeURIComponent(t.symbol.replace('.', '-')); a.target = '_blank'; a.rel = 'noopener'; }
  });
  const S = d.sp500 || {}, skip = [...(d.stock && d.stock.skipped || []), ...(d.crypto && d.crypto.skipped || [])][0], n2 = v => Number(v).toFixed(0);
  if (!tr.length) card({ c: 'na', t: 'אין עסקה היום', why: skip ? `היה סימן ב-${skip.symbol}, אבל ${skip.why}.`
    : S.ok === false ? (S.close <= S.average ? `השוק חלש: קרן S&P 500 ב-${n2(S.close)}, מתחת לממוצע של 200 ימים (${n2(S.average)}). עד שתחזור מעליו, לא קונים מניות.` : 'ממוצע 200 הימים של S&P 500 יורד. עד שיעלה, לא קונים מניות.')
    : 'אין היום מניה או מטבע חזקים שירדו חזק ביומיים-שלושה האחרונים.' }, 'עסקת היום');
  const more = add(el, 'details', 'tdMore'); more.open = isPhone() || !!wasOpen; add(more, 'summary', '', 'איך זה עובד ומה הסיכוי');
  if (T && T.stock) {
    numGrid(more, [['הצליחו בבדיקה', T.stock[1] + '%'], ['ממוצע לעסקה', usd(T.stock[2])], ['עסקאות', String(T.stock[0])]]);
    add(more, 'p', 'dSmall', `המספרים למניות מאז 2005, בסיכון של $${TRACK.rules.tested_risk_usd || 20} ובלי עמלה. עם עמלה של $3 הממוצע הוא ${usd(T.stock[3])}.${T.crypto ? ` במטבעות: ${T.crypto[1]}%, ${usd(T.crypto[2])} (${T.crypto[0]} עסקאות).` : ''} זו בדיקה של העבר, לא הבטחה.`);
  }
  add(more, 'p', '', 'הכלל קונה מניה או מטבע חזקים מאוד אחרי ירידה חדה של יומיים-שלושה, ומוכר כשהמחיר קופץ בחזרה. זה קורה בערך פעם בחודש, וכשזה קורה תקבל הודעה בטלגרם.');
  const watch = [...(d.stock && d.stock.watch || []), ...(d.crypto && d.crypto.watch || [])];
  if (watch.length) {
    add(more, 'h3', '', 'חזקים עכשיו, מחכים לירידה'); const w = add(more, 'div', 'watchRow');
    watch.slice(0, 6).forEach(x => { const b = add(w, 'button', 'ghost sm', x.symbol), look = lookNews(EV.d && EV.d[x.symbol]); b.type = 'button'; b.title = `${x.above}% מעל ממוצע 200 הימים` + (look ? `. יש כותרת על ${look.tag}` : ''); if (look) { b.append(icon('alert', 'sm')); b.setAttribute('aria-label', `${x.symbol}, ${b.title}`); } b.onclick = () => { load(x.symbol); setTab('chart'); }; });
    // why a symbol has the sign: the topic, and the headline itself as a link
    warnLines(more, watch.slice(0, 6).map(x => ({ x, n: lookNews(EV.d && EV.d[x.symbol]) })).filter(q => q.n).map(({ x, n }) => ({ t: `${x.symbol}: ${n.tag}. כדאי לקרוא לפני שקונים.`, n })));
  }
  const dd = x => x.split('-').reverse().slice(0, 2).map(Number).join('.');
  if (d.stock && d.stock.day) add(more, 'p', 'dSmall', `נבדקו ${d.stock.checked} מניות (הנר של ${dd(d.stock.day)})` + (d.crypto && d.crypto.day ? ` ו-${d.crypto.checked} מטבעות (הנר של ${dd(d.crypto.day)}).` : '.'));
}
function askMsg(t, cls) { const el = $('askStatus'); el.hidden = !t; el.className = 'askStatus ' + (cls || ''); el.textContent = t || ''; }
let askPoll = null;
function watchPending() {
  clearInterval(askPoll);
  const p = state.sym && store.get('ask_' + state.sym.key, null);
  const btn = $('askBtn');
  if (!p) { btn.disabled = false; askMsg(''); return; }
  const age = (Date.now() - p.at) / 60000;
  if (age > 25) { localStorage.removeItem('ask_' + state.sym.key); btn.disabled = false; askMsg('לא התקבל ניתוח חדש תוך 25 דקות. אפשר לנסות שוב.', 'err'); return; }
  btn.disabled = true;
  askMsg(`Claude מנתח את ${state.sym.key} ברקע (${p.depth === 'full' ? 'מלא' : 'מהיר'})… בדרך כלל ${p.depth === 'full' ? '5 עד 10' : '3 עד 5'} דקות (עברו ${Math.floor(age)}). אפשר לסגור את האתר.`);
  const key = state.sym.key, gen = state.gen;
  askPoll = setInterval(async () => {
    if (gen !== state.gen) return clearInterval(askPoll);
    try {
      const r = await fetch(`analysis/${encodeURIComponent(key)}.json?v=${Date.now()}`);
      if (r.ok) { const a = await r.json(); if (Date.parse(a.updated) > p.at - 60000) {
        clearInterval(askPoll); localStorage.removeItem('ask_' + key); $('askBtn').disabled = false;
        askMsg('הניתוח החדש מוכן ומוצג על הגרף.', 'ok'); loadIndex(); loadAnalysis(key, state.gen); return; } }
    } catch {}
    watchPending();
  }, 30000);
}
$('askBtn').onclick = async () => {
  if (!state.sym) return;
  if (!store.get('ghToken', '')) { askMsg('צריך להגדיר פעם אחת טוקן גיטהאב: לחץ על כפתור ההגדרות (גלגל השיניים למעלה) והדבק אותו.', 'err'); return; }
  const key = state.sym.key, style = $('askStyle').value, depth = $('askDepth').value; store.set('askDepth', depth);
  $('askBtn').disabled = true; askMsg('שולח את הבקשה…');
  const why = await runWorkflow('analyze-now.yml', { symbol: key, style, depth });
  if (!why) { store.set('ask_' + key, { at: Date.now(), style, depth }); watchPending(); return; }
  askMsg('הבקשה לא נשלחה: ' + why, 'err'); $('askBtn').disabled = false;
};

// ---------- phone: bottom tabs (chart / analysis / plan) ----------
const phoneMQ = matchMedia('(max-width: 900px)');
function isPhone() { return phoneMQ.matches; }
function setTab(t) {
  document.body.dataset.tab = t; store.set('tab', t); searchMode(false);
  document.querySelectorAll('[data-tab-btn]').forEach(b => b.setAttribute('aria-selected', b.dataset.tabBtn === t ? 'true' : 'false'));
  if (isPhone()) window.scrollTo(0, 0);
  fitChart();
}
document.querySelectorAll('[data-tab-btn]').forEach(b => b.onclick = () => setTab(b.dataset.tabBtn));
// on the phone the chart fills the screen down to the tabs, so nothing needs scrolling
function fitChart() {
  const el = $('chart');
  if (!isPhone() || document.body.dataset.tab !== 'chart') { el.style.height = ''; return; }
  const top = el.getBoundingClientRect().top + window.scrollY;
  const tabs = document.querySelector('.tabs'), th = tabs ? tabs.getBoundingClientRect().height : 0;
  el.style.height = Math.max(260, Math.round(window.innerHeight - top - th - 14)) + 'px';
}
window.addEventListener('resize', fitChart);
try { phoneMQ.addEventListener('change', () => { fitChart(); drawAnalysis(); renderToday(); }); } catch {}
try { document.fonts.ready.then(fitChart); } catch {}
// plan tab: show a hint when there is no plan
function syncPlanState() {
  const has = !$('ana').hidden && !$('plan').hidden;
  $('planEmpty').hidden = has;
}
new MutationObserver(syncPlanState).observe($('ana'), { attributes: true, attributeFilter: ['hidden'] });
new MutationObserver(syncPlanState).observe($('plan'), { attributes: true, attributeFilter: ['hidden'] });
syncPlanState();
setTab(['chart', 'ana', 'plan', 'today'].includes(store.get('tab', 'chart')) ? store.get('tab', 'chart') : 'chart');

try { $('askDepth').value = store.get('askDepth', 'quick'); } catch {}
renderToggles();
renderToday(); refreshDip(true); retryRules();
loadIndex();
load(decodeURIComponent(location.hash.slice(1)) || store.get('last', 'BTC'));
setInterval(() => { if (state.sym && !document.hidden) { loadIndex(); loadAnalysis(state.sym.key, state.gen); } }, 5 * 60 * 1000);
})();
