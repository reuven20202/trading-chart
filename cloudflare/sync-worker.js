// Cloudflare Worker "trading-chart-sync": keeps one encrypted copy of the site's settings and trades, so the
// phone and the computer show the same data. The browser encrypts before sending (see sync.js); this Worker and
// the D1 database only ever hold unreadable text. The row id is derived from the user's secret sync code.
// Binding: DB = D1 database "trading-chart-sync", table: s(id TEXT PRIMARY KEY, v INTEGER, data TEXT, at INTEGER)
const ORIGIN = "https://reuven20202.github.io";
const MAX = 400000, MAX_ROWS = 20;
const head = { "Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Methods": "GET,PUT,OPTIONS", "Access-Control-Allow-Headers": "content-type", "Access-Control-Max-Age": "86400", "Cache-Control": "no-store", "Content-Type": "application/json" };
const out = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: head });
export default {
  async fetch(req, env) {
    if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: head });
    const url = new URL(req.url), m = url.pathname.match(/^\/s\/([0-9a-f]{64})$/);
    if (!m) return out({ error: "not found" }, 404);
    const id = m[1], cur = () => env.DB.prepare("SELECT v, data FROM s WHERE id=?").bind(id).first();
    if (req.method === "GET") {
      const r = await cur(); if (!r) return out({ v: 0 });
      return out(String(r.v) === url.searchParams.get("v") ? { v: r.v } : r);
    }
    if (req.method === "PUT") {
      const t = await req.text(); if (t.length > MAX) return out({ error: "too big" }, 413);
      let b; try { b = JSON.parse(t); } catch { return out({ error: "bad" }, 400); }
      if (typeof b.data !== "string" || !/^[A-Za-z0-9+/=.]+$/.test(b.data) || !Number.isInteger(b.base) || b.base < 0) return out({ error: "bad" }, 400);
      const q = b.base === 0
        ? env.DB.prepare("INSERT INTO s(id,v,data,at) SELECT ?1,1,?2,?3 WHERE (SELECT COUNT(*) FROM s) < ?4 ON CONFLICT(id) DO NOTHING").bind(id, b.data, Date.now(), MAX_ROWS)
        : env.DB.prepare("UPDATE s SET v=v+1, data=?2, at=?3 WHERE id=?1 AND v=?4").bind(id, b.data, Date.now(), b.base);
      const r = await q.run();
      return r.meta.changes ? out({ v: b.base + 1 }) : out({ error: "conflict" }, 409);   // someone wrote first: read, merge, try again
    }
    return out({ error: "method" }, 405);
  },
};
