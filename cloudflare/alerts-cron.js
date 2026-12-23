// Cloudflare Worker "trading-chart-alerts": decides when to start the "Trade alerts" GitHub workflow.
//   * every quarter hour: always (entries depend on a candle that closed)
//   * every other minute: only if an open buy plan has just reached its stop, its next target, or a price that is good to enter again
// So exit messages come within a minute or two, without running the workflow all day for nothing.
// The Worker only looks at prices. monitor/monitor.py makes every decision, sends the messages and handles Shabbat.
// Runs never overlap and read the newest state, so an extra start cannot send the same alert twice.
//
// Needs one secret on the Worker: GH_TOKEN, a GitHub fine-grained token for reuven20202/trading-chart
// with "Actions: Read and write" (the same kind of token the site's "נתח עכשיו" button uses).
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

async function checkOpenPlans(env) {
  const state = await getJson(`https://raw.githubusercontent.com/${REPO}/main/monitor/state.json?v=${Date.now()}`, { "User-Agent": UA });
  const open = Object.values(state).filter(s => s && s.status === "triggered" && s.sc && s.sc.side === "bull");
  const prices = {}, notes = [];
  for (const st of open) {
    const k = st.sc.key;
    try {
      if (!(k in prices)) prices[k] = await lastMinutes(st.sc);
      if (!prices[k]) { notes.push(`${k} market closed`); continue; }
      const why = reason(st, prices[k]);
      if (why) return startAlerts(env, `${k} ${prices[k].price}: ${why}`);
      notes.push(`${k} ${prices[k].price} nothing new`);
    } catch (e) { prices[k] = null; notes.push(`${k} no price: ${e.message}`); }   // the quarter-hour run still covers it
  }
  console.log(open.length ? notes.join("; ") : "no open plans");
}

export default {
  async scheduled(event, env, ctx) {
    const quarter = new Date(event.scheduledTime).getUTCMinutes() % 15 === 0;
    ctx.waitUntil(quarter ? startAlerts(env, "quarter hour") : checkOpenPlans(env));
  },
  // The Worker's web address does nothing, so nobody can start runs from outside.
  async fetch() {
    return new Response("Not found", { status: 404 });
  },
};
