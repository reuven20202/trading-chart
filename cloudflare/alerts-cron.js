// Cloudflare Worker "trading-chart-alerts": decides when to start the "Trade alerts" GitHub workflow.
//   * every quarter hour: always (entries depend on a candle that closed)
//   * every other minute: only if an open buy plan has just reached its stop, its next target, or a price that is good to enter again,
//     or if one of the price alerts he set on the site was reached
// So these messages come within a minute or two, without running the workflow all day for nothing.
// The Worker only looks at prices. monitor/monitor.py makes every decision, sends the messages and handles Shabbat.
// Runs never overlap and read the newest state, so an extra start cannot send the same alert twice.
//
// Needs two secrets on the Worker:
//   GH_TOKEN    a GitHub fine-grained token for reuven20202/trading-chart with "Actions: Read and write" (the same kind of token the site's
//               "נתח עכשיו" button uses)
//   ALERTS_KEY  a private P-256 key (JWK) that opens his price alerts. Its public half is WORKER in monitor/set_alerts.py, so a new key goes to
//               both places. Without it the price alerts are only checked every quarter of an hour
// Cron trigger: * * * * *

const REPO = "reuven20202/trading-chart";
const UA = "trading-chart-alerts-cron";

async function startAlerts(env, why) {
  if (!env.GH_TOKEN) {
    console.log("GH_TOKEN secret is missing: add it in the Worker's Settings > Variables and Secrets");
    return;
  }
  const r = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/monitor.yml/dispatches`, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + env.GH_TOKEN,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": UA,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: "main" }),
  });
  console.log(why, "| GitHub answered", r.status, r.status === 204 ? "(alerts run started)" : await r.text());
}

async function getJson(url, headers = {}) {
  const r = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
  if (!r.ok) throw new Error(`HTTP ${r.status} from ${new URL(url).hostname}`);
  return r.json();
}

// price, and the high and low of the last 3 minutes, so a quick touch between two checks is not missed. null = market closed
async function lastMinutes(c) {
  if (c.kind === "crypto") {
    const k = await getJson(`https://data-api.binance.vision/api/v3/klines?symbol=${c.key}USDT&interval=1m&limit=3`);
    return { price: +k[k.length - 1][4], hi: Math.max(...k.map(x => +x[2])), lo: Math.min(...k.map(x => +x[3])) };
  }
  const j = await getJson(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(c.symbol)}?interval=1m&range=1d`, { "User-Agent": "Mozilla/5.0" });
  const d = j.chart.result[0], now = Date.now() / 1000, reg = d.meta.currentTradingPeriod.regular;
  if (now < reg.start || now > reg.end + 60) return null;
  const q = d.indicators.quote[0], price = d.meta.regularMarketPrice, ok = x => x != null;
  const from = (d.timestamp || []).findIndex(t => t >= now - 180);
  return { price, hi: Math.max(price, ...(from < 0 ? [] : q.high.slice(from).filter(ok))), lo: Math.min(price, ...(from < 0 ? [] : q.low.slice(from).filter(ok))) };
}

// why this plan needs a check right now, or "" if nothing happened
export function reason(st, m) {
  const c = st.sc, stop = st.moved_stop || c.stop;
  // after target 1 the stop moves to the entry price: only prices from then on count, as in monitor.py
  const lo = st.stop_from && Date.now() / 1000 - st.stop_from < 240 ? m.price : m.lo;
  if (stop && lo <= stop) return `stop ${stop}`;
  const t = c.targets.find(t => t > st.trig_price && !st.hit.includes(t) && m.hi >= t);
  if (t) return `target ${t}`;
  if (st.stale && st.limit && m.price <= st.limit) return `back in the entry zone (${st.limit})`;
  return "";
}

const repoJson = p => getJson(`https://raw.githubusercontent.com/${REPO}/main/${p}?v=${Date.now()}`, { "User-Agent": UA });

// his price alerts. The repository is public, so monitor/set_alerts.py closed the list for this Worker (lock): ECDH with a one-time key, then AES-GCM
export async function priceAlerts(file, secret) {
  const EC = { name: "ECDH", namedCurve: "P-256" }, bytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
  const [from, iv, box] = file.worker.split(".").map(bytes);
  const mine = await crypto.subtle.importKey("jwk", JSON.parse(secret), EC, false, ["deriveKey"]), theirs = await crypto.subtle.importKey("raw", from, EC, false, []);
  const key = await crypto.subtle.deriveKey({ name: "ECDH", public: theirs }, mine, { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
  return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, box)));
}

async function checkPrices(env) {
  const state = await repoJson("monitor/state.json"), prices = {}, notes = [];
  const watch = Object.values(state).filter(s => s && s.status === "triggered" && s.sc && s.sc.side === "bull").map(st => ({ c: st.sc, reached: m => reason(st, m) }));
  try {
    for (const a of await priceAlerts(await repoJson("monitor/alerts.json"), env.ALERTS_KEY)) if (!(state._rang || {})[a.id])
      watch.push({ c: { ...a, symbol: a.key.replace(".", "-") }, reached: m => (a.dir === "up" ? m.hi >= a.price : m.lo <= a.price) ? "price alert" : "" });
  } catch (e) { notes.push(`no price alerts: ${e.message}`); }   // the plans are checked anyway
  for (const { c, reached } of watch) {
    const k = c.key;
    try {
      if (!(k in prices)) prices[k] = await lastMinutes(c);
      if (!prices[k]) { notes.push(`${k} market closed`); continue; }
      const why = reached(prices[k]);
      if (why) return startAlerts(env, `${k} ${prices[k].price}: ${why}`);
      notes.push(`${k} ${prices[k].price} nothing new`);
    } catch (e) { prices[k] = null; notes.push(`${k} no price: ${e.message}`); }   // the quarter-hour run still covers it
  }
  console.log(`${watch.length} to watch.`, notes.join("; "));
}

export default {
  async scheduled(event, env, ctx) {
    const quarter = new Date(event.scheduledTime).getUTCMinutes() % 15 === 0;
    ctx.waitUntil(quarter ? startAlerts(env, "quarter hour") : checkPrices(env));
  },
  // The Worker's web address does nothing, so nobody can start runs from outside.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
