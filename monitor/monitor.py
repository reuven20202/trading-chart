#!/usr/bin/env python3
"""
Watches the scenarios in analysis/*.json and sends Telegram alerts:
  👀 price is getting close to an entry trigger
  🟢 entry trigger fired (a candle CLOSED beyond the level on the scenario's timeframe)
     ...unless the price already ran more than FRESH_R x risk past it, or the reward:risk after commissions is below
     RULES.min_reward_risk (🟡 "don't enter now"; 🟢 again if the price comes back to a good entry)
  🎯 a target was reached  /  ⛔ the stop was hit  (after the trigger)
  🔴 bearish scenario fired (exit warning for long positions)
  ⚪ scenario cancelled before it triggered

Runs from .github/workflows/monitor.yml, started by a Cloudflare Worker (cloudflare/alerts-cron.js) every 15 minutes, and within
a minute when an open plan reaches its stop, a target or a price that is good to enter again,
with GitHub's own schedule as a slower backup. Runs never overlap (concurrency group) and always read the newest state.
Shabbat / Yom Tov: alerts are queued and sent after havdalah; queued "enter now" alerts are re-checked against
the live price first (⏸ if it's no longer a good entry), and heads-ups from Shabbat are dropped.
Secrets: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Without them it only prints (dry run).
State: monitor/state.json (committed back by the workflow when it changes).
"""
import json, os, sys, time, glob, math, urllib.request, urllib.parse, datetime as dt
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "monitor", "state.json")
SITE = "https://reuven20202.github.io/trading-chart/"
NOW = time.time()
TF_SEC = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}
NEAR_PCT = 0.6  # heads-up when within this % of the trigger


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def fmt(p):
    return f"{p:,.0f}" if p >= 1000 else f"{p:,.2f}" if p >= 1 else f"{p:.6g}"


# ---------- data ----------
def crypto_data(sym, tf):
    base = "https://data-api.binance.vision/api/v3/klines"
    k = get(f"{base}?symbol={sym}USDT&interval={tf}&limit=8")
    closed = [{"t": x[0] / 1000, "close": float(x[4])} for x in k if x[6] / 1000 < NOW]
    m = get(f"{base}?symbol={sym}USDT&interval=15m&limit=200")
    bars = [{"t": x[0] / 1000, "high": float(x[2]), "low": float(x[3])} for x in m]
    return closed, bars, float(m[-1][4])


def stock_data(sym, tf):
    q = urllib.parse.quote(sym)
    iv = "15m" if tf == "15m" else "60m"
    j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval={iv}&range=5d")["chart"]["result"][0]
    meta = j["meta"]; ts = j["timestamp"]; qq = j["indicators"]["quote"][0]
    bars = [{"t": t, "high": h, "low": l, "close": c} for t, h, l, c in zip(ts, qq["high"], qq["low"], qq["close"]) if c is not None]
    price = meta.get("regularMarketPrice") or bars[-1]["close"]
    reg = meta.get("currentTradingPeriod", {}).get("regular", {})
    session_over = NOW > reg.get("end", 0) or NOW < reg.get("start", 0)
    if tf == "1d":
        d = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval=1d&range=10d")["chart"]["result"][0]
        dts, dcl = d["timestamp"], d["indicators"]["quote"][0]["close"]
        closed = []
        for i, (t, c) in enumerate(zip(dts, dcl)):
            if c is None: continue
            last = i == len(dts) - 1
            if last and not session_over and t >= reg.get("start", 0) - 3600: continue  # today's bar still forming
            closed.append({"t": t, "close": c})
    else:
        step = TF_SEC.get(tf, 14400)
        # candles start at the opening bell (09:30 New York), like on the chart, not on the round UTC hour
        opens = {}
        for b in bars:
            day = int(b["t"] // 86400); opens[day] = min(opens.get(day, b["t"]), b["t"])
        groups = {}
        for b in bars:
            o = opens[int(b["t"] // 86400)]
            groups.setdefault(int(o + (b["t"] - o) // step * step), []).append(b)
        closed = []
        keys = sorted(groups)
        for i, k in enumerate(keys):
            last = i == len(keys) - 1
            if last and NOW < k + step and not session_over: continue
            closed.append({"t": k, "close": groups[k][-1]["close"]})
    return closed, bars, float(price)


# ---------- sizing (rules.json) ----------
RULES = {"account": 1000, "risk_usd": 20, "stock_commission_per_share": 0.01, "stock_commission_min": 1.5, "crypto_fee_pct_per_side": 0.1,
         "max_consecutive_losses": 2, "pause_hours_after_streak": 24, "max_weekly_loss_usd": 60}
try:
    RULES.update(json.load(open(os.path.join(ROOT, "rules.json"))))
except Exception:
    pass

MIN_RR = float(RULES.get("min_reward_risk", 2))

def stock_fee(q):
    """One order (buy or sell), after the broker's free orders are used up."""
    return max(RULES["stock_commission_min"], RULES["stock_commission_per_share"] * q)

def size(kind, E, S):
    """Quantity that risks at most RULES.risk_usd at the stop, fees included, capped by the account."""
    if S <= 0 or S >= E: return 0
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        q = RULES["risk_usd"] / ((E - S) + (E + S) * f)
        q = min(q, RULES["account"] / (E * (1 + f)))
        return math.floor(q * 1e6) / 1e6
    q = min(math.floor((RULES["risk_usd"] - 2 * stock_fee(0)) / (E - S)), math.floor(RULES["account"] / E))
    while q > 0 and ((E - S) * q + 2 * stock_fee(q) > RULES["risk_usd"] + 1e-9 or E * q + stock_fee(q) > RULES["account"]): q -= 1
    return max(0, q)

def pnl(kind, q, E, X):
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        return (X - E) * q - (E + X) * q * f
    return (X - E) * q - 2 * stock_fee(q)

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
    if good(hi): return hi
    lo = S + (hi - S) * 0.02
    if not good(lo): return None
    for _ in range(40):
        m = (lo + hi) / 2
        if good(m): lo = m
        else: hi = m
    k = 1 if lo >= 1000 else 100 if lo >= 1 else 1e6
    return math.floor(lo * k) / k

def usd(v):
    return f"{'+' if v >= 0 else '-'}${abs(v):,.2f}"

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

QUEUE = []


# ---------- telegram ----------
def send(text, sid=None, typ="info"):
    """Send now, or queue it for after Shabbat / Yom Tov.
    typ: entry (long entry), near (heads-up), target, stop, exit_warn (bearish), cancel, info."""
    if is_shabbat():
        print("SHABBAT, queued:\n" + text + "\n")
        QUEUE.append({"text": text, "sid": sid, "type": typ, "t": NOW})
        return
    _send(text)


def _send(text):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    print("ALERT:\n" + text + "\n")
    if not tok or not chat or "--dry" in sys.argv:
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data), timeout=20)
    except Exception as e:
        print("telegram send failed:", type(e).__name__)


def discipline_pause(journal):
    """Losing streak / weekly loss over ALL plans, or None. Only a reminder in the entry alert: which trades he really took
    is known only in his browser, so the site's "enter or not" card (myPause in app.js) decides the real break."""
    closed = sorted([j for j in journal if j.get("outcome") in ("win", "loss") and j.get("side") == "bull" and j.get("closed")],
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
    wk = sum(j.get("pnl") or 0 for j in closed if dt.datetime.fromisoformat(j["closed"]) >= week_start)
    lim = float(RULES.get("max_weekly_loss_usd", 0) or 0)
    if lim and wk <= -lim:
        return f"הפסד שבועי של ${abs(wk):.0f} (המגבלה ${lim:.0f}). הפסקה עד יום ראשון"
    return None


# ---------- freshness: is "enter now" still true at the live price? ----------
FRESH_R = 0.25  # don't chase: a long entry is still OK only up to entry + 0.25 x (entry - stop)

def entry_check(st, price):
    """(ok, reason in Hebrew, highest price still OK for entry or None) for a triggered long scenario."""
    c = st["sc"]
    P = st.get("trig_price", c["entry"])
    S = st.get("moved_stop") or c["stop"]
    status = st.get("status")
    if status == "stopped": return False, "הסטופ כבר נגע", None
    if status == "done": return False, "היעדים כבר הושגו", None
    if status != "triggered": return False, "התרחיש כבר לא פעיל", None
    if st.get("hit"): return False, f"היעד הראשון ({fmt(st['hit'][0])}) כבר הושג", None
    if S and price <= S: return False, f"המחיר עכשיו {fmt(price)}, כבר בסטופ ({fmt(S)}) או מתחתיו", None
    limit = P + FRESH_R * (P - S) if S and S < P else P * 1.01
    if price > limit:
        return False, f"המחיר כבר {fmt(price)}, רחוק מדי מנקודת הכניסה", max_entry(c["kind"], S, c["targets"], limit)
    # his own rule: enough reward for the risk, after commissions, at the price he would really pay
    cap = max_entry(c["kind"], S, c["targets"], limit)
    _, rr, q = best_target(c["kind"], price, S, c["targets"])
    if not q: return False, f"גם יחידה אחת מסכנת יותר מ-${RULES['risk_usd']:.0f}", cap
    if rr is None: return False, "אין יעד מעל המחיר הזה", cap
    if rr <= 0: return False, "העמלות אוכלות את כל הרווח האפשרי", cap
    if rr < MIN_RR: return False, f"על כל $1 סיכון הרווח האפשרי הוא רק ${rr:.2f} (המינימום שלך ${MIN_RR:g})", cap
    return True, "", cap


def data_for(c, cache):
    k = (c["key"], c["entry_tf"])
    if k not in cache:
        cache[k] = crypto_data(c["key"], c["entry_tf"]) if c["kind"] == "crypto" else stock_data(c["symbol"], c["entry_tf"])
    return cache[k]


def release_queue(queued, state, cache):
    """After Shabbat: send what was queued, re-checking every "enter now" against the live price."""
    _send("📬 שבוע טוב! מה שקרה בשבת / בחג:")
    entry_sids = {q.get("sid") for q in queued if isinstance(q, dict) and q.get("type") == "entry"}
    for q in queued:
        if not isinstance(q, dict):  # old format (plain text)
            _send(q); continue
        when = dt.datetime.fromtimestamp(q.get("t", NOW), IL).strftime("%d/%m %H:%M")
        sid, typ = q.get("sid"), q.get("type", "info")
        if typ == "near": continue                                   # a heads-up from yesterday means nothing now
        if typ in ("target", "stop") and sid in entry_sids: continue  # summed up with its entry below
        if typ != "entry":
            _send(f"🕯 מהשבת ({when}):\n{q['text']}"); continue
        st = state.get(sid)
        if not st or "sc" not in st:
            print("queued entry with no state, dropped:", sid); continue
        c = st["sc"]; link = f"{SITE}#{c['key']}"
        try:
            price = data_for(c, cache)[2]
        except Exception as e:
            print(f"{c['key']}: data error {type(e).__name__}")
            _send(f"🕯 מהשבת ({when}):\n{q['text']}\n⚠️ לא הצלחתי לבדוק את המחיר עכשיו. בדוק בגרף לפני כניסה"); continue
        ok, why, lim = entry_check(st, price)
        if ok:
            _send(f"🕯 מהשבת ({when}), ועדיין רלוונטי:\n{q['text']}\nהמחיר עכשיו {fmt(price)}, עדיין קרוב לכניסה")
        else:
            st["stale"] = True
            extra = f"\nכניסה רק אם המחיר יחזור עד {fmt(lim)}, סטופ {fmt(st.get('moved_stop') or c['stop'])}" if lim else ""
            _send(f"⏸ {c['key']}: טריגר כניסה הופעל בשבת ({when}), לא להיכנס עכשיו\n{why}{extra}\n{link}")


# ---------- journal (scorecard) ----------
JOURNAL = os.path.join(ROOT, "monitor", "journal.json")

def jget(journal, jid):
    return next((j for j in journal if j["id"] == jid), None)

def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="minutes")


# ---------- main ----------
def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    journal = json.load(open(JOURNAL, encoding="utf-8")) if os.path.exists(JOURNAL) else []
    before = json.dumps(state, sort_keys=True) + json.dumps(journal, sort_keys=True)
    queued = state.pop("_queue", [])
    state.pop("_pause", None)
    cache = {}
    if queued and not is_shabbat():
        release_queue(queued, state, cache)
        queued = []

    # scenarios from the current analyses
    live = set()
    for path in sorted(glob.glob(os.path.join(ROOT, "analysis", "*.json"))):
        if path.endswith("index.json"): continue
        a = json.load(open(path, encoding="utf-8"))
        for i, sc in enumerate(a.get("scenarios", [])):
            if not sc.get("entry") or not sc.get("entry_op"): continue
            sid = f"{a['key']}|{a['updated']}|{i}"; live.add(sid)
            if sid not in state:
                state[sid] = {"status": "waiting", "hit": [], "near": False, "sc": {
                    "key": a["key"], "kind": a.get("kind", "stock"), "symbol": a.get("symbol", a["key"]),
                    "published": a["updated"], "side": sc.get("side", "bull"), "title": sc.get("title", ""),
                    "entry": float(sc["entry"]), "entry_op": sc["entry_op"], "entry_tf": sc.get("entry_tf", "4h"),
                    "stop": float(sc.get("stop") or 0), "targets": [float(x) for x in sc.get("targets", [])]}}

    # old analyses: waiting scenarios expire, open trades keep being followed
    for sid in list(state):
        if sid in live: continue
        st = state[sid]
        if st.get("status") == "triggered": continue
        if st.get("status") == "waiting" and "sc" in st:
            c = st["sc"]
            journal.append({"id": sid, "key": c["key"], "kind": c["kind"], "side": c["side"], "published": c["published"],
                            "entry": c["entry"], "stop": c["stop"], "t1": (c["targets"] or [None])[0], "outcome": "expired"})
        del state[sid]

    pause = discipline_pause(journal)
    if pause: print("losing streak over all plans:", pause)
    for sid, st in state.items():
        if st["status"] in ("done", "stopped", "cancelled") or "sc" not in st: continue
        c = st["sc"]; key, kind, tf = c["key"], c["kind"], c["entry_tf"]
        try:
            closed, bars, price = data_for(c, cache)
        except Exception as e:
            print(f"{key}: data error {type(e).__name__}: {e}"); continue
        E, S, T = c["entry"], c["stop"], list(c["targets"])
        above, bull = c["entry_op"] == "above", c["side"] == "bull"
        upd = dt.datetime.fromisoformat(c["published"]).timestamp()
        link = f"{SITE}#{key}"
        tfl = {"1d": "יומי", "4h": "4 שעות", "1h": "שעה", "15m": "15 דקות"}.get(tf, tf)

        if st["status"] == "waiting":
            fresh = [x for x in closed if x["t"] + TF_SEC.get(tf, 14400) > upd]
            hit = next((x for x in fresh if (x["close"] > E if above else x["close"] < E)), None)
            cancel = S and next((x for x in fresh if (x["close"] < S if above else x["close"] > S)), None)
            if hit:
                P = hit["close"]
                st.update(status="triggered", trig_t=hit["t"], trig_price=P)
                q = size(kind, P, S) if bull else 0; st["qty"] = q
                journal.append({"id": sid, "key": key, "kind": kind, "side": c["side"], "published": c["published"],
                                "triggered": iso(hit["t"]), "entry": P, "stop": S, "t1": (T or [None])[0],
                                "qty": q, "outcome": "open"})
                if bull and not is_shabbat() and not entry_check(st, price)[0]:
                    # the trigger candle closed, but the price already ran away (or fell to the stop): don't chase
                    _, why, lim = entry_check(st, price)
                    st["stale"] = True
                    extra = f"\nכניסה רק אם המחיר יחזור עד {fmt(lim)}, סטופ {fmt(S)}" if lim else ""
                    send(f"🟡 {key}: הטריגר הופעל, אבל לא להיכנס עכשיו\nנר {tfl} נסגר ב-{fmt(P)}\nהסיבה: {why}{extra}\n{link}")
                elif bull:
                    T = [t for t in T if t > P]
                    lines = [f"🟢 {key}: להיכנס עכשיו", f"קנייה: {fmt(P)}"]
                    if q > 0:
                        lines += [f"כמות: {qty_txt(kind, q)}"]
                        lines += [f"יציאה ברווח: {fmt(t)} ({usd(pnl(kind, q, P, t))})" for t in T[:2]]
                        lines += [f"יציאה בהפסד: {fmt(S)} ({usd(pnl(kind, q, P, S))})"]
                        bt = best_target(kind, P, S, T)[0]
                        if bt and T and bt != T[0]:
                            lines.append(f"⚠️ העסקה עומדת בכללים רק עם היעד {fmt(bt)}, לא עם היעד הראשון")
                    else:
                        lines += [f"יציאה ברווח: {fmt(T[0])}" if T else "", f"יציאה בהפסד: {fmt(S)}",
                                  f"⚠️ לא עובר את הכללים: גם יחידה אחת מסכנת יותר מ-${RULES['risk_usd']:.0f}"]
                    if pause: lines.append("⚠️ היו הפסדים בתוכניות האחרונות. אם נכנסת אליהן, בדוק באתר אם אתה בהפסקה")
                    send("\n".join(l for l in lines if l) + f"\n{link}", sid, "entry")
                else:
                    send(f"🔴 {key}: לצאת אם אתה בפנים\nנשבר {fmt(E)} (סגירה {fmt(P)})\n{link}", sid, "exit_warn")
            elif cancel:
                st["status"] = "cancelled"
                journal.append({"id": sid, "key": key, "kind": kind, "side": c["side"], "published": c["published"],
                                "entry": E, "stop": S, "t1": (T or [None])[0], "outcome": "cancelled"})
                send(f"⚪ {key}: לא להיכנס, התרחיש {'השורי' if bull else 'הדובי'} בוטל ({fmt(cancel['close'])})\n{link}", sid, "cancel")
            elif not st["near"] and abs(price / E - 1) * 100 <= NEAR_PCT:
                st["near"] = True
                rr, cap = (best_target(kind, E, S, T)[1], max_entry(kind, S, T, E)) if bull else (None, None)
                low = "" if not bull or (rr or 0) >= MIN_RR else (
                    f"\nובנוסף, רק אם המחיר חוזר אחר כך ל-{fmt(cap)} או פחות (אחרת הרווח קטן מדי לעומת הסיכון)" if cap else
                    "\nגם אז לא להיכנס: הרווח האפשרי קטן מדי לעומת הסיכון")
                send(f"👀 {key}: קרוב ל{'כניסה' if bull else 'סימן יציאה'} ({fmt(price)})\n"
                     f"{'כניסה' if bull else 'יציאה'} רק אם נר {tfl} נסגר {'מעל ' if above else 'מתחת ל-'}{fmt(E)}{low}\n{link}", sid, "near")
            continue

        # triggered: follow stop / targets on intrabar highs and lows since the trigger candle closed
        P, q = st["trig_price"], st.get("qty", 0)
        J = jget(journal, sid)
        since = [b for b in bars if b["t"] >= st["trig_t"] + TF_SEC.get(tf, 14400)]
        hi = max([b["high"] for b in since if b.get("high") is not None] + [price])
        lo = min([b["low"] for b in since if b.get("low") is not None] + [price])
        risk_pu = abs(P - S) or 1e-9
        if bull:
            T = [t for t in T if t > P]
            stop_now = S
            quiet = bool(st.get("stale"))  # he was told not to enter: no "exit" messages for a trade he isn't in
            if st.get("moved_stop"):
                stop_now = st["moved_stop"]
                lo = min([b["low"] for b in bars if b["t"] >= st["stop_from"] and b.get("low") is not None] + [price])
            # check the targets first only if the stop wasn't touched in this window
            if stop_now and lo <= stop_now:
                st["status"] = "stopped"
                res = f" ({usd(pnl(kind, q, P, stop_now))})" if q else ""
                if not quiet: send(f"⛔ {key}: לצאת עכשיו\nסטופ {fmt(stop_now)} נגע{res}\n{link}", sid, "stop")
                if J and J["outcome"] == "open":
                    J.update(outcome="loss", R=-1.0, exit=stop_now, closed=iso(NOW), pnl=round(pnl(kind, q, P, stop_now), 2) if q else None)
                elif J:
                    J["closed"] = iso(NOW)
                continue
            if st.get("stale") and not is_shabbat():
                ok, _, lim = entry_check(st, price)
                # the Worker watches this price every minute and starts a run when it is reached
                if lim and not ok: st["limit"] = lim
                else: st.pop("limit", None)
                if ok:
                    st.pop("stale", None)
                    send(f"🟢 {key}: המחיר חזר לאזור הכניסה ({fmt(price)})\nאפשר להיכנס עד {fmt(lim)}, סטופ {fmt(stop_now)}" +
                         (f", יעד {fmt(best_target(kind, price, S, T)[0])}" if T else "") + f"\n{link}", sid, "entry")
                # else: stay quiet. "stale" is kept, so he never gets exit messages for a trade he was told not to enter
            for n, t in enumerate(T, 1):
                if t not in st["hit"] and hi >= t:
                    st["hit"].append(t)
                    res = f" ({usd(pnl(kind, q, P, t))})" if q else ""
                    tail = (f"\nאפשר להשאיר חלק ליעד {fmt(T[n])}, סטופ לכניסה {fmt(P)}" if n < len(T) else "")
                    if not quiet: send(f"🎯 {key}: לצאת ברווח\nיעד {fmt(t)} הושג{res}{tail}\n{link}", sid, "target")
                    if J and J["outcome"] == "open":
                        J.update(outcome="win", R=round((t - P) / risk_pu, 2), exit=t, closed=iso(NOW),
                                 pnl=round(pnl(kind, q, P, t), 2) if q else None)
                    if J: J["best_target"] = n
                    if n < len(T) and not st.get("moved_stop"):
                        st["moved_stop"], st["stop_from"] = P, NOW
            if T and len(st["hit"]) == len(T): st["status"] = "done"
            if not T and J and J["outcome"] == "open":  # trigger closed above every target
                J.update(outcome="win", R=0.0, exit=P, closed=iso(NOW)); st["status"] = "done"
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

    # finished scenarios of old analyses can go
    for sid in list(state):
        if sid not in live and state[sid].get("status") != "triggered": del state[sid]
    if queued or QUEUE:
        state["_queue"] = queued + QUEUE
    if json.dumps(state, sort_keys=True) + json.dumps(journal, sort_keys=True) != before:
        json.dump(state, open(STATE, "w"), indent=1, sort_keys=True)
        json.dump(journal, open(JOURNAL, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("state changed")


if __name__ == "__main__":
    main()
