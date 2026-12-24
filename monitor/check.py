#!/usr/bin/env python3
"""
Self-check of the alerts, on made-up prices and without the internet: python3 monitor/check.py
Walks through time in quarter hours and checks what would be sent and how it is scored. Nothing is sent and no file of the repo changes.
"""
import datetime as dt, io, json, os, sys, tempfile, types, urllib.parse
sys.dont_write_bytecode = True
import monitor as M, dips as D, set_rules
K, NY, UTC = D.K, M.NY, dt.timezone.utc
# his settings change on the site at any time, so the check has its own numbers
OWN = {"account": 1000, "risk_usd": 20, "crypto_account": 1000, "crypto_risk_usd": 20, "stock_commission_per_share": .01, "stock_commission_min": 1.5, "free_orders": True, "crypto_fee_pct_per_side": .1, "min_reward_risk": 2}
M.RULES.update(OWN); M.MIN_RR = 2
NOW, SENT, FEED, LATE = [None], [], {}, set()   # the clock, the messages, {symbol: {day: (open, high, low, close)}}, days Yahoo publishes late


def session(coin, d): return dt.datetime.combine(d, dt.time(0) if coin else dt.time(9, 30), UTC if coin else NY).timestamp(), 86400 if coin else 23400

def candles(sym, step):
    """Candles of `step` seconds: each day goes open -> low -> high -> close. Only what has started by now."""
    coin, out, now = sym in ("BTC",), [], NOW[0].timestamp()
    for d, (o, h, l, c) in sorted(FEED[sym].items()):
        t0, n = session(coin, d)
        if t0 > now or t0 < now - 40 * 86400: continue
        path = lambda x: o + (l - o) * x * 4 if x < .25 else l + (h - l) * (x - .25) * 2 if x < .75 else h + (c - h) * (x - .75) * 4
        for t in range(int(t0), int(t0 + n), step):
            e = min(t + step, t0 + n, now)
            if t > now: break
            p = [path((x - t0) / n) for x in (t, (t + e) / 2, e)] + [path(q) for q in (.25, .75) if t <= t0 + n * q <= e]
            out.append((t, p[0], max(p), min(p), p[2]))
    return out

def get(url, tries=0):
    u = urllib.parse.urlparse(url); q = dict(urllib.parse.parse_qsl(u.query)); now = NOW[0].timestamp()
    if "hebcal" in url: raise OSError("offline")
    if "binance" in url:
        s = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}[q["interval"]]
        return [[t * 1000, o, h, l, c, 0, (t + s) * 1000 - 1] for t, o, h, l, c in candles(q["symbol"][:-4], s)][-int(q["limit"]):]
    sym = u.path.rsplit("/", 1)[1]; key = sym.replace("-USD", ""); coin = sym.endswith("-USD")
    if q["interval"] == "1d":
        rows = []
        for d, (o, h, l, c) in sorted(FEED[key].items()):
            t0, n = session(coin, d)
            if t0 <= now: rows.append((int(t0), None, None, None, None) if d in LATE else (int(t0), o, h, l, c))
    else: rows = candles(key, {"15m": 900, "60m": 3600}[q["interval"]])
    day = NOW[0].astimezone(NY).date()
    while day not in FEED["SPY"]: day += D.DAY
    a, n = session(coin, day)
    return {"chart": {"result": [{"timestamp": [r[0] for r in rows], "indicators": {"quote": [dict(zip(("open", "high", "low", "close"), map(list, zip(*[r[1:] for r in rows]))))]},
            "meta": {"regularMarketPrice": candles(key, 900)[-1][4], "regularMarketTime": min(now, candles(key, 900)[-1][0] + 900), "currentTradingPeriod": {"regular": {"start": a, "end": a + n}}}}]}}

def walk(a, b, what):
    """Every quarter hour from a to b (New York), the way the workflow runs. Returns the messages, also those that wait for the end of Shabbat."""
    SENT.clear(); t = dt.datetime.fromisoformat(a).replace(tzinfo=NY); end = dt.datetime.fromisoformat(b).replace(tzinfo=NY)
    while t <= end:
        NOW[0] = t; M.NOW = t.timestamp(); M.QUEUE.clear(); what(); SENT.extend(q["text"] for q in M.QUEUE); t += dt.timedelta(minutes=15)
    return [m.split("\n")[0] for m in SENT]


tmp = tempfile.mkdtemp(); os.makedirs(tmp + "/analysis"); os.makedirs(tmp + "/monitor")
M.ROOT, M.STATE, M.JOURNAL, D.OUT = tmp, tmp + "/monitor/state.json", tmp + "/monitor/journal.json", tmp + "/monitor/dip.json"; M.DIPS = D.OUT
E = M.events; update = E.update; E.OUT = tmp + "/monitor/events.json"; E.update = lambda book, symbols, **k: book; E.today = lambda: NOW[0].astimezone(NY).date()
at = lambda day, hour=16: dt.datetime.fromisoformat(day).replace(hour=hour, tzinfo=NY).timestamp()
def reports(**days): json.dump({k: {"next": v and at(v), "sure": False, "last": None, "news": [{"t": 0, "title": "FDA flags a product", "src": "Wire", "tag": "אזהרה", "look": True}]} for k, v in days.items()}, open(E.OUT, "w"))
M.get = K.get = get; M._send = SENT.append; M.is_shabbat = lambda now=None: M._own_shabbat(now or NOW[0])
bars_ = K.bars; K.bars = lambda s, days=420, now=None: bars_(s, days, NOW[0].astimezone(UTC))
K.universe = lambda: {"MU": "Micron"}; K.COINS[:] = ["BTC"]
J = lambda: json.load(open(M.JOURNAL)); book = lambda: json.load(open(D.OUT))
days = [dt.date(2025, 9, 1) + i * D.DAY for i in range(520)]; days = [d for d in days if d.weekday() < 5 and str(d) not in K.HOLIDAYS]
flat = lambda p: (p, p * 1.005, p * .995, p)

# 0. report dates and headlines, from what Yahoo answers: an estimate, a confirmed date (then both its fields are the next report), no answer, a date that only moved, a report that is out
yahoo = {}; E.time = types.SimpleNamespace(time=lambda: NOW[0].timestamp())
E.urllib.request.build_opener = lambda *a: types.SimpleNamespace(open=lambda url, timeout: io.BytesIO(json.dumps(yahoo["dates"]).encode() if "v7" in url else b"x"))
E.urllib.request.urlopen = lambda r, timeout: io.BytesIO(json.dumps(yahoo["news"]).encode())
title = lambda t, days_ago, about="MU", url="https://a.b/c": {"title": t, "providerPublishTime": at("2026-11-01") - days_ago * 86400, "link": url, "publisher": "P", "relatedTickers": [about]}
yahoo["news"] = {"news": [title("MU rises", 1), title("MU earnings beat", 2), title("MU recalls a chip in Europe now", 3), title("Update: MU recalls a chip in Asia", 4), title("MU sued", 9), title("TSLA sued", 1, "TSLA"), title("MU probe", 1, url="javascript:1")]}
ev = {}
for day, nxt, stamp, sure, want in (("2026-11-01", "2026-11-20", "2026-08-20", False, ("2026-11-20", "2026-08-20")), ("2026-11-10", "2026-11-24", "2026-11-24", True, ("2026-11-24", "2026-08-20")),
        ("2026-11-12", None, None, None, ("2026-11-24", "2026-08-20")), ("2026-11-25", "2026-12-03", "2026-12-03", True, ("2026-12-03", "2026-08-20")), ("2026-12-04", "2027-03-04", "2026-08-20", False, ("2027-03-04", "2026-12-03"))):
    NOW[0] = dt.datetime.fromtimestamp(at(day, 20), NY)
    yahoo["dates"] = {"quoteResponse": {"result": [{"symbol": "MU", "earningsTimestampStart": at(nxt), "earningsTimestamp": at(stamp), "isEarningsDateEstimate": not sure}]}} if nxt else {}
    update(ev, {"MU": "MU"}); assert (ev["MU"]["next"], ev["MU"]["last"]) == tuple(map(at, want)), (day, ev)
    if day == "2026-11-01": assert [(n["title"], n["look"]) for n in ev["MU"]["news"]] == [("MU recalls a chip in Europe now", True), ("MU rises", False), ("MU earnings beat", False)], ev

# 1. the dip rule: three hard down days in a strong stock, a limit order for the next day only, filled, sold after the bounce
for i, d in enumerate(days):
    FEED.setdefault("SPY", {})[d] = flat(500 + i); FEED.setdefault("MU", {})[d] = flat(100 * 1.004 ** i)
for i in range(520): FEED.setdefault("BTC", {})[dt.date(2025, 9, 1) + i * D.DAY] = flat(40000)
k = days.index(dt.date(2026, 11, 9)); p = FEED["MU"][days[k - 1]][3]
for i, x in enumerate((.97, .94, .91)): FEED["MU"][days[k + i]] = (p * (x + .025), p * (x + .03), p * (x - .005), p * x)          # Mon-Wed: down
o = p * .91; FEED["MU"][days[k + 3]] = (o, o * 1.01, o * .975, o * .98)     # Thursday: down to the limit, and up a little
for i in range(4, 12): FEED["MU"][days[k + i]] = flat(p * 1.02)            # Friday: back above the 5-day average
LATE.add(days[k + 2])                                                       # and Yahoo is late with Wednesday's candle
m = walk("2026-11-11T16:00", "2026-11-11T18:00", D.main); assert len(m) == 1 and m[0].startswith("🔵 MU"), m
t = book()["trades"][0]; assert t["status"] == "order" and t["day"] == "2026-11-12", t
m = walk("2026-11-12T09:30", "2026-11-13T18:00", D.main); assert [x[0] for x in m] == ["✅", "🔔"] and "למכור בפתיחה, יום ב' 16.11" in m[1], m   # never on a Friday
m = walk("2026-11-16T09:30", "2026-11-16T10:00", D.main); assert len(m) == 1 and "למכור עכשיו" in m[0], m
j = J()[-1]; assert j["outcome"] == "win" and j["ok"] and j["exit"] == round(p * 1.02, 10) or abs(j["exit"] - p * 1.02) < 1e-6, j
assert abs(j["pnl"] - (j["exit"] - j["entry"]) * j["qty"]) < .01 and book()["trades"] == [] and not [k for k in json.load(open(M.STATE)) if k.startswith("DIP|")]

# 2. an order that is not reached is cancelled, and a stop is a loss of about what was planned
os.remove(M.STATE); os.remove(M.JOURNAL); os.remove(D.OUT); FEED["MU"][days[k + 3]] = (o, o * 1.01, o * .99, o)
walk("2026-11-11T16:15", "2026-11-11T16:15", D.main); m = walk("2026-11-12T09:30", "2026-11-12T16:30", D.main); assert [x[0] for x in m] == ["⚪"] and J()[-1]["outcome"] == "cancelled", m
os.remove(M.STATE); os.remove(M.JOURNAL); os.remove(D.OUT); FEED["MU"][days[k + 3]] = (o, o, o * .6, o * .65)
walk("2026-11-11T16:15", "2026-11-11T16:15", D.main); m = walk("2026-11-12T09:30", "2026-11-12T15:00", D.main); assert [x[0] for x in m] == ["✅", "⛔"] and J()[-1]["R"] == -1 and -20.01 < J()[-1]["pnl"] < 0, (m, J()[-1])

# the same signal with a company report in the next two weeks: the order comes with a warning. In three weeks: just the date. Unknown: look it up
for day, line in (("2026-11-20", "⚠️ דוח כספי ב-20.11"), ("2026-12-02", "\nהדוח הבא: 2.12"), (None, "⚠️ לא מצאתי את תאריך הדוח הבא")):
    os.remove(M.STATE); os.remove(M.JOURNAL); os.remove(D.OUT); reports(MU=day)
    m = walk("2026-11-11T16:15", "2026-11-11T16:15", D.main); assert [x[0] for x in m] == ["🔵"] and line in SENT[0] and "FDA flags" in SENT[0], SENT
os.remove(E.OUT)

# 3. a breakout on daily candles: the late candle is not lost, no entry while the market is closed, held to the approved target, scored after commissions
def plan(key, kind, tf, entry, stop, targets, at):
    json.dump({"key": key, "kind": kind, "updated": at, "scenarios": [{"side": "bull", "entry": entry, "entry_op": "above", "entry_tf": tf, "stop": stop, "targets": targets}]}, open(f"{tmp}/analysis/{key}.json", "w"))
for f in (M.STATE, M.JOURNAL, D.OUT):
    if os.path.exists(f): os.remove(f)
T = FEED["TSLA"] = {d: flat(100) for d in days}; T[days[k]] = (100, 103.2, 99.5, 103); T[days[k + 1]] = (103.2, 107.5, 103, 107); T[days[k + 2]] = (107, 123, 106.5, 121); LATE.add(days[k])
plan("TSLA", "stock", "1d", 102, 97, [106, 122], "2026-11-09T09:00:00+00:00")
m = walk("2026-11-09T09:30", "2026-11-09T17:00", M.main); assert [x[0] for x in m] == ["👀", "🔔"], m
assert J()[-1]["ok"] is False
m = walk("2026-11-10T09:30", "2026-11-10T16:00", M.main); assert [x[0] for x in m] == ["🟢"], m                       # 106 is reached: hold
j = J()[-1]; assert j["ok"] and j["tgt"] == 122 and j["outcome"] == "open", j
# the order is the site's: the highest price that fits (103 + a quarter of the risk), and a quantity for that price, not for the price now (3)
assert "קנייה מסוג Limit, כמות 2, מחיר 104.50$" in SENT[0] and "Take Profit / Stop, כמות 2, רווח 122.00$, סטופ 97.00$" in SENT[0] and "‎-$15.00" in SENT[0] and j["qty"] == 2 and j["free"], (SENT[0], j)
M.RULES["free_orders"] = False                                              # his free orders end while he is in the trade: it was bought and is sold without commission
m = walk("2026-11-11T09:30", "2026-11-11T16:00", M.main); assert [x[0] for x in m] == ["🎯"], m
j = J()[-1]; assert j["outcome"] == "win" and abs(j["pnl"] - (122 - j["entry"]) * j["qty"]) < .01 and M.usd(j["pnl"]) in SENT[0], (j, SENT)

# the same plan by other settings: with the commission this kind lost money in the test, so it is never "enter"; a bigger account buys more
for change, icons, line in (({"free_orders": False}, ["🟡"], "הפסידו בבדיקה כשמשלמים עמלה: 41% הצלחה, \u200e-$2.10"), ({"free_orders": True, "account": 2000, "risk_usd": 40}, ["👀", "🔔", "🟢"], "כמות 5, מחיר 104.50$")):
    os.remove(M.STATE); os.remove(M.JOURNAL); M.RULES.update(change)
    m = walk("2026-11-09T09:30", "2026-11-10T15:00", M.main); assert [x[0] for x in m] == icons and line in SENT[-1], (change, SENT)
M.RULES.update(OWN)

# the same plan, but the company reports in ten days, or has reported since the analysis (also when only the date we waited for is over): never "enter".
# In a long-term plan it is only a warning, and in a day plan too, unless it is today
for style, ev, icons in (("swing", {"next": at("2026-11-20")}, ["🟡"]), ("swing", {"last": at("2026-11-09", 8)}, ["🟡"]), ("swing", {"next": at("2026-11-09", 8)}, ["🟡"]), ("day", {"next": at("2026-11-20")}, ["👀", "🔔", "🟢"]), ("long", {"next": at("2026-11-20")}, ["👀", "🔔", "🟢"])):
    os.remove(M.STATE); os.remove(M.JOURNAL); reports(TSLA=None); b = json.load(open(E.OUT)); b["TSLA"].update(ev); json.dump(b, open(E.OUT, "w"))
    a = json.load(open(f"{tmp}/analysis/TSLA.json")); json.dump({**a, "style": style}, open(f"{tmp}/analysis/TSLA.json", "w"))
    m = walk("2026-11-09T09:30", "2026-11-10T15:00", M.main); assert [x[0] for x in m] == icons and J()[-1]["ok"] is (style != "swing"), (style, ev, SENT)
assert "⚠️ דוח כספי ב-20.11" in SENT[-1] and "FDA flags" in SENT[-1], SENT[-1]

# he is in that trade when a report comes: one message on the last trading day before the report day, which is never a Friday or a holiday
for r, first, last in (("2026-11-12T08:30", "2026-11-11", "2026-11-11"), ("2026-11-12T16:00", "2026-11-11", "2026-11-12"), ("2026-11-16T08:30", "2026-11-12", "2026-11-12"),
        ("2026-11-16T16:00", "2026-11-12", "2026-11-16"), ("2026-11-27T08:30", "2026-11-25", "2026-11-25")):
    assert list(map(str, D.report_days({"next": dt.datetime.fromisoformat(r).replace(tzinfo=NY).timestamp()}))) == [first, last], r
kept, rows = json.load(open(M.STATE)), J(); sid = next(k for k in kept if kept[k].get("in_price"))
for change, icon, line in (({}, "📅", "רק תזכורת"), ({"style": "swing"}, "🔔", "4,191 עסקאות"), (None, "", "")):   # a long-term plan, a swing plan (sold), and one he was told not to enter
    st = json.loads(json.dumps(kept)); st[sid]["sc"].update(change or {})
    if change is None: del st[sid]["in_price"]
    json.dump(st, open(M.STATE, "w")); json.dump(rows, open(M.JOURNAL, "w")); reports(TSLA="2026-11-12"); b = json.load(open(E.OUT)); b["TSLA"]["next"] = at("2026-11-12", 8); json.dump(b, open(E.OUT, "w"))
    walk("2026-11-10T15:15", "2026-11-11T10:00", D.main); m = [x for x in SENT if "TSLA" in x]; assert [x[0] for x in m] == list(icon), m   # the dip rule buys MU on these days, which is another matter
    if line: assert "12.11 (משוער), מחר" in m[0] and "היום עד 23:00" in m[0] and line in m[0], m[0]
    t = next(j for j in J() if j["id"] == sid); sold = icon == "🔔"
    assert (t["outcome"] != "open", bool(t.get("before_report")), json.load(open(M.STATE))[sid]["status"] == "sold") == (sold,) * 3 and (not sold or t["exit"] == FEED["TSLA"][dt.date(2026, 11, 11)][0]), t
    if sold: assert not [x for x in walk("2026-11-11T10:15", "2026-11-13T15:00", M.main) if "TSLA" in x], SENT   # the target is reached later that day, but he is out
json.dump(kept, open(M.STATE, "w")); json.dump(rows, open(M.JOURNAL, "w")); os.remove(D.OUT)
walk("2026-11-25T10:00", "2026-11-25T10:00", M.main); assert "TSLA" in json.load(open(E.OUT))   # the analysis is old by now, but the trade was still open

# 4. breakouts on short candles lost money in the test: one message, never "enter", and no score
os.remove(f"{tmp}/analysis/TSLA.json"); B = FEED["BTC"]; B[dt.date(2026, 11, 10)] = (40000, 42000, 39900, 41000)
plan("BTC", "crypto", "15m", 40500, 39500, [43000, 44000], "2026-11-10T00:00:00+00:00")
m = walk("2026-11-09T19:15", "2026-11-10T18:00", M.main); assert [x[0] for x in m] == ["🟡"] and "הפסידו בבדיקה" in SENT[0], SENT
assert J()[-1]["ok"] is False and M.discipline_pause(J()) is None

# 5. success is the money that is left: a target that doesn't even cover the commission is not a success
r = {"kind": "stock", "outcome": "open", "entry": 100, "stop": 98, "qty": 2}; M.score(r, 101); assert r["outcome"] == "loss" and r["pnl"] == -1, r

# 6. his settings from the site: every number gets to rules.json and nothing else changes there. A bad or partial message changes nothing
old = open(set_rules.FILE, encoding="utf-8").read(); new = {**OWN, "account": 2500, "risk_usd": 37.5, "crypto_account": 700, "crypto_risk_usd": 7, "free_orders": False}
got = set_rules.update(old, new); a, b = json.loads(old), json.loads(got); assert {k: b[k] for k in new} == new and {k: v for k, v in a.items() if k not in new} == {k: v for k, v in b.items() if k not in new}
assert len([1 for x, y in zip(old.split("\n"), got.split("\n")) if x != y]) <= len(new) and set_rules.update(got, {k: a[k] for k in new}) == old
for bad in ({}, [], {**new, "tested": {}}, {k: v for k, v in new.items() if k != "account"}, {**new, "account": -1}, {**new, "account": "2000"}, {**new, "risk_usd": float("nan")}, {**new, "account": True}, {**new, "free_orders": 1}):
    try: set_rules.update(old, bad)
    except ValueError: continue
    raise AssertionError(bad)
M.RULES.update(new); assert M.money("stock") == (2500, 37.5) and M.money("crypto") == (700, 7) and M.size("stock", 100, 97) == 11 and abs(M.size("crypto", 100, 90) - 7 / 10.19) < 1e-6 and M.size("crypto", 100, 99.9) < 7
print("all checks passed")
