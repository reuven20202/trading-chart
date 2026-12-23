#!/usr/bin/env python3
"""
strong-dip-finder: a sharp short dip in a strong uptrend, on finished daily candles.

  python3 dip.py scan                        # S&P 500 + coins: is there a setup for the next session?
  python3 dip.py scan --only coins           # or: --only stocks, --symbols MU,BTC
  python3 dip.py check MU                    # one symbol: which conditions pass, and this rule's own history on it
  python3 dip.py exit MU --bought 2026-12-14 --entry 412.5 [--stop 371]     # an open trade: hold or sell?

THE RULE (tested as is, see references/evidence.md; don't tune it per symbol)
  1. stocks only: the S&P 500 (SPY) closed above its 200-day average, and that average is higher than 20 sessions ago
  2. the symbol closed more than 30% above its own 200-day average, and that average is rising too
  3. RSI(2) closed under 10
  4. buy only in the next session, with a limit order 1 x ATR(14) under that close
  5. stop: 2.5 x ATR under the buy price
  6. sell at the first open after a close above the 5-day average, or after 10 sessions
Data: Yahoo Finance daily bars (free, no key). Standard library only. It never places an order.
"""
import argparse, datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

NY, IL = ZoneInfo("America/New_York"), ZoneInfo("Asia/Jerusalem")
HERE = os.path.dirname(os.path.abspath(__file__))
COINS = "BTC ETH SOL XRP BNB DOGE ADA LTC LINK AVAX DOT TRX BCH XLM".split()
STRONG, RSI_MAX, LIMIT_ATR, STOP_ATR, MAX_DAYS = 0.30, 10, 1.0, 2.5, 10
COST = {"stock": 0.0005, "coin": 0.0013}  # a side: slippage; coins also pay the 0.1% exchange fee
HOLIDAYS = set("""2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25
2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24
2028-01-17 2028-02-21 2028-04-14 2028-05-29 2028-06-19 2028-07-04 2028-09-04 2028-11-23 2028-12-25""".split())


# ---------- data ----------
def get(url, tries=4):
    err = None
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            err = e
            if e.code == 404: break
            time.sleep(2 + 3 * k)
        except Exception as e:
            err = e; time.sleep(1 + k)
    raise RuntimeError(str(err))


def bars(sym, days=420, now=None):
    """Finished daily bars, split and dividend adjusted to today's price. A session still in progress is left out.
    Yahoo often publishes a finished day's candle late (a row with an empty close, sometimes for a whole day). Those days are
    listed in "missing"; fill() rebuilds them from hourly candles, because a dip rule without the last candle is wrong."""
    coin = sym in COINS or sym.endswith("-USD")
    y = (sym if sym.endswith("-USD") else sym + "-USD") if coin else (sym.replace(".", "-") if len(sym.rpartition(".")[2]) == 1 else sym)
    now = now or dt.datetime.now(dt.timezone.utc)
    p1 = int((now - dt.timedelta(days=days)).timestamp())
    u = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(y) + f"?interval=1d&period1={p1}&period2={int(now.timestamp()) + 86400}"
    r = get(u)["chart"]["result"][0]
    m, q = r["meta"], r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    tz = dt.timezone.utc if coin else NY
    out, seen, missing = [], set(), []
    for i, t in enumerate(r.get("timestamp") or []):
        d = dt.datetime.fromtimestamp(t, tz).date()
        o, h, l, c, a = q["open"][i], q["high"][i], q["low"][i], q["close"][i], adj[i]
        if None in (o, h, l, c) or a is None: missing.append(d); continue
        if d in seen: out = [x for x in out if x[0] != d]
        seen.add(d); f = a / c if c else 1
        out.append((d, o * f, h * f, l * f, c * f))
    today = now.astimezone(tz).date(); reg = (m.get("currentTradingPeriod") or {}).get("regular") or {}
    if coin: done = lambda d: d < today
    else:
        e = reg.get("end") or 0; day = dt.datetime.fromtimestamp(e, NY).date() if e else today
        done = lambda d: d < day or (d == day and now.timestamp() >= e + 60)
        if e and done(day) and day not in seen and day not in missing and day.weekday() < 5 and str(day) not in HOLIDAYS: missing.append(day)
    out = [x for x in out if done(x[0])]
    recent = out[-12][0] if len(out) > 12 else dt.date(1970, 1, 1)
    return {"sym": sym[:-4] if sym.endswith("-USD") else sym, "yahoo": y, "kind": "coin" if coin else "stock", "name": m.get("longName") or m.get("shortName") or sym,
            "b": out, "missing": sorted(d for d in set(missing) if done(d) and d > recent and d not in {x[0] for x in out}), "rebuilt": [], "regular": reg}


def fill(D):
    """Rebuild missing daily candles from hourly ones (regular hours; for coins, the UTC day)."""
    if not D["missing"]: return D
    r = get("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(D["yahoo"]) + "?interval=60m&range=1mo")["chart"]["result"][0]
    q, tz, g = r["indicators"]["quote"][0], dt.timezone.utc if D["kind"] == "coin" else NY, {}
    for i, t in enumerate(r.get("timestamp") or []):
        x = (q["open"][i], q["high"][i], q["low"][i], q["close"][i])
        if None not in x: g.setdefault(dt.datetime.fromtimestamp(t, tz).date(), []).append(x)
    for d in D["missing"]:
        if len(g.get(d, [])) >= (20 if D["kind"] == "coin" else 3):
            D["b"].append((d, g[d][0][0], max(x[1] for x in g[d]), min(x[2] for x in g[d]), g[d][-1][3])); D["rebuilt"].append(str(d))
    D["b"].sort(key=lambda x: x[0]); D["missing"] = [d for d in D["missing"] if str(d) not in D["rebuilt"]]
    return D


# ---------- indicators ----------
def sma(x, n):
    out, s = [None] * len(x), 0.0
    for i, v in enumerate(x):
        s += v - (x[i - n] if i >= n else 0)
        if i >= n - 1: out[i] = s / n
    return out


def wilder(x, n):
    out, v = [], None
    for z in x:
        v = z if v is None else v + (z - v) / n
        out.append(v)
    return out


def prepare(D):
    b = D["b"]; c = [x[4] for x in b]
    ch = [0.0] + [c[i] - c[i - 1] for i in range(1, len(c))]
    u, v = wilder([max(z, 0) for z in ch], 2), wilder([max(-z, 0) for z in ch], 2)
    D["rsi2"] = [(50.0 if a == 0 else 100.0) if d == 0 else 100 - 100 / (1 + a / d) for a, d in zip(u, v)]
    D["atr"] = wilder([max(b[i][2] - b[i][3], abs(b[i][2] - c[i - 1]), abs(b[i][3] - c[i - 1])) if i else b[i][2] - b[i][3] for i in range(len(b))], 14)
    D["m5"], D["m200"], D["c"] = sma(c, 5), sma(c, 200), c
    return D


def rising(D, i): return i >= 219 and D["m200"][i] is not None and D["m200"][i - 20] is not None and D["m200"][i] > D["m200"][i - 20]
def uptrend(D, i): return rising(D, i) and D["c"][i] > D["m200"][i]
def strength(D, i): return D["c"][i] / D["m200"][i] - 1 if D["m200"][i] else None


def conditions(D, i, market_ok):
    s = strength(D, i)
    c = {"over_30pct_above_200day": s is not None and s > STRONG, "200day_rising": rising(D, i), "rsi2_under_10": D["rsi2"][i] < RSI_MAX}
    if D["kind"] == "stock": c = {"sp500_uptrend": bool(market_ok), **c}
    return c


def plan(D, i, a):
    c, atr = D["c"][i], D["atr"][i]
    lim = c - LIMIT_ATR * atr; stop = lim - STOP_ATR * atr; dist = STOP_ATR * atr / lim
    fee = 0.0 if D["kind"] == "coin" or a.free_left >= 2 else 3.0
    usd = min(a.account, max(0.0, (a.risk - fee)) / (dist + (0.0026 if D["kind"] == "coin" else 0)))
    r = lambda p: round(p, 2 if p >= 1 else 5)
    return {"limit_buy": r(lim), "stop": r(stop), "stop_pct": round(dist * 100, 1), "five_day_avg_now": r(D["m5"][i]), "position_usd": round(usd), "units": round(usd / lim, 4 if lim > 50 else 2), "whole_shares": int(usd / lim) if D["kind"] == "stock" else None,
            "loss_at_stop_usd": round(usd * dist + fee, 2), "commission_usd": fee}


# ---------- the rule on past data ----------
def history(D, market=None, no_friday=True):
    """Every past trade of the rule on this symbol. market = set of dates on which the S&P 500 was in an uptrend."""
    b, c, out, busy, stock = D["b"], D["c"], [], -1, D["kind"] == "stock"
    n, cost, nf = len(b), COST[D["kind"]], no_friday and D["kind"] == "stock"
    for i in range(219, n - 1):
        if i <= busy or not uptrend(D, i) or strength(D, i) <= STRONG or D["rsi2"][i] >= RSI_MAX: continue
        if stock and market is not None and b[i][0] not in market: continue
        k, atr = i + 1, D["atr"][i]; lim = c[i] - LIMIT_ATR * atr
        if b[k][3] > lim or (nf and b[k][0].weekday() == 4): continue
        e = min(b[k][1], lim); stop = e - STOP_ATR * atr; px = why = None; sell = False
        for j in range(k, n):
            if sell and j > k and not (nf and b[j][0].weekday() == 4): px, why = b[j][1], "exit"; break
            if b[j][3] <= stop: px, why = (min(b[j][1], stop) if j > k else stop), "stop"; break
            if c[j] > D["m5"][j] or j - k + 1 >= MAX_DAYS: sell = True
        if px is None: break   # still open at the end of the data
        ret = px * (1 - cost) / (e * (1 + cost)) - 1; busy = j - 1 if why == "exit" else j
        out.append({"bought": str(b[k][0]), "sold": str(b[j][0]), "entry": round(e, 4), "exit": round(px, 4), "ret_pct": round(ret * 100, 2), "R": round(ret / (STOP_ATR * atr / e), 2), "how": why})
    return out


def summary(t, risk=20.0):
    if not t: return {"trades": 0}
    w = [x for x in t if x["ret_pct"] > 0]
    return {"trades": len(t), "success_pct": round(len(w) / len(t) * 100), "avg_usd_at_risk": round(sum(x["R"] for x in t) / len(t) * risk, 2), "too_few_to_mean_anything": len(t) < 30}


# ---------- calendar ----------
def next_session(after):
    d = after + dt.timedelta(days=1)
    while d.weekday() > 4 or str(d) in HOLIDAYS: d += dt.timedelta(days=1)
    return d


def order_day(D):
    last = D["b"][-1][0]
    return next_session(last) if D["kind"] == "stock" else last + dt.timedelta(days=1)


def session_note(S):
    r, now = S["regular"], time.time()
    if not r.get("end"): return "US session hours unknown"
    f = lambda t: dt.datetime.fromtimestamp(t, IL).strftime("%d.%m %H:%M")
    if now < r["start"]: return f"US market: opens {f(r['start'])}, closes {f(r['end'])} (Israel time). Orders go in before the open"
    if now < r["end"]: return f"US market: OPEN now, closes {f(r['end'])} (Israel time). The limit order belongs to this session, and the price may have been there already"
    return f"US market: closed {f(r['end'])} (Israel time)"


# ---------- commands ----------
def universe():
    rows = {}
    for line in open(os.path.join(HERE, "..", "data", "sp500.txt"), encoding="utf-8"):
        if line.strip() and line[0] != "#": s, _, n = line.strip().partition("|"); rows[s] = n
    return rows


def load(syms, days):
    def one(s):
        try:
            D = prepare(bars(s, days))
            # only a symbol that is already strong can become a setup, so only those are worth another request
            if D["missing"] and len(D["b"]) > 220 and (strength(D, len(D["b"]) - 1) or 0) > STRONG - 0.05: D = prepare(fill(D))
            return D
        except Exception as e: return {"sym": s, "error": str(e)[:80]}
    with ThreadPoolExecutor(10) as ex: return list(ex.map(one, syms))


def market(days):
    S = prepare(fill(bars("SPY", days))); i = len(S["b"]) - 1
    return S, {S["b"][k][0] for k in range(219, len(S["b"])) if uptrend(S, k)}, {
        "ok": uptrend(S, i), "last_close": round(S["c"][i], 2), "average_200": round(S["m200"][i], 2), "average_rising": rising(S, i), "date": str(S["b"][i][0]), "rebuilt_candles": S["rebuilt"], "missing_candles": [str(d) for d in S["missing"]]}


def cmd_scan(a):
    names = universe(); S, _, M = market(420); last = S["b"][-1][0]
    if a.symbols: want = [s.strip().upper() for s in a.symbols.split(",") if s.strip()]
    else: want = ([] if a.only == "coins" else list(names)) + ([] if a.only == "stocks" else COINS)
    res = load(want, 420); hits, watch, bad, stale = [], [], [], []
    for D in res:
        if "error" in D or len(D["b"]) < 221: bad.append(D["sym"]); continue
        i = len(D["b"]) - 1
        if D["kind"] == "stock" and D["b"][i][0] != last and (strength(D, i) or 0) > STRONG - 0.05: stale.append(D["sym"]); continue
        c = conditions(D, i, M["ok"]); row = {"symbol": D["sym"], "name": names.get(D["sym"], D["name"]), "kind": D["kind"], "close": round(D["c"][i], 4), "above_200day_pct": round((strength(D, i) or 0) * 100),
                                             "rsi2": round(D["rsi2"][i], 1), "data_day": str(D["b"][i][0]), "rebuilt_candles": D["rebuilt"], "in_tested_list": D["sym"] in names or D["sym"] in COINS}
        if all(c.values()):
            od = order_day(D); row.update(plan(D, i, a)); row["order_day"] = str(od); row["friday_skip"] = D["kind"] == "stock" and od.weekday() == 4; hits.append(row)
        elif c["over_30pct_above_200day"] and c["200day_rising"]: watch.append(row)
    hits.sort(key=lambda r: -r["above_200day_pct"]); watch.sort(key=lambda r: r["rsi2"])
    out = {"checked": len(res) - len(bad) - len(stale), "asked": len(want), "no_data": bad, "older_data": stale, "sp500": M, "setups": hits, "strong_but_no_dip_yet": watch[:8], "strong_total": len(watch) + len(hits),
           "us_session": session_note(S), "israel_time": dt.datetime.now(IL).strftime("%Y-%m-%d %H:%M"), "free_actions_left": a.free_left}
    if a.json: return print(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"Checked {out['checked']} of {len(want)} symbols, daily candles through {last} (stocks). S&P 500 uptrend: {'YES' if M['ok'] else 'NO: no stock buys'} (SPY {M['last_close']} vs 200-day {M['average_200']}, {'rising' if M['average_rising'] else 'not rising'})")
    print(out["us_session"])
    if M["rebuilt_candles"]: print("Yahoo has not published these daily candles yet, so they were rebuilt from hourly ones:", ", ".join(M["rebuilt_candles"]))
    if M["missing_candles"]: print("WARNING, still missing:", ", ".join(M["missing_candles"]), "- the result is a day old; say so")
    if bad: print("No data or under 11 months of it:", ", ".join(bad[:20]))
    if stale: print("Strong, but their last candle is missing, so not checked:", ", ".join(stale[:20]))
    print(f"\nSETUPS ({len(hits)}), strongest first; at most 3 open trades, 5 buys a month" if hits else "\nNO SETUP. The rule says: no new trade.")
    if hits and a.free_left < 2 and any(r["kind"] == "stock" for r in hits): print("No free actions left: with the $3 commission this rule's average on stocks is about zero, so waiting is better.")
    for r in hits:
        print(f"- {r['symbol']} ({r['name']}): close {r['close']}, {r['above_200day_pct']}% above 200-day, RSI2 {r['rsi2']} | LIMIT BUY {r['limit_buy']} on {r['order_day']} only | STOP {r['stop']} (-{r['stop_pct']}%) | 5-day avg now {r['five_day_avg_now']} | ${r['position_usd']} = {r['units']} units" + (f" (whole shares: {r['whole_shares']})" if r["kind"] == "stock" else "") + f", loss at stop ${r['loss_at_stop_usd']}"
              + (" | SKIP: the next session is a Friday" if r["friday_skip"] else "") + ("" if r["in_tested_list"] else " | not in the tested list"))
    if watch: print(f"\nStrong but no dip yet ({len(watch)}), lowest RSI2 first:", ", ".join(f"{r['symbol']} (RSI2 {r['rsi2']}, +{r['above_200day_pct']}%)" for r in watch[:8]))


def cmd_check(a):
    S, up, M = market(4000); D = prepare(fill(bars(a.symbol.upper(), 4000))); i = len(D["b"]) - 1
    if i < 221: sys.exit("not enough history for this symbol (needs about 11 months)")
    c = conditions(D, i, M["ok"]); t = history(D, up if D["kind"] == "stock" else None)
    out = {"symbol": D["sym"], "name": D["name"], "data_day": str(D["b"][i][0]), "close": round(D["c"][i], 4), "above_200day_pct": round(strength(D, i) * 100, 1), "rsi2": round(D["rsi2"][i], 1), "rebuilt_candles": D["rebuilt"], "conditions": c, "setup": all(c.values()),
           "tested_list": D["sym"] in universe() or D["sym"] in COINS, "history_from": str(D["b"][219][0]), "history": summary(t, a.risk), "last_trades": t[-6:]}
    if out["setup"]: out["plan"] = plan(D, i, a); out["plan"]["order_day"] = str(order_day(D))
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cmd_exit(a):
    D = prepare(fill(bars(a.symbol.upper(), 500))); b = D["b"]; day = dt.date.fromisoformat(a.bought); ks = [k for k in range(len(b)) if b[k][0] >= day]
    if not ks: return print(json.dumps({"symbol": D["sym"], "say": "no finished candle since the buy yet: hold, with the stop order in place"}))
    k = ks[0]; stop = a.stop if a.stop else a.entry - STOP_ATR * D["atr"][k - 1]; act = "hold"; why = ""
    for j in ks:
        if b[j][3] <= stop: act, why = "stopped", f"the low on {b[j][0]} reached the stop"; break
        if D["c"][j] > D["m5"][j]: act, why = "sell at the next open", f"closed above the 5-day average on {b[j][0]}"; break
        if j - k + 1 >= MAX_DAYS: act, why = "sell at the next open", f"{MAX_DAYS} sessions passed on {b[j][0]}"; break
    i = len(b) - 1; ns = order_day(D)
    out = {"symbol": D["sym"], "action": act, "why": why or "no close above the 5-day average yet", "last_candle": str(b[i][0]), "rebuilt_candles": D["rebuilt"], "last_close": round(D["c"][i], 4), "five_day_avg": round(D["m5"][i], 4), "stop": round(stop, 4), "sessions_held": len(ks),
           "gain_now_pct": round((D["c"][i] / a.entry - 1) * 100, 2), "next_session": str(ns)}
    if D["kind"] == "stock" and act.startswith("sell") and ns.weekday() == 4: out["note"] = "the next session is a Friday: sell in the session after it; keep the stop order in place"
    print(json.dumps(out, ensure_ascii=False, indent=1))


def main():
    p = argparse.ArgumentParser(description="A sharp dip in a strong uptrend, on daily candles"); s = p.add_subparsers(dest="cmd", required=True)
    def money(q): q.add_argument("--account", type=float, default=1000); q.add_argument("--risk", type=float, default=20); q.add_argument("--free-left", type=int, default=10, help="commission-free actions left this month (a trade uses 2)")
    q = s.add_parser("scan"); q.add_argument("--only", choices=["stocks", "coins"]); q.add_argument("--symbols"); q.add_argument("--json", action="store_true"); money(q); q.set_defaults(f=cmd_scan)
    q = s.add_parser("check"); q.add_argument("symbol"); money(q); q.set_defaults(f=cmd_check)
    q = s.add_parser("exit"); q.add_argument("symbol"); q.add_argument("--bought", required=True); q.add_argument("--entry", type=float, required=True); q.add_argument("--stop", type=float); q.set_defaults(f=cmd_exit)
    a = p.parse_args()
    try: a.f(a)
    except (RuntimeError, KeyError, IndexError, TypeError) as e: sys.exit(f"Could not get usable price data ({type(e).__name__}: {e}). Check the symbol, or try again in a minute.")


if __name__ == "__main__":
    main()
