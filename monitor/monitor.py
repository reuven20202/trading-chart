#!/usr/bin/env python3
"""
Watches the scenarios in analysis/*.json and sends Telegram alerts:
  👀 price is getting close to an entry trigger
  🟢 entry trigger fired (a candle CLOSED beyond the level on the scenario's timeframe)
  🎯 a target was reached  /  ⛔ the stop was hit  (after the trigger)
  🔴 bearish scenario fired (exit warning for long positions)
  ⚪ scenario cancelled before it triggered

Runs every 15 minutes from .github/workflows/monitor.yml.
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
        groups = {}
        for b in bars:
            groups.setdefault(int(b["t"] // step) * step, []).append(b)
        closed = []
        keys = sorted(groups)
        for i, k in enumerate(keys):
            last = i == len(keys) - 1
            if last and NOW < k + step and not session_over: continue
            closed.append({"t": k, "close": groups[k][-1]["close"]})
    return closed, bars, float(price)


# ---------- sizing (rules.json) ----------
RULES = {"account": 1000, "risk_usd": 20, "stock_commission_per_side": 4.9, "crypto_fee_pct_per_side": 0.1,
         "max_consecutive_losses": 2, "pause_hours_after_streak": 24, "max_weekly_loss_usd": 60}
try:
    RULES.update(json.load(open(os.path.join(ROOT, "rules.json"))))
except Exception:
    pass

def size(kind, E, S):
    """Quantity that risks at most RULES.risk_usd at the stop, fees included, capped by the account."""
    if S <= 0 or S >= E: return 0
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        q = RULES["risk_usd"] / ((E - S) + (E + S) * f)
        q = min(q, RULES["account"] / (E * (1 + f)))
        return math.floor(q * 1e6) / 1e6
    c = RULES["stock_commission_per_side"]
    q = math.floor((RULES["risk_usd"] - 2 * c) / (E - S))
    return max(0, min(q, math.floor((RULES["account"] - c) / E)))

def pnl(kind, q, E, X):
    if kind == "crypto":
        f = RULES["crypto_fee_pct_per_side"] / 100
        return (X - E) * q - (E + X) * q * f
    return (X - E) * q - 2 * RULES["stock_commission_per_side"]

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
def send(text):
    if is_shabbat():
        print("SHABBAT, queued:\n" + text + "\n")
        QUEUE.append(text)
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
    """Return a Hebrew reason to skip new entries (drawdown circuit breaker), or None."""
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
    if queued and not is_shabbat():
        _send("📬 שבוע טוב! התראות שהצטברו בשבת / בחג:")
        for t in queued: _send(t)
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
    if pause: print("discipline pause:", pause)
    cache = {}
    for sid, st in state.items():
        if st["status"] in ("done", "stopped", "cancelled") or "sc" not in st: continue
        c = st["sc"]; key, kind, tf = c["key"], c["kind"], c["entry_tf"]
        try:
            if (key, tf) not in cache:
                cache[(key, tf)] = crypto_data(key, tf) if kind == "crypto" else stock_data(c["symbol"], tf)
            closed, bars, price = cache[(key, tf)]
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
                if bull and pause:
                    jj = jget(journal, sid)
                    if jj: jj["discipline_pause"] = True
                    send(f"🟡 {key}: הטריגר הופעל ({fmt(P)}), אבל לפי כללי המשמעת לא נכנסים עכשיו\n{pause}\n{link}")
                elif bull:
                    T = [t for t in T if t > P]
                    lines = [f"🟢 {key}: להיכנס עכשיו", f"קנייה: {fmt(P)}"]
                    if q > 0:
                        lines += [f"כמות: {qty_txt(kind, q)}"]
                        lines += [f"יציאה ברווח: {fmt(t)} ({usd(pnl(kind, q, P, t))})" for t in T[:2]]
                        lines += [f"יציאה בהפסד: {fmt(S)} ({usd(pnl(kind, q, P, S))})"]
                        if T and pnl(kind, q, P, T[0]) < 2 * abs(pnl(kind, q, P, S)):
                            lines.append("⚠️ יחס רווח-סיכון ליעד הראשון מתחת ל-2")
                    else:
                        lines += [f"יציאה ברווח: {fmt(T[0])}" if T else "", f"יציאה בהפסד: {fmt(S)}",
                                  f"⚠️ לא עובר את הכללים: גם יחידה אחת מסכנת יותר מ-${RULES['risk_usd']:.0f}"]
                    send("\n".join(l for l in lines if l) + f"\n{link}")
                else:
                    send(f"🔴 {key}: לצאת אם אתה בפנים\nנשבר {fmt(E)} (סגירה {fmt(P)})\n{link}")
            elif cancel:
                st["status"] = "cancelled"
                journal.append({"id": sid, "key": key, "kind": kind, "side": c["side"], "published": c["published"],
                                "entry": E, "stop": S, "t1": (T or [None])[0], "outcome": "cancelled"})
                send(f"⚪ {key}: לא להיכנס, התרחיש {'השורי' if bull else 'הדובי'} בוטל ({fmt(cancel['close'])})\n{link}")
            elif not st["near"] and abs(price / E - 1) * 100 <= NEAR_PCT:
                st["near"] = True
                send(f"👀 {key}: קרוב ל{'כניסה' if bull else 'סימן יציאה'} ({fmt(price)})\n"
                     f"{'כניסה' if bull else 'יציאה'} רק אם נר {tfl} נסגר {'מעל' if above else 'מתחת ל'}-{fmt(E)}\n{link}")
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
            if st.get("moved_stop"):
                stop_now = st["moved_stop"]
                lo = min([b["low"] for b in bars if b["t"] >= st["stop_from"] and b.get("low") is not None] + [price])
            # check the targets first only if the stop wasn't touched in this window
            if stop_now and lo <= stop_now:
                st["status"] = "stopped"
                res = f" ({usd(pnl(kind, q, P, stop_now))})" if q else ""
                send(f"⛔ {key}: לצאת עכשיו\nסטופ {fmt(stop_now)} נגע{res}\n{link}")
                if J and J["outcome"] == "open":
                    J.update(outcome="loss", R=-1.0, exit=stop_now, closed=iso(NOW), pnl=round(pnl(kind, q, P, stop_now), 2) if q else None)
                elif J:
                    J["closed"] = iso(NOW)
                continue
            for n, t in enumerate(T, 1):
                if t not in st["hit"] and hi >= t:
                    st["hit"].append(t)
                    res = f" ({usd(pnl(kind, q, P, t))})" if q else ""
                    tail = (f"\nאפשר להשאיר חלק ליעד {fmt(T[n])}, סטופ לכניסה {fmt(P)}" if n < len(T) else "")
                    send(f"🎯 {key}: לצאת ברווח\nיעד {fmt(t)} הושג{res}{tail}\n{link}")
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
                    send(f"📉 {key}: ירד ל-{fmt(t)} (יעד דובי {n})\n{link}")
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
