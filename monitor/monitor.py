#!/usr/bin/env python3
"""
Watches the scenarios in analysis/*.json and sends alerts, to Telegram and as notifications on his phone (push.py):
  👀 price is getting close to an entry trigger
  🟢 entry trigger fired (a candle CLOSED beyond the level on the scenario's timeframe)
     ...unless breakouts on that candle size lost money in the test or did no better than a random stock (rules.json: tested, random; since
     25 Dec 2026 that is all of them, so only the dip rule in dips.py is approved), the price already ran more than FRESH_R x risk past it, the reward:risk after commissions is below RULES.min_reward_risk, the company reports within two weeks
     (a long-term plan only gets a warning) or has reported since the analysis (monitor/events.py), or the US market is closed
     (🟡 "don't enter now"; 🟢 later, if the price is a good entry and the market is open)
  🎯 the plan's target was reached  /  ⛔ the stop was hit  (trades he was told to enter; "if you entered" for plans that are not approved)
  🔴 bearish scenario fired (exit warning for something he holds; an approved trade keeps its own stop and target)
  ⚪ scenario cancelled before it triggered
  ⏰ a price that he asked for himself, in the price alerts of the site (set_alerts.py)
A plan is followed only while its analysis is the newest one and not too old (MAX_AGE_H, the same as on the site).

Runs from .github/workflows/monitor.yml, started by a Cloudflare Worker (cloudflare/alerts-cron.js) every 15 minutes, and within
a minute when an open plan reaches its stop, a target or a price that is good to enter again,
with GitHub's own schedule as a slower backup. Runs never overlap (concurrency group) and always read the newest state.
Shabbat / Yom Tov: alerts are queued and sent after havdalah; queued "enter now" alerts are re-checked against
the live price first (⏸ if it's no longer a good entry), and heads-ups from Shabbat are dropped.
Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Without them it only prints and saves nothing (dry run).
State: monitor/state.json (committed back by the workflow when it changes). monitor/dips.py runs after this file and keeps
its own trades there too, under "DIP|".
Private: this repository and its logs are public. His amounts (monitor/settings.json), the quantities and the messages that wait are
sealed with the bot's token (seal), the journal has only R, and the log shows only the first line of a message.
Scores (monitor/journal.json): success = money left after commissions. "ok" marks the trades he was told to enter: they are
held to the approved target ("tgt") or to the stop, because moving the stop or selling early did worse in the test.
"""
import json, os, subprocess, sys, time, glob, math, urllib.request, urllib.parse, datetime as dt
from zoneinfo import ZoneInfo
import events

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "monitor", "state.json")
SITE = "https://reuven20202.github.io/trading-chart/"
NOW = time.time()
TF_SEC = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
TF_HE = {"15m": "15 דקות", "1h": "שעה", "4h": "4 שעות", "1d": "יומי"}
NY = ZoneInfo("America/New_York")
NEAR_PCT = 0.6  # heads-up when within this % of the trigger
MAX_AGE_H = {"15m": 24, "1h": 24, "4h": 120, "1d": 336}   # after this an analysis is too old to act on (the same list in app.js)
EVENTS = {}     # {symbol: next report, headlines}, filled in main()


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def fmt(p):
    return f"{p:,.0f}" if p >= 1000 else f"{p:,.2f}" if p >= 1 else f"{p:.6g}" if p >= 1e-4 else f"{p:.10f}".rstrip("0")   # PEPE: 0.00000398, not 3.98e-06


# ---------- data ----------
def crypto_data(sym, tf):
    """Closed candles, 15-minute highs and lows, the price now, and whether the market is open."""
    base = "https://data-api.binance.vision/api/v3/klines"
    k = get(f"{base}?symbol={sym}USDT&interval={tf}&limit=8")
    closed = [{"t": x[0] / 1000, "close": float(x[4])} for x in k if x[6] / 1000 < NOW]
    m = get(f"{base}?symbol={sym}USDT&interval=15m&limit=200")
    bars = [{"t": x[0] / 1000, "open": float(x[1]), "high": float(x[2]), "low": float(x[3])} for x in m]
    return closed, bars, float(m[-1][4]), True


def stock_data(sym, tf):
    q = urllib.parse.quote(sym)
    iv, bar = ("15m", 900) if tf == "15m" else ("60m", 1800)  # hourly candles start at 9:30, so the day's last one is half an hour
    j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval={iv}&range=5d")["chart"]["result"][0]
    meta = j["meta"]; ts = j["timestamp"]; qq = j["indicators"]["quote"][0]
    bars = [{"t": t, "open": o, "high": h, "low": l, "close": c} for t, o, h, l, c in zip(ts, qq["open"], qq["high"], qq["low"], qq["close"]) if None not in (o, h, l, c)]
    price = meta.get("regularMarketPrice") or bars[-1]["close"]
    reg = meta.get("currentTradingPeriod", {}).get("regular", {})
    ny = lambda t: dt.datetime.fromtimestamp(t, NY).date()
    official = {}
    if tf == "1d":
        # Yahoo often publishes a finished day late, as a row with no close. The day must not disappear: its last hourly close is used
        d = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval=1d&range=10d")["chart"]["result"][0]
        official = {ny(t): c for t, c in zip(d["timestamp"], d["indicators"]["quote"][0]["close"]) if c is not None}
    days, step, closed = {}, TF_SEC.get(tf, 14400), []
    for b in bars: days.setdefault(ny(b["t"]), []).append(b)
    for day, g in sorted(days.items()):
        end = reg.get("end", NOW + 1) if day == ny(reg.get("start", NOW)) else g[-1]["t"] + bar
        groups = {}   # candles start at the opening bell (09:30 New York), like on the chart, and the last one ends with the session
        for b in g: groups.setdefault(int(g[0]["t"] + (b["t"] - g[0]["t"]) // step * step), []).append(b)
        for k, x in sorted(groups.items()):
            e = min(k + step, end)
            if NOW >= e: closed.append({"t": e - step, "close": official.get(day, x[-1]["close"])})
    # open = the session is on and the price is already from it: in the first seconds Yahoo still shows yesterday's close
    return closed, bars, float(price), reg.get("start", 0) <= NOW < reg.get("end", 0) and meta.get("regularMarketTime", 0) >= reg["start"]


# ---------- his amounts, unreadable to anyone without the bot's token ----------
def _openssl(text, *how):
    r = subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-a", "-A", "-pass", "env:TELEGRAM_BOT_TOKEN", *how], input=text.encode(), capture_output=True)
    if r.returncode: raise ValueError("cannot seal or open: is TELEGRAM_BOT_TOKEN the one it was sealed with?")
    return r.stdout.decode()

def seal(x): return _openssl(json.dumps(x), "-salt")
def unseal(text): return json.loads(_openssl(text, "-d"))


# ---------- sizing (his settings on the site, written by set_rules.py whenever he saves them: rules.json, and his amounts in settings.json) ----------
RULES = {"account": 1000, "risk_usd": 20, "stock_commission_per_share": 0.01, "stock_commission_min": 1.5, "free_orders": False, "crypto_fee_pct_per_side": 0.1,
         "max_consecutive_losses": 2, "pause_hours_after_streak": 24, "max_weekly_loss_usd": 60}
MINE = True   # False: his amounts could not be read, so the ones above are used, and a message with a quantity says so
try:
    RULES.update(json.load(open(os.path.join(ROOT, "rules.json"))))
    RULES.update(unseal(json.load(open(os.path.join(ROOT, "monitor", "settings.json")))["sealed"]))
except Exception as e:
    MINE = False; print("his amounts could not be read:", e)

MIN_RR = float(RULES.get("min_reward_risk", 2))
TEST_RISK = RULES.get("tested_risk_usd", 20)   # the averages in rules.json: tested were measured with this risk, whatever his is now

def money(kind):
    """(account, dollars at risk in one trade). Coins can have their own, as in the site's settings."""
    return tuple(RULES.get("crypto_" + k, RULES[k]) if kind == "crypto" else RULES[k] for k in ("account", "risk_usd"))

def stock_fee(q, free=None):
    """One order (buy or sell). free: whether the trade was approved without commission, or None = as he pays now."""
    if RULES["free_orders"] if free is None else free: return 0
    return max(RULES["stock_commission_min"], RULES["stock_commission_per_share"] * q)

def size(kind, E, S):
    """Quantity that risks at most his risk at the stop, fees included, capped by the account."""
    if S <= 0 or S >= E: return 0
    account, risk = money(kind)
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        q = risk / ((E - S) + (E + S) * f)
        q = min(q, account / (E * (1 + f)))
        return math.floor(q * 1e6) / 1e6
    q = min(math.floor((risk - 2 * stock_fee(0)) / (E - S)), math.floor(account / E))
    while q > 0 and ((E - S) * q + 2 * stock_fee(q) > risk + 1e-9 or E * q + stock_fee(q) > account): q -= 1
    return max(0, q)

def coin_qty(sym, q, price):
    """The quantity Binance accepts: rounded down to the digits it allows, or 0 if the order is under its minimum. The same as coinQty in app.js."""
    b = RULES.get("binance", {}); k = 10 ** b.get("decimals", {}).get(sym, 6); q = math.floor(q * k + 1e-9) / k
    return q if q * price >= (1 if sym in b.get("min_usd_1", []) else b.get("min_usd", 5)) else 0

def pnl(kind, q, E, X, free=None):
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        return (X - E) * q - (E + X) * q * f
    return (X - E) * q - 2 * stock_fee(q, free)

def dip_average(kind, free):
    """The dip rule's average a trade in the test, at his risk and after the commission he pays (inside the risk). The same as dipAverage in app.js."""
    t = RULES.get("tested", {}).get("dip", {}).get(kind); risk = money(kind)[1]; fee = 0 if free or kind == "crypto" else 2 * RULES["stock_commission_min"]
    return t[2] / TEST_RISK * (risk - fee) - fee if t else 0

def dip_pays(kind, free):
    """Is something worth having left after the commission: 5 cents on every dollar of risk."""
    return dip_average(kind, free) >= .05 * money(kind)[1]

def was_free(J):
    """An approved trade keeps the commission it was approved with."""
    return bool(J and J.get("free"))

def tested(c):
    """What breakouts like this one did in the past: [trades, success %, average $, average $ with the paid commission], or None."""
    return RULES.get("tested", {}).get(c["kind"], {}).get(c["entry_tf"])

def average(t):
    """The test's average that fits how he pays now: stocks also have one with the commission."""
    return t[3] if len(t) > 3 and not RULES["free_orders"] else t[2]

def rival(c):
    """[success %, average $] of a random stock or coin bought on the same day with the same orders, or None where that was not measured."""
    return RULES.get("random", {}).get(c["kind"], {}).get(c["entry_tf"])

def losing(c):
    """This kind of breakout lost money in the test, or did no better than a random stock, so it is not approved."""
    t, r = tested(c), rival(c)
    return bool(RULES.get("only_tested_winners") and t and (average(t) <= 0 or r and t[2] <= r[1]))

def report_block(c):
    """Why the company's reports rule out an entry now, or "". A day trade only stays away from the day of the report, and a long-term plan only
    gets a warning: there is always a report ahead."""
    e = EVENTS.get(c["key"])
    if c["kind"] != "stock" or not e: return ""
    if events.last_report(e) > dt.datetime.fromisoformat(c["published"]).timestamp(): return "פורסם דוח כספי אחרי הניתוח, ולכן צריך ניתוח חדש"
    d = events.days_to_report(e)
    if d is None or d > {"day": 0, "long": -1}.get(c.get("style"), RULES.get("report_days_swing", 14)): return ""
    return f"דוח כספי ב-{events.report_text(e)}. לא נכנסים כל כך קרוב לדוח"

def style_of(a):
    return a.get("style") or ("long" if "טווח ארוך" in a.get("headline", "") else "day" if "מסחר יומי" in a.get("headline", "") else "swing")

def best_target(kind, E, S, targets):
    """(target, reward:risk after commissions, quantity) at entry E. Same choice as the site's answer card (bestTarget in
    app.js): of the first two targets, the first that meets the minimum, else the better one. (None, None, q) if none."""
    T = sorted(t for t in targets if t > E)[:2]
    q = size(kind, E, S)
    if not T or not q: return None, None, q
    L = [(t, pnl(kind, q, E, t) / -pnl(kind, q, E, S), q) for t in T]
    return next((x for x in L if x[1] >= MIN_RR), max(L, key=lambda x: x[1]))

def max_entry(kind, S, targets, hi):
    """Highest entry price, up to hi, that still meets the minimum reward:risk (rounded down), or None."""
    good = lambda e: (best_target(kind, e, S, targets)[1] or 0) >= MIN_RR
    if not S or hi <= S: return None
    lo = hi
    if not good(hi):
        lo = S + (hi - S) * 0.02
        if not good(lo): return None
        for _ in range(40):
            m = (lo + hi) / 2
            if good(m): lo = m
            else: hi = m
    k = 1 if lo >= 1000 else 100 if lo >= 1 else 1e6
    return math.floor(lo * k) / k

def blink_order(st, t):
    """Stocks: (limit price, quantity) to type in Blink for target t, the same as on the site's answer card (blinkOrder in app.js): the
    highest price that still fits his rules, and a quantity that keeps his risk even if the order is filled exactly there."""
    c = st["sc"]; S, P = c["stop"], st.get("trig_price", c["entry"])
    lim = max_entry("stock", S, [t], P + FRESH_R * (P - S))
    return lim, size("stock", lim, S)

def usd(v):
    return f"\u200e{'+' if v >= 0 else '-'}${abs(v):,.2f}"   # the mark keeps the sign on the left of the number in Hebrew text

def qty_txt(kind, q):
    return f"{q:.6f}".rstrip("0").rstrip(".") if kind == "crypto" else f"{int(q)} מניות" if q != 1 else "מניה אחת"


# ---------- Shabbat (Rehovot): no messages from candle lighting Friday until 40 min after sunset Saturday ----------
LAT, LON, IL = 31.894, 34.811, ZoneInfo("Asia/Jerusalem")

def sunset(d):
    """Approximate local sunset (NOAA algorithm) for date d in Rehovot, as an aware datetime."""
    n = d.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g)
    lat = math.radians(LAT)
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(lat) * math.cos(dec)) - math.tan(lat) * math.tan(dec)))
    utc_min = 720 - 4 * (LON - ha) - eqt
    return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=utc_min)

_HEB = None
def hebcal_windows():
    """Candle-lighting -> havdalah windows (Shabbat and Yom Tov) for this week and next, from Hebcal."""
    global _HEB
    if _HEB is not None: return _HEB
    _HEB = []
    try:
        items = []
        for d in (0, 7):
            day = (dt.datetime.now(IL) + dt.timedelta(days=d)).date()
            j = get(f"https://www.hebcal.com/shabbat?cfg=json&latitude={LAT}&longitude={LON}&tzid=Asia/Jerusalem&b=30&M=on&i=on&gy={day.year}&gm={day.month}&gd={day.day}")
            items += [x for x in j.get("items", []) if x.get("category") in ("candles", "havdalah")]
        items = sorted({x["date"]: x for x in items}.values(), key=lambda x: x["date"])
        start = None
        for x in items:
            t = dt.datetime.fromisoformat(x["date"])
            if x["category"] == "candles" and start is None: start = t
            elif x["category"] == "havdalah" and start is not None:
                _HEB.append((start, t + dt.timedelta(minutes=10))); start = None
    except Exception as e:
        print("hebcal unavailable, using own Shabbat times:", type(e).__name__)
    return _HEB

def is_shabbat(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    w = hebcal_windows()
    if w:
        return any(a <= now < b for a, b in w)
    return _own_shabbat(now)

def _own_shabbat(now):
    loc = now.astimezone(IL)
    wd = loc.weekday()  # Mon=0 .. Fri=4, Sat=5
    if wd == 4:
        return now >= sunset(loc.date()) - dt.timedelta(minutes=30)   # candle lighting margin
    if wd == 5:
        return now < sunset(loc.date()) + dt.timedelta(minutes=50)    # after havdalah
    return False

QUEUE = []    # messages that wait for the end of Shabbat
UNSENT = []   # messages Telegram did not take: the next run sends them again


# ---------- telegram ----------
def send(text, sid=None, typ="info"):
    """Send now, or queue it for after Shabbat / Yom Tov.
    typ: entry (long entry), near (heads-up), target, stop, exit_warn (bearish), cancel, info."""
    if is_shabbat():
        print("SHABBAT, queued:", text.split("\n")[0])
        QUEUE.append({"text": text, "sid": sid, "type": typ, "t": NOW})
        return
    _send(text)


def _send(text, since=None):
    """Send now, to his phone and to Telegram. Telegram doesn't answer sometimes: three tries, and then the message waits in the state for the next run (since = when it was first tried)."""
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat or "--dry" in sys.argv: return print("ALERT:\n" + text + "\n")
    print("ALERT:", text.split("\n")[0])
    if not since:   # a message that waited for Telegram was on the phone the first time
        try: import push; push.send(text)
        except Exception as e: print("push failed:", type(e).__name__)   # Telegram gets it anyway
    late = f"📨 נשלח באיחור, מ-{dt.datetime.fromtimestamp(since, IL).strftime('%d/%m %H:%M')}:\n" if since else ""
    data = urllib.parse.urlencode({"chat_id": chat, "text": late + text, "disable_web_page_preview": "true"}).encode()
    for wait in () if UNSENT else (2, 5, 0):   # once one message failed, the rest of this run waits too
        try: return urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=20)
        except Exception as e: print("telegram send failed:", type(e).__name__); time.sleep(wait)
    UNSENT.append({"text": text, "t": since or NOW})

def send_again(unsent):
    """What an earlier run could not send. After two days it is only history."""
    for m in unsent:
        if NOW - m["t"] < 2 * 86400: _send(m["text"], m["t"])


def discipline_pause(journal):
    """Losing streak / weekly loss over the approved trades, or None. Only a reminder in the entry alert: which ones he really took
    is known only in his browser, so the site's "enter or not" card (myPause in app.js) decides the real break."""
    closed = sorted([j for j in journal if j.get("outcome") in ("win", "loss") and j.get("ok") and j.get("closed")],
                    key=lambda j: j["closed"])
    streak, last_close = 0, None
    for j in reversed(closed):
        if j["outcome"] != "loss": break
        streak += 1; last_close = last_close or j["closed"]
    n = int(RULES.get("max_consecutive_losses", 2))
    if n and streak >= n and last_close:
        until = dt.datetime.fromisoformat(last_close) + dt.timedelta(hours=float(RULES.get("pause_hours_after_streak", 24)))
        if dt.datetime.now(dt.timezone.utc) < until:
            return f"{streak} הפסדים ברצף. הפסקה עד {until.astimezone(IL).strftime('%d/%m %H:%M')}"
    loc = dt.datetime.now(IL)
    week_start = (loc - dt.timedelta(days=(loc.weekday() + 1) % 7)).replace(hour=0, minute=0, second=0, microsecond=0)
    wk = sum((j.get("R") or 0) * money(j["kind"])[1] for j in closed if dt.datetime.fromisoformat(j["closed"]) >= week_start)
    lim = float(RULES.get("max_weekly_loss_usd", 0) or 0)
    if lim and wk <= -lim:
        return f"הפסד שבועי של ${abs(wk):.0f} (המגבלה ${lim:.0f}). הפסקה עד יום ראשון"
    return None


# ---------- freshness: is "enter now" still true at the live price? ----------
FRESH_R = 0.25  # don't chase: a long entry is still OK only up to entry + 0.25 x (entry - stop)
CLOSED = "המסחר בארה\"ב סגור עכשיו"

def entry_check(st, price, is_open=True):
    """(ok, reason in Hebrew, highest price still OK for entry or None) for a triggered long scenario."""
    c = st["sc"]
    P = st.get("trig_price", c["entry"])
    S = c["stop"]
    status = st.get("status")
    if status == "stopped": return False, "הסטופ כבר נגע", None
    if status == "done": return False, "היעדים כבר הושגו", None
    if status != "triggered": return False, "התרחיש כבר לא פעיל", None
    if losing(c):
        t, r, one = tested(c), rival(c), "מטבע" if c["kind"] == "crypto" else "מניה"
        if r and t[2] <= r[1]: return False, f"פריצות בנר {TF_HE.get(c['entry_tf'], c['entry_tf'])} הן ללימוד בלבד: בבדיקה " + (f"הן לא הצליחו יותר מ{one} שנבחר{'' if one == 'מטבע' else 'ה'} בהגרלה"
                                       if (c.get("past") or {}).get("all") else f"{t[1]}% מהן הצליחו, ו{one} בהגרלה באותו יום {r[0]}%"), None   # with its own numbers (plan_success) these would only confuse
        return False, f"פריצות בנר {TF_HE.get(c['entry_tf'], c['entry_tf'])} הפסידו בבדיקה{' כשמשלמים עמלה' if average(t) != t[2] else ''}: {t[1]}% הצלחה, {usd(average(t))} לעסקה", None
    if report_block(c): return False, report_block(c), None
    if st.get("hit"): return False, f"היעד הראשון ({fmt(st['hit'][0])}) כבר הושג", None
    if S and price <= S: return False, f"המחיר עכשיו {fmt(price)}, כבר בסטופ ({fmt(S)}) או מתחתיו", None
    limit = P + FRESH_R * (P - S) if S and S < P else P * 1.01
    if price > limit:
        return False, f"המחיר כבר {fmt(price)}, רחוק מדי מנקודת הכניסה", max_entry(c["kind"], S, c["targets"], limit)
    # his own rule: enough reward for the risk, after commissions, at the price he would really pay
    cap = max_entry(c["kind"], S, c["targets"], limit)
    _, rr, q = best_target(c["kind"], price, S, c["targets"])
    if not q: return False, f"גם יחידה אחת מסכנת יותר מ-${money(c['kind'])[1]:.0f}", cap
    if rr is None: return False, "אין יעד מעל המחיר הזה", cap
    if rr <= 0: return False, "העמלות אוכלות את כל הרווח האפשרי", cap
    if rr < MIN_RR: return False, f"על כל $1 סיכון הרווח האפשרי הוא רק ${rr:.2f} (המינימום שלך ${MIN_RR:g})", cap
    if not is_open: return False, CLOSED, cap
    return True, "", cap


def approve(st, J, price):
    """He is told to enter now: from here on it is a real trade, scored from this price to the approved target or the stop."""
    c = st["sc"]; stock = c["kind"] == "stock"
    t, _, q = best_target(c["kind"], price, c["stop"], c["targets"])
    if stock: q = blink_order(st, t)[1]
    st.update(in_price=price, tgt=t, qty=q)
    st.pop("stale", None); st.pop("limit", None)
    if J: J.update(ok=True, triggered=iso(NOW), entry=price, tgt=t, qty=q, **({"free": bool(RULES["free_orders"])} if stock else {}))


def entry_text(st, price, lim, head):
    """The whole trade in one message: the same numbers as the site's answer card."""
    c = st["sc"]; k, S = c["kind"], c["stop"]
    t, _, q = best_target(k, price, S, c["targets"])
    if k == "stock":
        L, q = blink_order(st, t)
        order = [f"המחיר עכשיו: {fmt(price)}", "הפקודות בבלינק, לפי הסדר:", f"1. קנייה מסוג Limit, כמות {q}, מחיר {fmt(L)}$",
                 f"2. מיד אחרי שנקנתה: Take Profit / Stop, כמות {q}, רווח {fmt(t)}$, סטופ {fmt(S)}$", "3. לא נקנתה היום? בטל אותה. בבלינק היא נשארת פתוחה עד 90 יום",
                 f"הפסד אפשרי: {usd(pnl(k, q, L, S))}, רווח אפשרי: {usd(pnl(k, q, L, t))}"]
    else:
        order = [f"קנייה: {fmt(price)}" + (f", לא מעל {fmt(lim)}" if lim else ""), f"כמות: {qty_txt(k, q)}",
                 f"סטופ: {fmt(S)} ({usd(pnl(k, q, price, S))})", f"יעד: {fmt(t)} ({usd(pnl(k, q, price, t))})"]
    lines = [head, *order, "מוכרים רק ביעד" + (", בסטופ, או יום לפני דוח כספי (תקבל הודעה). את הסטופ והיעד לא מזיזים" if k == "stock" and c.get("style", "swing") == "swing" else " או בסטופ, ולא מזיזים אותם בדרך")]
    n = tested(c)
    if n: lines.append(f"בבדיקה, בסיכון של ${TEST_RISK}: {n[1]}% מהעסקאות מהסוג הזה הצליחו, {usd(n[2])} לעסקה" + (f". רק בלי עמלה: עם עמלה {usd(n[3])}" if len(n) > 3 else ""))
    e = EVENTS.get(c["key"])
    if k == "stock": lines.append(events.report_line(e, c["symbol"]))
    return "\n".join(filter(None, lines)) + events.news_text(e)


def later(why, lim, stop):
    """What has to happen before he can still enter, or nothing if it is over."""
    if not lim: return ""
    if why == CLOSED: return f"\nכשהמסחר ייפתח אבדוק שוב, ואם המחיר לא יהיה מעל {fmt(lim)} תקבל כאן הודעה להיכנס"
    return f"\nכניסה רק אם המחיר יחזור עד {fmt(lim)}, סטופ {fmt(stop)}"


def plan_success(c):
    """How often this very plan succeeded in the past (publish.py writes it into the analysis): on the same symbol, and the same stop and target
    everywhere. He asked to see it next to "don't enter", because he may decide to enter. The same as ownPast in app.js."""
    p, stock = c.get("past"), c["kind"] == "stock"
    if not p: return ""
    win = p.get("win" if not stock or RULES["free_orders"] else "win_paid")
    text = f"\n📊 אחוז ההצלחה של הניתוח שלך:\n• ב-{c['key']}: " + (f"{win}%, מתוך {p['n']} פעמים דומות" if p["n"] else "עוד לא היה מקרה דומה")
    if p.get("all"): text += f"\n• {'אותה תוכנית בכל מניות S&P 500' if stock else 'אותה תוכנית ב-14 מטבעות'}: {p['all']}%. על המספר הזה אפשר לסמוך יותר: " + (
        "בבדיקה, מניה עם עבר טוב לא הצליחה יותר בעסקה הבאה" if stock else "הוא מבוסס על הרבה יותר עסקאות")
    return text


def if_he_enters(c, st):
    """The end of a message about a plan that is not approved: what he needs if he enters anyway. The exits are sent too (main, before_report in dips.py)."""
    block = report_block(c) if losing(c) else ""   # when the kind itself is approved, the report is already the reason he got
    report = f"⚠️ {block}" if block else events.report_line(EVENTS.get(c["key"]), c["symbol"]) if c["kind"] == "stock" else ""
    return f"\nנכנס בכל זאת? שים מיד סטופ {fmt(c['stop'])}" + (f" ויעד {fmt(st['tgt'])}. אודיע לך כשהמחיר יגיע לאחד מהם" if st["tgt"] else ". אודיע לך אם המחיר יגיע אליו") + (f"\n{report}" if report else "")


def data_for(c, cache):
    k = (c["key"], c["entry_tf"])
    if k not in cache:
        cache[k] = crypto_data(c["key"], c["entry_tf"]) if c["kind"] == "crypto" else stock_data(c["symbol"], c["entry_tf"])
    return cache[k]


def release_queue(queued, state, journal, cache):
    """After Shabbat: send what was queued, re-checking every "enter now" against the live price."""
    began = {q.get("sid") for q in queued if isinstance(q, dict) and q.get("type") in ("entry", "study")}
    def old(q):   # says nothing now: a heads-up from yesterday, a plan for learning that began and ended on Shabbat, or the end of an entry that is summed up below
        typ, sid = q.get("type"), q.get("sid")
        return typ == "near" or typ in ("target", "stop") and sid in began or typ == "study" and (state.get(sid) or {}).get("status") != "triggered"
    queued = [q for q in queued if not isinstance(q, dict) or not old(q)]
    if queued: _send("📬 שבוע טוב! מה שקרה בשבת / בחג:")
    for q in queued:
        if not isinstance(q, dict):  # old format (plain text)
            _send(q); continue
        when = dt.datetime.fromtimestamp(q.get("t", NOW), IL).strftime("%d/%m %H:%M")
        sid, typ = q.get("sid"), q.get("type", "info")
        if typ != "entry":
            _send(f"🕯 מהשבת ({when}):\n{q['text']}"); continue
        st = state.get(sid)
        if not st or "sc" not in st:
            print("queued entry with no state, dropped:", sid); continue
        c = st["sc"]; link = f"{SITE}#{c['key']}"
        try:
            price, is_open = data_for(c, cache)[2:]
        except Exception as e:
            print(f"{c['key']}: data error {type(e).__name__}")
            _send(f"🕯 מהשבת ({when}):\n{q['text']}\n⚠️ לא הצלחתי לבדוק את המחיר עכשיו. בדוק בגרף לפני כניסה"); continue
        ok, why, lim = entry_check(st, price, is_open)
        if ok:
            _send(entry_text(st, price, lim, f"🟢 {c['key']}: להיכנס עכשיו\nהאישור הגיע בשבת ({when}), ועדיין רלוונטי") + f"\n{link}")
            approve(st, jget(journal, sid), price)
        else:
            st["stale"] = True
            _send(f"⏸ {c['key']}: האישור הגיע בשבת ({when}), אבל לא להיכנס עכשיו\n{why}{later(why, lim, c['stop'])}\n{link}")


# ---------- journal (scorecard) ----------
JOURNAL = os.path.join(ROOT, "monitor", "journal.json")
DIPS = os.path.join(ROOT, "monitor", "dip.json")

def jget(journal, jid):
    return next((j for j in journal if j["id"] == jid), None)

def read():
    """The saved state and journal, with what is sealed (quantities, messages that wait) back in its place."""
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    journal = json.load(open(JOURNAL, encoding="utf-8")) if os.path.exists(JOURNAL) else []
    box = state.pop("_sealed", None)
    try: box = unseal(box) if box else {}
    except ValueError as e: box = {}; print("the saved quantities could not be read:", e)
    state.update({k: box[k] for k in ("_queue", "_unsent") if box.get(k)})
    for sid, st in state.items():
        if sid[0] == "_" or st.get("status") not in ("triggered", "order"): continue
        if st["sc"]["side"] == "bull": st["qty"] = box.get("qty", {}).get(sid) or st.get("qty") or size(st["sc"]["kind"], st["sc"]["entry"], st["sc"]["stop"])
        J = jget(journal, sid)
        if J and "qty" in st: J["qty"] = st["qty"]
    return state, journal

def write(state, journal):
    if not os.environ.get("TELEGRAM_BOT_TOKEN"): return print("dry run: nothing saved")
    box = {k: state[k] for k in ("_queue", "_unsent") if state.get(k)} | {"qty": {k: st["qty"] for k, st in state.items() if k[0] != "_" and st.get("qty")}}
    out = {k: {a: b for a, b in st.items() if a != "qty"} for k, st in state.items() if k[0] != "_" or k == "_rang"}
    if any(box.values()): out["_sealed"] = seal(box)
    json.dump(out, open(STATE, "w", encoding="utf-8"), indent=1, sort_keys=True)
    json.dump([{a: b for a, b in j.items() if a not in ("qty", "pnl")} for j in journal], open(JOURNAL, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="minutes")

def score(J, X):
    """Close a long trade at price X. Success = money left after commissions; R = that money against the loss planned at the stop."""
    if not J or J["outcome"] != "open": return
    k, q, P, S = J["kind"], J.get("qty") or 0, J["entry"], J["stop"]
    free = was_free(J)
    v = pnl(k, q, P, X, free) if q else X - P
    J.update(outcome="win" if v > 0 else "loss", R=round(v / -(pnl(k, q, P, S, free) if q else S - P), 2), exit=X, closed=iso(NOW),
             pnl=round(v, 2) if q else None)


# ---------- the price alerts he sets on the site ----------
ALERTS = os.path.join(ROOT, "monitor", "alerts.json")   # written by set_alerts.py

def my_alerts(): return unseal(json.load(open(ALERTS, encoding="utf-8"))["sealed"]) if os.path.exists(ALERTS) else {"on": [], "gone": []}

def minutes(kind, key):
    """The last hours in candles of one minute, [(start, high, low)], and the price now. Stocks: only the regular session."""
    if kind == "crypto":
        k = get(f"https://data-api.binance.vision/api/v3/klines?symbol={key}USDT&interval=1m&limit=1000")
        return [(x[0] / 1000, float(x[2]), float(x[3])) for x in k], float(k[-1][4])
    r = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(key.replace('.', '-'))}?interval=1m&range=5d")["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    return [(t, h, l) for t, h, l in zip(r["timestamp"], q["high"], q["low"]) if None not in (h, l)], r["meta"]["regularMarketPrice"]

def price_alerts(rang):
    """One message for each price that was reached after he asked for it. rang = {id: when he was told}: the site reads it too, and marks the alert there."""
    L, start, seen = my_alerts()["on"], time.time(), {}
    for i in set(rang) - {a["id"] for a in L}: del rang[i]   # the site has already marked it
    for a in L:
        if a["id"] in rang: continue
        if time.time() - start > 120: print("no time left for the other price alerts"); break   # the next run finds what they reached meanwhile
        k, up = a["key"], a["dir"] == "up"
        if k not in seen:
            try: seen[k] = minutes(a["kind"], k)
            except Exception as e: seen[k] = [], 0; print("no price for a price alert:", type(e).__name__)
        bars, now = seen[k]
        t = next((t for t, h, l in bars if t >= a["at"] and (h >= a["price"] if up else l <= a["price"])), None)
        if t is None: continue
        rang[a["id"]] = iso(NOW)
        # the price is not in the first line, because the public log shows that one
        send(f"⏰ {k}: הגיע למחיר שקבעת\n{'עלה מעל ' if up else 'ירד מתחת ל-'}{fmt(a['price'])} ב-{dt.datetime.fromtimestamp(t, IL):%H:%M}. בזמן ההודעה: {fmt(now)}\n{SITE}#{k}")


# ---------- main ----------
def main():
    state, journal = read()
    before = json.dumps([state, journal], sort_keys=True)
    queued, unsent, rang = state.pop("_queue", []), state.pop("_unsent", []), state.pop("_rang", {})
    if not is_shabbat(): send_again(unsent); unsent = []
    dips = {k: state.pop(k) for k in list(state) if k.startswith("DIP|")}   # monitor/dips.py follows these
    cache = {}
    analyses = [json.load(open(p, encoding="utf-8")) for p in sorted(glob.glob(os.path.join(ROOT, "analysis", "*.json"))) if not p.endswith("index.json")]

    # the next report and the headlines: of every fresh analysis, of trades he may still be in, and of what the dip rule follows or waits for
    follow = {a["key"]: a.get("symbol", a["key"]) for a in analyses if NOW - dt.datetime.fromisoformat(a["updated"]).timestamp() < 14 * 86400}
    follow |= {st["sc"]["key"]: st["sc"]["symbol"] for st in state.values() if st.get("in_price") or st.get("study")}
    dip = json.load(open(DIPS, encoding="utf-8")) if os.path.exists(DIPS) else {}
    for kind in ("stock", "crypto"):
        for x in dip.get(kind, {}).get("watch", []) + [t for t in dip.get("trades", []) if t["kind"] == kind]:
            follow[x["symbol"]] = x["symbol"].replace(".", "-") + ("-USD" if kind == "crypto" else "")
    EVENTS.clear(); EVENTS.update(events.update(events.load(), follow))
    fresh_news = lambda c: events.update(EVENTS, {c["key"]: c["symbol"]}, news_age=300)   # right before he is told to enter

    if queued and not is_shabbat():
        release_queue(queued, state, journal, cache)
        queued = []

    # scenarios from the current analyses
    live = set()
    for a in analyses:
        for i, sc in enumerate(a.get("scenarios", [])):
            if not sc.get("entry") or not sc.get("entry_op"): continue
            if NOW - dt.datetime.fromisoformat(a["updated"]).timestamp() > MAX_AGE_H.get(sc.get("entry_tf", "4h"), 120) * 3600: continue   # too old to act on
            sid = f"{a['key']}|{a['updated']}|{i}"; live.add(sid)
            if sid not in state:
                state[sid] = {"status": "waiting", "hit": [], "near": False, "sc": {
                    "key": a["key"], "kind": a.get("kind", "stock"), "symbol": a.get("symbol", a["key"]),
                    "published": a["updated"], "side": sc.get("side", "bull"), "title": sc.get("title", ""), "style": style_of(a),
                    "entry": float(sc["entry"]), "entry_op": sc["entry_op"], "entry_tf": sc.get("entry_tf", "4h"),
                    "stop": float(sc.get("stop") or 0), "targets": [float(x) for x in sc.get("targets", [])]}}
            state[sid]["sc"]["past"] = sc.get("past")

    # old or replaced analyses: waiting scenarios expire, open trades keep being followed
    for sid in list(state):
        if sid in live: continue
        st = state[sid]
        if st.get("status") == "triggered": continue
        if st.get("status") == "waiting" and "sc" in st:
            c = st["sc"]
            journal.append({"id": sid, "key": c["key"], "kind": c["kind"], "side": c["side"], "tf": c["entry_tf"], "published": c["published"],
                            "entry": c["entry"], "stop": c["stop"], "t1": (c["targets"] or [None])[0], "outcome": "expired"})
        del state[sid]

    pause = discipline_pause(journal)
    if pause: print("losses over the approved trades: a break")
    for sid, st in state.items():
        if st["status"] in ("done", "stopped", "cancelled", "sold") or "sc" not in st: continue   # sold = before a company report, by dips.py
        c = st["sc"]; key, kind, tf = c["key"], c["kind"], c["entry_tf"]
        try:
            closed, bars, price, is_open = data_for(c, cache)
        except Exception as e:
            print(f"{key}: data error {type(e).__name__}: {e}"); continue
        E, S, T, step = c["entry"], c["stop"], list(c["targets"]), TF_SEC.get(tf, 14400)
        above, bull = c["entry_op"] == "above", c["side"] == "bull"
        upd = dt.datetime.fromisoformat(c["published"]).timestamp()
        link = f"{SITE}#{key}"
        tfl = TF_HE.get(tf, tf)
        mute = bull and bool(losing(c) or report_block(c))   # not approved whatever the price does, so only one message: if it triggers, not to enter

        if st["status"] == "waiting":
            fresh = [x for x in closed if x["t"] + step > upd]
            hit = next((x for x in fresh if (x["close"] > E if above else x["close"] < E)), None)
            cancel = S and next((x for x in fresh if (x["close"] < S if above else x["close"] > S)), None)
            if hit:
                P = hit["close"]
                st.update(status="triggered", trig_t=hit["t"], trig_price=P)
                t1, _, q = best_target(kind, P, S, T) if bull else (None, None, 0)
                own = mute and (c.get("past") or {}).get("target") or 0   # the target of the success rate he gets with the message
                st["qty"], st["tgt"] = q, (own if own > P else t1 or next((t for t in T if t > P), None)) if bull else None
                J = {"id": sid, "key": key, "kind": kind, "side": c["side"], "tf": tf, "published": c["published"],
                     "triggered": iso(hit["t"] + step), "entry": P, "stop": S, "t1": (T or [None])[0], "tgt": st["tgt"],
                     "qty": q, "ok": False, "outcome": "open", **({"free": bool(RULES["free_orders"])} if kind == "stock" else {})}
                journal.append(J)
                ok, why, lim = entry_check(st, price, is_open) if bull else (True, "", None)
                if bull and is_shabbat() and not mute:
                    # he can't enter now: the message waits, and everything is checked again after Shabbat
                    send(f"🟢 {key}: נר {tfl} נסגר ב-{fmt(P)}, מעל {fmt(E)}", sid, "entry")
                elif bull and not ok:
                    st["stale"] = True
                    head = "🔔 {}: הקנייה אושרה, מחכים לפתיחת המסחר" if why == CLOSED else "🟡 {}: הטריגר הופעל, אבל לא להיכנס" + ("" if mute else " עכשיו")
                    send(f"{head.format(key)}\nנר {tfl} נסגר ב-{fmt(P)}{plan_success(c)}\n{why}{later(why, lim, S)}{if_he_enters(c, st) if mute else ''}\n{link}", sid, "study" if mute else "info")
                    st["study"] = mute
                elif bull:
                    fresh_news(c)
                    text = entry_text(st, price, lim, f"🟢 {key}: להיכנס עכשיו")
                    if pause: text += "\n⚠️ היו הפסדים בעסקאות האחרונות. אם נכנסת אליהן, בדוק באתר אם אתה בהפסקה"
                    send(f"{text}\n{link}", sid, "entry")
                    approve(st, J, price)
                else:
                    held = any(x["key"] == key and x.get("ok") and x["outcome"] == "open" for x in journal)
                    send(f"🔴 {key}: סימן ירידה\nנר {tfl} נסגר ב-{fmt(P)}, מתחת ל-{fmt(E)}\n" + ("בעסקה הפתוחה שלך ממשיכים לפי הסטופ והיעד שלה" if held else
                         "אם אתה מחזיק, זה סימן לצאת") + f"\n{link}", sid, "exit_warn")
            elif cancel:
                st["status"] = "cancelled"
                journal.append({"id": sid, "key": key, "kind": kind, "side": c["side"], "tf": tf, "published": c["published"],
                                "entry": E, "stop": S, "t1": (T or [None])[0], "outcome": "cancelled"})
                if not mute: send(f"⚪ {key}: לא להיכנס, התרחיש {'השורי' if bull else 'הדובי'} בוטל ({fmt(cancel['close'])})\n{link}", sid, "cancel")
            elif not mute and not st["near"] and abs(price / E - 1) * 100 <= NEAR_PCT:
                st["near"] = True
                rr, cap = (best_target(kind, E, S, T)[1], max_entry(kind, S, T, E)) if bull else (None, None)
                low = "" if not bull or (rr or 0) >= MIN_RR else (
                    f"\nובנוסף, רק אם המחיר חוזר אחר כך ל-{fmt(cap)} או פחות (אחרת הרווח קטן מדי לעומת הסיכון)" if cap else
                    "\nגם אז לא להיכנס: הרווח האפשרי קטן מדי לעומת הסיכון")
                send(f"👀 {key}: קרוב ל{'כניסה' if bull else 'סימן יציאה'} ({fmt(price)})\n"
                     f"{'כניסה' if bull else 'יציאה'} רק אם נר {tfl} נסגר {'מעל ' if above else 'מתחת ל-'}{fmt(E)}{low}\n{link}", sid, "near")
            continue

        # triggered: follow stop / targets on intrabar highs and lows since the trigger candle closed
        P, q = st.get("in_price", st["trig_price"]), st.get("qty", 0)
        J = jget(journal, sid)
        since = [b for b in bars if b["t"] >= st["trig_t"] + step]
        hi = max([b["high"] for b in since] + [price])
        lo = min([b["low"] for b in since] + [price])
        risk_pu = abs(P - S) or 1e-9
        if bull:
            quiet, study = bool(st.get("stale")), bool(st.get("study"))   # he was told not to enter: no "exit" messages, except "if you entered" for a plan for learning
            tgt = st.get("tgt") or next((t for t in T if t > P), None)
            # the stop is checked first: if both were touched since the last check, it counts as a loss
            if S and lo <= S:
                X = min([S] + [b["open"] for b in since if b["low"] <= S][:1])   # a stock can open under the stop
                st["status"] = "stopped"; score(J, X)
                if not quiet: send(f"⛔ {key}: לצאת עכשיו\nסטופ {fmt(S)} נגע" + (f" ({usd(pnl(kind, q, P, X, was_free(J)))})" if q else "") + f"\n{link}", sid, "stop")
                elif study: send(f"⛔ {key}: התוכנית ללימוד הגיעה לסטופ {fmt(S)}\nאם נכנסת ועוד לא יצאת, צא עכשיו\n{link}", sid, "stop")
                continue
            for t in T:
                if t > P and hi >= t and t not in st["hit"]: st["hit"].append(t)   # the Worker stops starting runs for it
            if not tgt or hi >= tgt:
                st["status"] = "done"; score(J, tgt or P)
                if not quiet: send(f"🎯 {key}: לצאת ברווח\nיעד {fmt(tgt)} הושג" + (f" ({usd(pnl(kind, q, P, tgt, was_free(J)))})" if q else "") + f"\n{link}", sid, "target")
                elif study and tgt: send(f"🎯 {key}: התוכנית ללימוד הגיעה ליעד {fmt(tgt)}\nאם נכנסת ועוד לא יצאת, זה הזמן לצאת ברווח\n{link}", sid, "target")
                continue
            if quiet and sid in live and not is_shabbat():   # a plan whose analysis was replaced or is too old is only scored
                ok, _, lim = entry_check(st, price, is_open)
                # the Worker watches this price every minute and starts a run when it is reached
                if lim and not ok: st["limit"] = lim
                else: st.pop("limit", None)
                if ok:
                    fresh_news(c)
                    send(entry_text(st, price, lim, f"🟢 {key}: להיכנס עכשיו") + f"\n{link}", sid, "entry")
                    approve(st, J, price)
                # else: stay quiet. "stale" is kept, so he never gets exit messages for a trade he was told not to enter
        else:
            T = [t for t in T if t < P]
            if not T and J and J["outcome"] == "open":
                J.update(outcome="win", R=0.0, exit=P, closed=iso(NOW)); st["status"] = "done"
            for n, t in enumerate(T, 1):
                if t not in st["hit"] and lo <= t:
                    st["hit"].append(t)
                    send(f"📉 {key}: ירד ל-{fmt(t)} (יעד דובי {n})\n{link}", sid, "target")
                    if J and J["outcome"] == "open":
                        J.update(outcome="win", R=round((P - t) / risk_pu, 2), exit=t, closed=iso(NOW))
                    if J: J["best_target"] = n
            if S and hi >= S and J and J["outcome"] == "open":
                J.update(outcome="loss", R=-1.0, exit=S, closed=iso(NOW))
            if (T and len(st["hit"]) == len(T)) or (S and hi >= S): st["status"] = "done"

    try: price_alerts(rang)
    except Exception as e: print("the price alerts failed:", type(e).__name__)   # the trades above are saved anyway

    # finished scenarios of old analyses can go
    for sid in list(state):
        if sid not in live and state[sid].get("status") != "triggered": del state[sid]
    if rang: state["_rang"] = rang
    if queued or QUEUE:
        state["_queue"] = queued + QUEUE
    if unsent or UNSENT:
        state["_unsent"] = unsent + UNSENT
    state.update(dips)
    if json.dumps([state, journal], sort_keys=True) != before:
        write(state, journal)
        print("state changed")
    events.save(EVENTS, follow)


if __name__ == "__main__":
    main()
