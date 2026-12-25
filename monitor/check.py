#!/usr/bin/env python3
"""
Self-check of the alerts, on made-up prices and without the internet: python3 monitor/check.py
Walks through time in quarter hours and checks what would be sent and how it is scored. Nothing is sent and no file of the repo changes.
"""
import contextlib, datetime as dt, io, json, os, sys, tempfile, types, urllib.parse
sys.dont_write_bytecode = True
os.environ["TELEGRAM_BOT_TOKEN"] = "made-up"   # what the amounts are sealed with
import monitor as M, dips as D, push as P, set_alerts as A, set_rules, watchdog
K, NY, UTC = D.K, M.NY, dt.timezone.utc
# his settings change on the site at any time, so the check has its own numbers
OWN = {"account": 1000, "risk_usd": 20, "crypto_account": 1000, "crypto_risk_usd": 20, "max_weekly_loss_usd": 60, "stock_commission_per_share": .01, "stock_commission_min": 1.5, "free_orders": True, "crypto_fee_pct_per_side": .1, "min_reward_risk": 2}
M.RULES.update(OWN); M.MIN_RR = 2; M.MINE = True
RIVALS = M.RULES["random"]; M.RULES["random"] = {}   # by the real numbers no breakout is approved (4b), and how an entry works has to be checked too
NOW, SENT, FEED, LATE = [None], [], {}, set()   # the clock, the messages, {symbol: {day: (open, high, low, close)}}, days Yahoo publishes late


def session(coin, d): return dt.datetime.combine(d, dt.time(0) if coin else dt.time(9, 30), UTC if coin else NY).timestamp(), 86400 if coin else 23400

def candles(sym, step):
    """Candles of `step` seconds: each day goes open -> low -> high -> close. Only what has started by now."""
    coin, out, now = sym in ("BTC",), [], NOW[0].timestamp()
    for d, (o, h, l, c) in sorted(FEED[sym].items()):
        t0, n = session(coin, d)
        if t0 > now or t0 < now - (5 if step == 60 else 40) * 86400: continue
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
        s = {"1m": 60, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}[q["interval"]]
        return [[t * 1000, o, h, l, c, 0, (t + s) * 1000 - 1] for t, o, h, l, c in candles(q["symbol"][:-4], s)][-int(q["limit"]):]
    sym = u.path.rsplit("/", 1)[1]; key = sym.replace("-USD", ""); coin = sym.endswith("-USD")
    if q["interval"] == "1d":
        rows = []
        for d, (o, h, l, c) in sorted(FEED[key].items()):
            t0, n = session(coin, d)
            if t0 <= now: rows.append((int(t0), None, None, None, None) if d in LATE else (int(t0), o, h, l, c))
    else: rows = candles(key, {"1m": 60, "15m": 900, "60m": 3600}[q["interval"]])
    day = NOW[0].astimezone(NY).date()
    while day not in FEED["SPY"]: day += D.DAY
    a, n = session(coin, day)
    return {"chart": {"result": [{"timestamp": [r[0] for r in rows], "indicators": {"quote": [dict(zip(("open", "high", "low", "close"), map(list, zip(*[r[1:] for r in rows]))))]},
            "meta": {"regularMarketPrice": candles(key, 900)[-1][4], "regularMarketTime": min(now, candles(key, 900)[-1][0] + 900), "currentTradingPeriod": {"regular": {"start": a, "end": a + n}}}}]}}

def walk(a, b, what):
    """Every quarter hour from a to b (New York), the way the workflow runs. Returns the messages, also those that wait for the end of Shabbat."""
    SENT.clear(); t = dt.datetime.fromisoformat(a).replace(tzinfo=NY); end = dt.datetime.fromisoformat(b).replace(tzinfo=NY)
    while t <= end:
        NOW[0] = t; M.NOW = t.timestamp(); M.QUEUE.clear(); M.UNSENT.clear(); what(); SENT.extend(q["text"] for q in M.QUEUE); t += dt.timedelta(minutes=15)
    return [m.split("\n")[0] for m in SENT]


REPO, send_ = M.ROOT, M._send; tmp = tempfile.mkdtemp(); os.makedirs(tmp + "/analysis"); os.makedirs(tmp + "/monitor")
M.ROOT, M.STATE, M.JOURNAL, D.OUT = tmp, tmp + "/monitor/state.json", tmp + "/monitor/journal.json", tmp + "/monitor/dip.json"; M.DIPS = D.OUT; M.ALERTS = tmp + "/monitor/alerts.json"
E = M.events; update = E.update; E.OUT = tmp + "/monitor/events.json"; E.update = lambda book, symbols, **k: book; E.today = lambda: NOW[0].astimezone(NY).date()
at = lambda day, hour=16: dt.datetime.fromisoformat(day).replace(hour=hour, tzinfo=NY).timestamp()
def reports(**days): json.dump({k: {"next": v and at(v), "sure": False, "last": None, "news": [{"t": 0, "title": "FDA flags a product", "src": "Wire", "tag": "אזהרה", "look": True}]} for k, v in days.items()}, open(E.OUT, "w"))
M.get = K.get = get; M._send = SENT.append; M.is_shabbat = lambda now=None: M._own_shabbat(now or NOW[0])
bars_ = K.bars; K.bars = lambda s, days=420, now=None: bars_(s, days, NOW[0].astimezone(UTC))
K.universe = lambda: {"MU": "Micron"}; K.COINS[:] = ["BTC"]
SEEN, write_ = {}, M.write   # quantities and dollars are never in the public files, so they are caught here on their way
def write(state, journal):
    for j in journal: SEEN.setdefault(j["id"], {}).update({k: j[k] for k in ("qty", "pnl") if j.get(k) is not None})
    write_(state, journal)
    for f in (M.STATE, M.JOURNAL): assert not any(w in open(f, encoding="utf-8").read() for w in ('"qty"', '"pnl"', "_queue", "_unsent", "להיכנס עכשיו")), f
M.write = write
S = lambda: M.read()[0]; J = lambda: [{**j, **SEEN.get(j["id"], {})} for j in M.read()[1]]; book = lambda: json.load(open(D.OUT))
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
assert abs(j["pnl"] - (j["exit"] - j["entry"]) * j["qty"]) < .01 and book()["trades"] == [] and not [k for k in S() if k.startswith("DIP|")]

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
for change, icons, line in (({"free_orders": False}, ["🟡"], "הפסידו בבדיקה כשמשלמים עמלה: 39% הצלחה, \u200e-$2.02"), ({"free_orders": True, "account": 3000, "risk_usd": 60}, ["👀", "🔔", "🟢"], "כמות 8, מחיר 104.50$")):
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
kept, rows = json.load(open(M.STATE)), json.load(open(M.JOURNAL)); sid = next(k for k in kept if k != "_sealed" and kept[k].get("in_price"))
# a long-term plan, a swing plan (sold), one he was told not to enter now, and a plan for learning that he may have entered anyway
for change, icon, line, study in (({}, "📅", "רק תזכורת", 0), ({"style": "swing"}, "🔔", "4,191 עסקאות", 0), ({}, "", "", 0), ({"style": "swing"}, "🔔", "אם נכנסת לתוכנית ללימוד, למכור לפני הדוח", 1)):
    st = json.loads(json.dumps(kept)); st[sid]["sc"].update(change)
    if study: st[sid]["study"] = True
    if study or not icon: del st[sid]["in_price"]
    json.dump(st, open(M.STATE, "w")); json.dump(rows, open(M.JOURNAL, "w")); reports(TSLA="2026-11-12"); b = json.load(open(E.OUT)); b["TSLA"]["next"] = at("2026-11-12", 8); json.dump(b, open(E.OUT, "w"))
    walk("2026-11-10T15:15", "2026-11-11T10:00", D.main); m = [x for x in SENT if "TSLA" in x]; assert [x[0] for x in m] == list(icon), m   # the dip rule buys MU on these days, which is another matter
    if line: assert "12.11 (משוער), מחר" in m[0] and "היום עד 23:00" in m[0] and line in m[0] and (icon == "📅" or ("התוצאה" in m[0]) != bool(study)), m[0]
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

# 4b. by the real numbers no breakout does better than a random stock, so none is approved, also on daily candles and with free orders
def start(*plans):
    for f in (M.STATE, M.JOURNAL, D.OUT, E.OUT, *(f"{tmp}/analysis/{n}" for n in os.listdir(tmp + "/analysis"))):
        if os.path.exists(f): os.remove(f)
    for x in plans: plan(*x)
FEED["TSLA"] = T; daily = ("TSLA", "stock", "1d", 102, 97, [106, 122])
M.RULES["random"] = RIVALS; start((*daily, "2026-11-09T09:00:00+00:00")); m = walk("2026-11-09T09:30", "2026-11-11T16:00", M.main)
assert [x[0] for x in m] == ["🟡", "🎯"] and "ללימוד בלבד: בבדיקה 39% מהן הצליחו, ומניה בהגרלה באותו יום 40%" in SENT[0] and J()[-1]["ok"] is False, SENT
assert "אחוז ההצלחה" not in SENT[0] and "נכנס בכל זאת? שים מיד סטופ 97.00 ויעד 122.00. אודיע לך" in SENT[0] and "ליעד 122.00\nאם נכנסת ועוד לא יצאת" in SENT[1], SENT
# he may enter anyway, so the message has the success of this very plan, also when it is written into an analysis that is already followed
def measured(past): f = f"{tmp}/analysis/TSLA.json"; x = json.load(open(f)); x["scenarios"][0]["past"] = past; json.dump(x, open(f, "w"))
OWN_PAST = {"stop": 97, "target": 122, "n": 32, "win": 25, "win_paid": 22, "all": 35}
for past, change, yes, no in ((OWN_PAST, {}, ["לא הצליחו יותר ממניה שנבחרה בהגרלה", "סטופ 97.00 ויעד 122.00", "• ב-TSLA: 25%, מתוך 32 פעמים", "S&P 500: 35%", "נכנס בכל זאת"], ["39%"]), (OWN_PAST, {"free_orders": False}, ["• ב-TSLA: 22%"], ["25%"]),
        ({"stop": 97, "target": 122, "n": 0, "all": 35}, {}, ["עוד לא היה מקרה דומה", "35%"], ["None"]), ({"stop": 97, "target": 122, "n": 12, "win": 58, "win_paid": 50}, {}, ["• ב-TSLA: 58%, מתוך 12", "39% מהן הצליחו"], ["S&P"])):
    start((*daily, "2026-11-09T09:00:00+00:00")); M.RULES.update(change); walk("2026-11-09T09:30", "2026-11-09T09:45", M.main); measured(past); m = walk("2026-11-09T10:00", "2026-11-11T16:00", M.main)
    assert [x[0] for x in m] == ["🟡", "🎯"] and all(w in SENT[0] for w in yes) and not any(w in SENT[0] for w in no), (past, SENT); M.RULES.update(OWN)
assert "• ב-BTC: 45%" in M.plan_success({"key": "BTC", "kind": "crypto", "past": {"stop": 1, "target": 2, "n": 29, "win": 45, "all": 32}}) and "14 מטבעות: 32%" in M.plan_success({"key": "BTC", "kind": "crypto", "past": {"stop": 1, "target": 2, "n": 29, "win": 45, "all": 32}})
# he may be in it, so its end is told too, once: the stop, also when the analysis was replaced meanwhile. The target is the one the success rate is about, and a close report is in the message
FEED["TSLA"] = {**T, days[k + 1]: (103.2, 104, 98, 99), days[k + 2]: (99, 100, 96, 96.5)}
for replaced in (False, True):
    start((*daily, "2026-11-09T09:00:00+00:00")); measured({**OWN_PAST, "target": 106}); reports(TSLA="2026-11-20"); m = walk("2026-11-09T09:30", "2026-11-09T17:00", M.main); assert [x[0] for x in m] == ["🟡"] and "ויעד 106.00" in SENT[0] and "⚠️ דוח כספי ב-20.11" in SENT[0] and "לא נכנסים כל כך קרוב לדוח" in SENT[0], SENT
    if replaced: plan("TSLA", "stock", "1d", 130, 120, [150], "2026-11-10T09:00:00+00:00")
    m = walk("2026-11-10T09:30", "2026-11-12T16:00", M.main); assert [x[0] for x in m] == ["⛔"] and "לסטופ 97.00\nאם נכנסת" in SENT[0] and "$" not in SENT[0], (replaced, SENT)
# a trigger on Shabbat is told after it, unless the plan is over by then
FEED["TSLA"] = {d: flat(100) for d in days}; FEED["TSLA"][dt.date(2026, 11, 13)] = (100, 103.2, 99.5, 103); FEED["TSLA"].update({d: flat(103) for d in days if d > dt.date(2026, 11, 13)}); start((*daily, "2026-11-12T09:00:00+00:00"))
m = walk("2026-11-13T09:30", "2026-11-14T16:00", M.main); assert [x[0] for x in m] == ["🟡", "📬", "🕯"] and "🟡 TSLA" in SENT[2] and "נכנס בכל זאת" in SENT[2], SENT   # the first one is only kept
C = FEED["BTC"]; FEED["BTC"] = {**C, dt.date(2026, 11, 13): (40000, 41000, 39900, 40800), dt.date(2026, 11, 14): (40800, 40900, 38000, 38500)}
start(("BTC", "crypto", "1d", 40500, 39500, [43000], "2026-11-12T09:00:00+00:00")); m = walk("2026-11-13T08:00", "2026-11-14T16:00", M.main); assert [x[0] for x in m] == ["🟡", "⛔"], SENT   # both were only kept, and nothing is sent after Shabbat
FEED["BTC"] = C; FEED["TSLA"] = T
assert M.losing({"kind": "crypto", "entry_tf": "1d"}); M.RULES["random"] = {}

# 2b. a plan is over when its analysis is too old, the same as on the site, or when a newer one replaced it. It is only scored from then on
start((*daily, "2026-10-26T09:00:00+00:00")); walk("2026-10-27T10:00", "2026-10-27T10:00", M.main); m = walk("2026-11-09T09:30", "2026-11-10T16:00", M.main); assert m == [] and J()[-1]["outcome"] == "expired", (m, J())   # 14 days and half an hour
start((*daily, "2026-10-28T09:00:00+00:00")); m = walk("2026-11-09T09:30", "2026-11-10T16:00", M.main); assert [x[0] for x in m] == ["👀", "🔔", "🟢"], m
away = FEED["TSLA"] = dict(T); away[days[k + 1]] = (110, 111, 109, 110); away[days[k + 2]] = (110, 111, 109, 110); away[days[k + 3]] = (104, 104.5, 102.5, 103)
for replaced in (False, True):
    start(("TSLA", "stock", "1d", 102, 97, [115, 125], "2026-11-09T09:00:00+00:00")); walk("2026-11-09T09:30", "2026-11-11T16:00", M.main)   # it triggered and ran away
    if replaced: plan("TSLA", "stock", "1d", 130, 120, [150], "2026-11-12T09:00:00+00:00")
    m = walk("2026-11-12T09:30", "2026-11-12T15:00", M.main); assert [x[0] for x in m] == ([] if replaced else ["🟢"]), (replaced, m)   # and came back
FEED["TSLA"] = T

# 4c. Telegram doesn't answer: the message waits, sealed, and is sent by the next run that can. A message from Friday waits for the end of Shabbat
post = []; down = [True]; os.environ["TELEGRAM_CHAT_ID"] = "1"; M.time = types.SimpleNamespace(sleep=lambda x: None); real, M._send = M._send, send_
def urlopen(r, timeout=0):
    if down[0]: raise OSError("502")
    post.append(urllib.parse.parse_qs(r.data.decode())["text"][0]); return io.BytesIO(b"{}")
M.urllib.request.urlopen, web = urlopen, M.urllib.request.urlopen
start((*daily, "2026-11-09T09:00:00+00:00")); out = io.StringIO()
with contextlib.redirect_stdout(out):
    walk("2026-11-10T09:45", "2026-11-10T10:15", M.main); assert post == [] and [x["text"][0] for x in S()["_unsent"]] == ["🟢"] and "_sealed" in json.load(open(M.STATE)), S()
    down[0] = False; walk("2026-11-10T10:30", "2026-11-10T11:00", M.main)
assert len(post) == 1 and post[0].startswith("📨 נשלח באיחור, מ-10/11 16:45:\n🟢 TSLA: להיכנס עכשיו") and "_unsent" not in S(), post
assert "כמות" not in out.getvalue() and "$" not in out.getvalue(), out.getvalue()   # the log is public too
M.urllib.request.urlopen, M._send = web, real; del os.environ["TELEGRAM_CHAT_ID"]

# 5b. what the watchdog says, from the list of past runs (newest first): nothing about one failure, once about two, once when it is over
t0 = dt.datetime(2026, 11, 10, 12, tzinfo=UTC); shabbat = lambda t: t >= dt.datetime(2026, 11, 13, 14, tzinfo=UTC) and t < dt.datetime(2026, 11, 14, 16, tzinfo=UTC)
def runs(now, *x): return [{"id": i, "event": e, "conclusion": c, "created_at": (now - dt.timedelta(minutes=m)).isoformat().replace("+00:00", "Z")} for i, (m, e, c) in enumerate(x)]
W, G, F_ = "workflow_dispatch", "schedule", "failure"; good = [(15 * i, W, "success") for i in range(1, 9)]
says = lambda now, result, event, *x: (watchdog.news(runs(now, *x), now, -1, event, result, shabbat) or " ")[0]
assert says(t0, F_, W, *good) == " " and says(t0, F_, W, (15, W, F_), (20, W, "cancelled"), *good[1:]) == "⚠" and says(t0, F_, W, (15, W, F_), (30, W, F_), *good[2:]) == " "
assert says(t0, "success", W, (15, W, F_), *good[1:]) == " " and says(t0, "success", W, (15, W, F_), (30, W, F_), *good[2:]) == "✅" and says(t0, "success", G, *good) == " "
assert says(t0, "success", G, (300, W, "success")) == "⚠" and says(t0, "success", G, (100, G, "success"), (300, W, "success")) == " " and says(t0, "success", G, (250, G, "success"), (300, W, "success")) == "⚠"
night = dt.datetime(2026, 11, 14, 17, tzinfo=UTC); assert says(night, F_, W, (120, W, F_), (240, W, F_), (360, W, F_)) == "⚠" and says(night, "success", G, (300, G, "success"), (1500, W, "success")) == "⚠"   # it began on Shabbat

# 5. success is the money that is left: a target that doesn't even cover the commission is not a success
r = {"kind": "stock", "outcome": "open", "entry": 100, "stop": 98, "qty": 2}; M.score(r, 101); assert r["outcome"] == "loss" and r["pnl"] == -1, r

# 6. coins: a quantity Binance accepts, or none; and an order under its minimum is not offered
assert M.coin_qty("BTC", .000427, 45000) == .00042 and M.coin_qty("DOGE", 63.99, .0526) == 63 and M.coin_qty("DOGE", 18, .0526) == 0 and M.coin_qty("BTC", .0001, 45000) == 0 and M.coin_qty("ETH", .0029, 1800) == .0029
days_ = [dt.date(2025, 9, 1) + i * D.DAY for i in range(520)]; C = FEED["BTC"] = {d: flat(20000 * 1.004 ** i) for i, d in enumerate(days_)}; k = days_.index(dt.date(2026, 11, 8)); p = C[days_[k - 1]][3]
for i, x in enumerate((.97, .94, .91)): C[days_[k + i]] = (p * (x + .025), p * (x + .03), p * (x - .005), p * x)
for acct, icons in ((1000, ["🔵"]), (5, [])):
    start(); M.RULES.update(crypto_account=acct, crypto_risk_usd=acct * .02); m = [x for x in walk("2026-11-10T19:15", "2026-11-10T19:30", D.main) if "BTC" in x]; b = book()["crypto"]
    assert [x[0] for x in m] == icons and (icons or b["skipped"] == [{"symbol": "BTC", "why": "בסיכון שהגדרת הפקודה קטנה מהמינימום של בינאנס"}]), (acct, m, b)
FEED["BTC"] = {d: flat(40000) for d in days_}; M.RULES.update(OWN)

# 7. the dip rule in stocks by his own size: with a small risk the commission eats it, so without free orders there is no order; with a bigger one there is
k = days.index(dt.date(2026, 11, 9))
for own, icons, line in (({"free_orders": True}, ["🔵"], "\u200e+$3.11 לעסקה. נגמרו לך הפעולות בלי עמלה? אז מוותרים"), ({"free_orders": False}, [], ""), ({"free_orders": True, "account": 3000, "risk_usd": 60}, ["🔵"], "\u200e+$9.33 לעסקה. נגמרו לך הפעולות בלי עמלה? אז זה \u200e+$5.8"),
        ({"free_orders": False, "account": 3000, "risk_usd": 60}, ["🔵"], "\u200e+$5.86 לעסקה אחרי עמלה")):
    start(); M.RULES.update({**OWN, **own}); m = walk("2026-11-11T16:15", "2026-11-11T16:15", D.main); assert [x[0] for x in m] == icons and (not line or line in SENT[0]), (own, SENT, book())
    if not icons: assert "העמלה אוכלת" in book()["stock"]["skipped"][0]["why"]
    else: q = next(iter(S().values()))["qty"]; assert "qty" not in book()["trades"][0] and f"כמות: {M.qty_txt('stock', q)}" in SENT[0]
M.RULES.update(OWN)

# 8. his settings from the site: what is public gets to rules.json and nothing else changes there, his amounts only sealed. A bad or partial message changes nothing
old = open(os.path.join(REPO, "rules.json"), encoding="utf-8").read(); new = {**OWN, "account": 2500, "risk_usd": 37.5, "crypto_account": 700, "crypto_risk_usd": 7, "max_weekly_loss_usd": 112.5, "min_reward_risk": 1.5, "free_orders": False, "id": "0123456789abcdef"}
set_rules.check(new); got = set_rules.public(old, new); a, b = json.loads(old), json.loads(got); shown = [*set_rules.MOST, "free_orders"]
assert {k: b[k] for k in shown} == {k: new[k] for k in shown} and {k: v for k, v in a.items() if k not in shown} == {k: v for k, v in b.items() if k not in shown} and not set(set_rules.OWN) & set(b)
assert len([1 for x, y in zip(old.split("\n"), got.split("\n")) if x != y]) <= len(shown) and set_rules.public(got, a) == old
for bad in ({}, [], {**new, "tested": {}}, {k: v for k, v in new.items() if k != "account"}, {**new, "account": -1}, {**new, "account": "3000"}, {**new, "risk_usd": float("nan")}, {**new, "account": True}, {**new, "free_orders": 1}, {**new, "id": "x"}, {**new, "id": 5}):
    try: set_rules.check(bad)
    except ValueError as e: assert "3000" not in str(e); continue
    raise AssertionError(bad)
box = M.seal({k: new[k] for k in set_rules.OWN}); assert "2500" not in box and M.unseal(box)["account"] == 2500; os.environ["TELEGRAM_BOT_TOKEN"] = "another"
try: M.unseal(box); raise AssertionError("opened with another token")
except ValueError: pass
M.RULES.update({k: v for k, v in new.items() if k != "id"}); assert M.money("stock") == (2500, 37.5) and M.money("crypto") == (700, 7) and M.size("stock", 100, 97) == 11 and abs(M.size("crypto", 100, 90) - 7 / 10.19) < 1e-6 and M.size("crypto", 100, 99.9) < 7

# 9. the same messages on his phone. The encryption gives exactly the example of RFC 8291 (section 5)
assert P.b64(P.encrypt("When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4", "BTBZMqHH6r4Tts7J_aSIgg", P.private("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"),
    P.un64("DGv6ra1nlYgDCS1FRnbzlw"))) == "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
phone, tele, answer, down = [], [], [201], [False]; P.FILE, P.encrypt = tmp + "/monitor/push.json", lambda text, *keys: text.encode()
def urlopen(r, timeout=0):
    if "telegram" in r.full_url:
        if down[0]: raise OSError("502")
        tele.append(urllib.parse.parse_qs(r.data.decode())["text"][0]); return io.BytesIO(b"{}")
    phone.append({**json.loads(r.data)["notification"], **r.headers})
    if answer[0] != 201: raise P.urllib.error.HTTPError(r.full_url, answer[0], "", {}, io.BytesIO(b"no"))
    return types.SimpleNamespace(status=201)
P.urllib.request.urlopen = urlopen; P.time = types.SimpleNamespace(time=lambda: NOW[0].timestamp(), sleep=lambda x: None); M.time = P.time; M._send = send_; M.UNSENT.clear()
os.environ.update(TELEGRAM_CHAT_ID="1", GITHUB_EVENT_PATH=tmp + "/event.json"); shown = lambda: json.load(open(P.FILE))
def connect(device=None):
    json.dump({"inputs": device and {"device": json.dumps(device)}}, open(tmp + "/event.json", "w"))
    try: P.main()
    except SystemExit as e: return str(e)
his = {"id": "0123456789abcdef", "endpoint": "https://web.push.apple.com/secret", "p256dh": "x", "auth": "y"}
connect(); first = open(P.FILE).read(); connect(); assert open(P.FILE).read() == first and shown()["devices"] == [] and len(P.un64(shown()["key"])) == 65   # the keys are made once
answer[0] = 403; assert "not saved" in connect(his) and shown()["devices"] == [] and "not a device" in connect({**his, "endpoint": "http://a"}) and "not a device" in connect({"id": his["id"]})
answer[0] = 201; phone.clear(); assert connect(his) is None and shown()["devices"] == [his["id"]] and "secret" not in open(P.FILE).read() and [x["navigate"] for x in phone] == [M.SITE]
# our signature: by the key that the site connected the device with, for Apple only, and for less than a day
t_, k_ = phone[0]["Authorization"][len("vapid t="):].split(", k="); head_, body_, sig = t_.split("."); sig = P.un64(sig); claims = json.loads(P.un64(body_)); assert k_ == shown()["key"] == P.b64(P.public(P.private(P.load()["private"])))
P.private(P.load()["private"]).public_key().verify(P.utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), f"{head_}.{body_}".encode(), P.ec.ECDSA(P.hashes.SHA256()))
assert claims["aud"] == "https://web.push.apple.com" and claims["sub"] == M.SITE and 0 < claims["exp"] - NOW[0].timestamp() < 86400
# Telegram doesn't answer: the phone gets the message right away, and only once
phone.clear(); down[0] = True; send_(f"🟢 TSLA: להיכנס עכשיו\nסטופ 97\n{M.SITE}#TSLA"); assert tele == [] and len(M.UNSENT) == 1
late = M.UNSENT[:]; M.UNSENT.clear(); down[0] = False; M.NOW = late[0]["t"] + 60; M.send_again(late); assert len(tele) == 1 and [(x["title"], x["body"], x["navigate"], x["Ttl"]) for x in phone] == [("\u200f🟢 TSLA: להיכנס עכשיו", "\u200fסטופ 97", M.SITE + "#TSLA", "1800")], (tele, phone)
# a push server that is down changes nothing; a phone that is gone leaves the list; and whatever breaks there, Telegram gets the message
for answer[0], left in ((503, 1), (410, 0)): send_("⛔ TSLA: לצאת עכשיו"); assert len(shown()["devices"]) == left
P.load = lambda: 1 / 0; send_("⛔ TSLA: לצאת עכשיו"); assert len(tele) == 4

# 10. his own price alerts. The day goes 100 -> 98 -> 106 -> 105 for the stock (down for a quarter of the day, then up), and 40000 -> 39000 -> 41000 -> 40500 for the coin
start(); M._send = SENT.append; os.environ["TELEGRAM_BOT_TOKEN"] = "made-up"; M.RULES.update(OWN); day = dt.date(2026, 11, 11); FEED["TSLA"] = {**{d: flat(100) for d in days}, day: (100, 106, 98, 105)}
for d in (day, dt.date(2026, 11, 14)): FEED["BTC"][d] = (40000, 41000, 39000, 40500)
theirs = P.ec.generate_private_key(P.P256); A.WORKER = P.b64(P.public(theirs)); told = lambda: [x for x in SENT if x[0] == "⏰"]; name = lambda n: f"{n:016x}"
def alert(n, key, dir, price, at, **k): return {"id": name(n), "key": key, "kind": "crypto" if key == "BTC" else "stock", "dir": dir, "price": price, "at": dt.datetime.fromisoformat(at).replace(tzinfo=NY).timestamp(), **k}
def tell(on=(), gone=()):
    json.dump({"inputs": {"alerts": json.dumps({"on": list(on), "gone": [name(n) for n in gone]})}}, open(os.environ["GITHUB_EVENT_PATH"], "w"))
    try: A.main()
    except SystemExit as e: return str(e)
ids = lambda: [int(i, 16) for i in json.load(open(M.ALERTS))["ids"]]
def opened():   # what the Worker does with it
    you, nonce, box = map(P.un64, json.load(open(M.ALERTS))["worker"].split(".")); key = theirs.exchange(P.ec.ECDH(), P.ec.EllipticCurvePublicKey.from_encoded_point(P.P256, you))
    return json.loads(P.AESGCM(key).decrypt(nonce, box, None))
up, low, before_, both = alert(1, "TSLA", "up", 104, "2026-11-11T09:00"), alert(2, "TSLA", "down", 98.5, "2026-11-11T09:00"), alert(3, "TSLA", "down", 98.5, "2026-11-11T13:00"), alert(4, "BTC", "up", 40800, "2026-11-10T19:00")
assert tell([up, low]) is None and ids() == [1, 2] and [a["price"] for a in opened()] == [104, 98.5] and not any(w in open(M.ALERTS).read() for w in ("TSLA", "104", "98.5"))
walk("2026-11-11T09:30", "2026-11-11T13:45", M.main); assert len(told()) == 2, SENT
assert told()[0].startswith("⏰ TSLA: הגיע למחיר שקבעת\nירד מתחת ל-98.50 ב-") and "עלה מעל 104.00 ב-" in told()[1] and told()[1].endswith("#TSLA") and "104" not in told()[1].split("\n")[0], told()
assert set(json.load(open(M.STATE))["_rang"]) == {name(1), name(2)}; walk("2026-11-11T14:00", "2026-11-11T16:30", D.main); assert set(json.load(open(M.STATE))["_rang"]) == {name(1), name(2)}   # dips.py keeps it
# another device adds its own and knows nothing of these: nothing is lost and nothing rings again. What was reached before he asked doesn't count
assert tell([before_, both]) is None and ids() == [1, 2, 3, 4]; walk("2026-11-11T14:00", "2026-11-11T19:00", M.main); assert len(told()) == 1 and "BTC" in told()[0] and "40,800" in told()[0], told()
# he deleted one, and the site has seen that the others rang: they leave, also if a device that doesn't know it yet sends them again
assert tell(gone=[1, 2, 3, 4]) is None and ids() == [] and tell([up, both]) is None and ids() == []; walk("2026-11-11T19:15", "2026-11-11T19:30", M.main); assert told() == [] and "_rang" not in json.load(open(M.STATE))
# on Shabbat it waits, and he hears after it
assert tell([alert(5, "BTC", "down", 39500, "2026-11-13T12:00")]) is None; walk("2026-11-13T19:00", "2026-11-14T08:00", M.main); assert told() and S()["_queue"][0]["text"][0] == "⏰" and "39,500" not in open(M.STATE).read()
walk("2026-11-14T11:00", "2026-11-14T13:00", M.main); assert [x.split("\n")[1][0] for x in SENT if "39,500" in x] == ["⏰"], SENT
# a message that is not from the site changes nothing. Without prices the rest of the run goes on, and nothing is lost
ok_ = open(M.ALERTS).read()
for bad in ({**up, "price": "5"}, {**up, "price": float("nan")}, {**up, "key": "A B"}, {**up, "more": 1}, {**up, "id": "x"}, {**up, "dir": "left"}, 5): assert "not changed" in tell([bad])
assert open(M.ALERTS).read() == ok_ and tell() is None and ids() == [5]   # and an empty one keeps what is there
assert tell([alert(6, "TSLA", "up", 100.4, "2026-11-16T09:00")]) is None; real_get, M.get = M.get, lambda url: 1 / 0; walk("2026-11-16T12:00", "2026-11-16T12:15", M.main); assert told() == []; M.get = real_get
walk("2026-11-16T14:00", "2026-11-16T14:15", M.main); assert len(told()) == 1 and "100.40" in told()[0], SENT
print("all checks passed")
