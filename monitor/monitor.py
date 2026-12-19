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
    j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{q}?interval=60m&range=5d")["chart"]["result"][0]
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
RULES = {"account": 1000, "risk_usd": 20, "stock_commission_per_side": 4.9, "crypto_fee_pct_per_side": 0.1}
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

def is_shabbat(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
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


# ---------- main ----------
def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    before = json.dumps(state, sort_keys=True)
    queued = state.pop("_queue", [])
    if queued and not is_shabbat():
        _send("📬 שבוע טוב! התראות שהצטברו בשבת:")
        for t in queued: _send(t)
        queued = []
    live = set()
    for path in sorted(glob.glob(os.path.join(ROOT, "analysis", "*.json"))):
        if path.endswith("index.json"): continue
        a = json.load(open(path, encoding="utf-8"))
        key, kind = a["key"], a.get("kind", "stock")
        upd = dt.datetime.fromisoformat(a["updated"]).timestamp()
        for i, sc in enumerate(a.get("scenarios", [])):
            if not sc.get("entry") or not sc.get("entry_op"): continue
            sid = f"{key}|{a['updated']}|{i}"; live.add(sid)
            st = state.setdefault(sid, {"status": "waiting", "hit": [], "near": False})
            if st["status"] in ("done", "stopped", "cancelled"): continue
            tf = sc.get("entry_tf", "4h")
            try:
                closed, bars, price = crypto_data(key, tf) if kind == "crypto" else stock_data(a.get("symbol", key), tf)
            except Exception as e:
                print(f"{key}: data error {type(e).__name__}: {e}"); continue
            E, S, T = float(sc["entry"]), float(sc.get("stop") or 0), [float(x) for x in sc.get("targets", [])]
            above = sc["entry_op"] == "above"
            bull = sc.get("side") == "bull"
            link = f"{SITE}#{key}"
            tfl = {"1d": "יומי", "4h": "4 שעות", "1h": "שעה", "15m": "15 דקות"}.get(tf, tf)
            if st["status"] == "waiting":
                fresh = [c for c in closed if c["t"] + TF_SEC.get(tf, 14400) > upd]
                hit = next((c for c in fresh if (c["close"] > E if above else c["close"] < E)), None)
                cancel = S and next((c for c in fresh if (c["close"] < S if above else c["close"] > S)), None)
                if hit:
                    st.update(status="triggered", trig_t=hit["t"], trig_price=hit["close"])
                    if bull:
                        P = hit["close"]; q = size(kind, P, S); st["qty"] = q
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
                        send(f"🔴 {key}: לצאת אם אתה בפנים\nנשבר {fmt(E)} (סגירה {fmt(hit['close'])})\n{link}")
                elif cancel:
                    st["status"] = "cancelled"
                    send(f"⚪ {key}: לא להיכנס, התרחיש {'השורי' if bull else 'הדובי'} בוטל ({fmt(cancel['close'])})\n{link}")
                elif not st["near"] and abs(price / E - 1) * 100 <= NEAR_PCT:
                    st["near"] = True
                    send(f"👀 {key}: קרוב ל{'כניסה' if bull else 'סימן יציאה'} ({fmt(price)})\n"
                         f"{'כניסה' if bull else 'יציאה'} רק אם נר {tfl} נסגר {'מעל' if above else 'מתחת ל'}-{fmt(E)}\n{link}")
                continue
            # triggered: follow stop / targets on intrabar highs and lows since the trigger
            since = [b for b in bars if b["t"] >= st["trig_t"] + TF_SEC.get(tf, 14400)]
            hi = max([b["high"] for b in since if b["high"] is not None] + [price])
            lo = min([b["low"] for b in since if b["low"] is not None] + [price])
            if bull:
                T = [t for t in T if t > st["trig_price"]]
                if st.get("moved_stop"):
                    S = st["moved_stop"]
                    lo = min([b["low"] for b in bars if b["t"] >= st["stop_from"] and b["low"] is not None] + [price])
                if S and lo <= S:
                    st["status"] = "stopped"
                    q = st.get("qty", 0); P = st["trig_price"]
                    res = f" ({usd(pnl(kind, q, P, S))})" if q else ""
                    send(f"⛔ {key}: לצאת עכשיו\nסטופ {fmt(S)} נגע{res}\n{link}")
                    continue
                for n, t in enumerate(T, 1):
                    if t not in st["hit"] and hi >= t:
                        st["hit"].append(t)
                        q = st.get("qty", 0); P = st["trig_price"]
                        res = f" ({usd(pnl(kind, q, P, t))})" if q else ""
                        tail = (f"\nאפשר להשאיר חלק ליעד {fmt(T[n])}, סטופ לכניסה {fmt(P)}" if n < len(T) else "")
                        send(f"🎯 {key}: לצאת ברווח\nיעד {fmt(t)} הושג{res}{tail}\n{link}")
                        if n < len(T) and not st.get("moved_stop"):
                            st["moved_stop"], st["stop_from"] = st["trig_price"], NOW
                if len(st["hit"]) == len(T) and T: st["status"] = "done"
            else:
                for n, t in enumerate(T, 1):
                    if t not in st["hit"] and lo <= t:
                        st["hit"].append(t)
                        send(f"📉 {key}: ירד ל-{fmt(t)} (יעד דובי {n})\n{link}")
                if (len(st["hit"]) == len(T) and T) or (S and hi >= S): st["status"] = "done"
    # drop states of old analyses
    for k in list(state):
        if k not in live: del state[k]
    if queued or QUEUE:
        state["_queue"] = queued + QUEUE
    if json.dumps(state, sort_keys=True) != before:
        json.dump(state, open(STATE, "w"), indent=1, sort_keys=True)
        print("state changed")


if __name__ == "__main__":
    main()
