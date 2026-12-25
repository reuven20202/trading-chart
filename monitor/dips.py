#!/usr/bin/env python3
"""
The tested dip rule (tools/strong-dip-finder) inside the alerts. Runs right after monitor.py, in the same workflow:
  1. follows his open limit orders and dip trades: filled, stop, time to sell
  2. once a day for stocks (after the US close) and once for coins (after midnight UTC) looks for a new setup
  3. writes monitor/dip.json for the site ("עסקת היום")
  4. a day before a company report: an open swing trade is sold, and for a long-term or a dip trade he gets a reminder. Also for the plans of
     monitor.py that he was told to enter, or may have entered ("study"), because the calendar is here
Telegram gets a message only when there is something to do. No setup, no message.

The rule itself is not touched here; its numbers are in tools/strong-dip-finder/references/evidence.md. What was added is what he can
really do, and it was tested too: whole shares, no stock orders or sales on a Friday, no coin orders on Friday or Saturday and no
coin sales on Saturday, nothing on a holiday. A company report in the next two weeks is only a warning: in the test those trades did
not do worse (rules.json: _report_note). The trades live in monitor/state.json under "DIP|", so the Worker watches their stops.
monitor/dip.json is public, so it has no quantities: the site works them out from his settings, with the same formula as here (M.size).
Self-check: python3 monitor/check.py
"""
import argparse, contextlib, datetime as dt, io, json, os, sys
import events, monitor as M
sys.path.insert(0, os.path.join(M.ROOT, "tools", "strong-dip-finder", "scripts"))
import dip as K

OUT = os.path.join(M.ROOT, "monitor", "dip.json")
MAX_OPEN, MAX_BUYS = 3, 5   # part of the tested rule: open trades at once, and stock buys a month (10 free orders)
UTC, DAY = dt.timezone.utc, dt.timedelta(days=1)
LAG = dt.timedelta(minutes=10)   # after a day ends, for the last prices to arrive. An order must end before the next scan, so both use it
EARLY = {"2026-12-24", "2027-11-26"}   # New York closes at 13:00 (the same list as NYSE_EARLY in app.js)
WEEKDAY = ["ב'", "ג'", "ד'", "ה'", "ו'", "שבת", "א'"]


def call(f, **k):
    """Run a command of the tested script and read its JSON answer."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out): f(argparse.Namespace(**k))
    return json.loads(out.getvalue())


# ---------- calendar ----------
def zone(kind): return M.NY if kind == "stock" else UTC
def opens(kind, day): return dt.datetime.combine(day, dt.time(9, 30) if kind == "stock" else dt.time(0), zone(kind))
def closes(kind, day): return dt.datetime.combine(day, dt.time(13 if str(day) in EARLY else 16), M.NY) if kind == "stock" else opens(kind, day + DAY)
def next_day(kind, day): return K.next_session(day) if kind == "stock" else day + DAY

def last_candle(kind, now):
    """The newest day whose candle is finished."""
    now -= LAG; day = now.astimezone(zone(kind)).date()
    while now < closes(kind, day) or (kind == "stock" and (day.weekday() > 4 or str(day) in K.HOLIDAYS)): day -= DAY
    return day

def blocked(kind, day, sell=False):
    """Days on which the rule, Shabbat or a holiday leaves no order. A coin's day starts at night, so it is judged by its morning."""
    wd = day.weekday(); acts = opens(kind, day) if kind == "stock" else opens(kind, day) + dt.timedelta(hours=8)
    return wd == (4 if kind == "stock" else 5) or (kind == "crypto" and wd == 4 and not sell) or M.is_shabbat(acts)

def when(kind, day):
    """The day in Israel time: "יום ד' 23.12, 16:30 עד 23:00"."""
    a, b = opens(kind, day).astimezone(M.IL), closes(kind, day).astimezone(M.IL)
    return f"יום {WEEKDAY[a.weekday()]} {a.day}.{a.month}, {a:%H:%M} עד {b:%H:%M}" + ("" if a.date() == b.date() else " למחרת")


# ---------- an open order or trade ----------
def follow(sid, st, state, journal, now, cache):
    c = st["sc"]; key, kind = c["key"], c["kind"]; day = dt.date.fromisoformat(st["day"]); link = f"{M.SITE}#{key}"
    bars = M.data_for({**c, "entry_tf": "15m"}, cache)[1]
    date = lambda b: dt.datetime.fromtimestamp(b["t"], zone(kind)).date()

    if st["status"] == "order":
        B = [b for b in bars if date(b) == day and b["t"] + 900 > st["from"]]; hit = next((b for b in B if b["low"] <= c["entry"]), None)
        if not hit:
            if now - LAG >= closes(kind, day) + (dt.timedelta(0) if B else 3 * DAY):
                journal.append({"id": sid, "key": key, "kind": kind, "side": "bull", "tf": "1d", "setup": "dip", "published": c["published"],
                                "entry": c["entry"], "stop": c["stop"], "t1": None, "outcome": "cancelled"})
                M.send(f"⚪ {key}: המחיר לא ירד עד הלימיט ({M.fmt(c['entry'])}), אז אין עסקה\nאם הפקודה עוד פתוחה, בטל אותה", sid)
                del state[sid]
            return
        E = min(B[0]["open"], c["entry"])          # a stock can open under the limit
        c["stop"] = E - (c["entry"] - c["stop"])   # the same distance from the real price
        c["entry"] = E
        st.update(status="triggered", trig_price=E, trig_t=hit["t"])
        journal.append({"id": sid, "key": key, "kind": kind, "side": "bull", "tf": "1d", "setup": "dip", "published": c["published"], "triggered": M.iso(hit["t"]),
                        "entry": E, "stop": c["stop"], "t1": None, "tgt": None, "qty": st["qty"], "ok": True, "outcome": "open",
                        **({"free": bool(M.RULES["free_orders"])} if kind == "stock" else {})})
        M.send(f"✅ {key}: המחיר הגיע ללימיט, הקנייה ב-{M.fmt(E)}\nודא שהסטופ {M.fmt(c['stop'])} פעיל. מתי למכור? תקבל כאן הודעה\n{link}", sid)

    J = M.jget(journal, sid)
    def finish(price, text):
        M.score(J, price); del state[sid]
        M.send(f"{text}\nהתוצאה לפי הכלל: {M.usd(J['pnl'])}. יצא לך מחיר אחר? רשום אותו בדף התוצאות\n{link}", sid)

    sell = st.get("sell") and dt.date.fromisoformat(st["sell"])
    hit = next((b for b in bars if b["t"] >= st["trig_t"] and b["low"] <= c["stop"] and not (sell and date(b) >= sell)), None)
    if hit:
        return finish(c["stop"] if hit["t"] == st["trig_t"] else min(hit["open"], c["stop"]), f"⛔ {key}: לצאת עכשיו\nסטופ {M.fmt(c['stop'])} נגע")

    done = last_candle(kind, now)
    if not sell and done >= day and st.get("seen") != str(done):
        # the stop was checked above, on the exchange's own prices, so the script gets one that is never reached
        r = call(K.cmd_exit, symbol=key, bought=str(day), entry=st["trig_price"], stop=1e-9)
        if r.get("last_candle") == str(done):
            st["seen"] = str(done)
            if r["action"].startswith("sell"):
                sell = next_day(kind, done)
                while blocked(kind, sell, sell=True): sell = next_day(kind, sell)
                st["sell"] = str(sell)
                if now < opens(kind, sell): M.send(f"🔔 {key}: למכור בפתיחה, {when(kind, sell)}\nהכלל: המחיר נסגר מעל הממוצע של 5 ימים, או שעברו 10 ימי מסחר. עד אז הסטופ נשאר\n{link}", sid)
    first = sell and next((b for b in bars if date(b) >= sell), None)   # or the next day with trading, if the market was closed after all
    if first: finish(first["open"], f"🔔 {key}: למכור עכשיו")


# ---------- a company report is coming, and he may be in the trade ----------
def report_days(e):
    """(the last day before the report day on which he can trade, the last day he can still sell before the report). The second is the report day
    itself when the report comes after the close."""
    r = dt.datetime.fromtimestamp(e["next"], M.NY); day = r.date() - DAY
    works = lambda d: d.weekday() < 5 and str(d) not in K.HOLIDAYS and not blocked("stock", d, sell=True)
    while not works(day): day -= DAY
    return day, r.date() if r.hour >= 16 and works(r.date()) else day

def before_report(sid, st, e, journal, now, cache):
    """Once for every report. A swing trade is sold: in the test the average was the same as staying, with more winners and without the big losses.
    In a long-term or a dip trade it is his decision. The numbers in the message are from the test (rules.json: tested.report)."""
    c = st["sc"]; dip = sid.startswith("DIP|"); swing = not dip and c.get("style", "swing") == "swing"; d = events.days_to_report(e)
    if c["kind"] != "stock" or st.get("sell") or d is None or d > 10 or M.is_shabbat(): return
    first, last = report_days(e); day = str(dt.datetime.fromtimestamp(e["next"], M.NY).date())
    if st.get("told") == day or not opens("stock", first) <= now < closes("stock", last): return
    price, is_open = M.data_for({**c, "entry_tf": "15m"}, cache)[2:]
    if swing and not is_open: return   # sold at a real price only
    st["told"] = day; key = c["key"]; t = M.RULES.get("tested", {}).get("report", {}).get("dip" if dip else "swing"); end = closes("stock", last).astimezone(M.IL)
    until = f"היום עד {end:%H:%M}" if last == now.astimezone(M.NY).date() else f"עד יום {WEEKDAY[end.weekday()]} {end.day}.{end.month} ב-{end:%H:%M}"
    money = M.usd(M.pnl("stock", st["qty"], st.get("in_price", st["trig_price"]), price, M.was_free(M.jget(journal, sid))))
    test = ([f"בבדיקה על {t[0]:,} עסקאות כאלה" + (" בלבד" if t[0] < 100 else "") + f", בסיכון של ${M.TEST_RISK}:", f"• מכרו לפני הדוח: {t[1]}% הצלחה, {M.usd(t[2])} לעסקה, ההפסד הגדול ${t[3]}",
             f"• נשארו: {t[4]}% הצלחה, {M.usd(t[5])} לעסקה, ההפסד הגדול ${t[6]}"] if t else [])
    if swing:
        J = M.jget(journal, sid); M.score(J, price); st["status"] = "sold"   # the alerts stop here, and the results page shows this price
        if J: J["before_report"] = True
        study = st.get("study")   # his own price is unknown
        lines = [f"🔔 {key}: " + ("אם נכנסת לתוכנית ללימוד, למכור לפני הדוח הכספי" if study else "למכור עכשיו, לפני הדוח הכספי"), f"הדוח ב-{events.report_text(e)}. בסווינג לא נשארים בעסקה בזמן דוח", f"המחיר עכשיו {M.fmt(price)}" + ("" if study else f", התוצאה: {money}"),
                 f"לא עכשיו? אפשר {until}. אחרי המכירה בטל את הסטופ ואת היעד", *test, "יצא לך מחיר אחר? רשום אותו בדף התוצאות"]
    else:
        lines = [f"📅 {key}: דוח כספי ב-{events.report_text(e)}", f"אם אתה בעסקה, אפשר למכור לפניו {until}", f"המחיר האחרון: {M.fmt(price)}" if st.get("study") else f"מכירה לפי המחיר האחרון ({M.fmt(price)}): {money}",
                 f"הסטופ ({M.fmt(c['stop'])}) לא תמיד מגן: אחרי דוח המניה יכולה להיפתח מתחתיו", *(test if dip else ["בטווח ארוך תמיד יש דוחות בדרך, אז זו רק תזכורת"]),
                 "מכרת? רשום את המחיר בדף התוצאות"]
    M.send("\n".join([*lines, f"{M.SITE}#{key}"]), sid)


# ---------- is there a new setup? ----------
def scan(kind, book, state, journal, now, EV):
    day = last_candle(kind, now); old = book.get(kind, {})
    if old.get("day") == str(day): return
    stock = kind == "stock"; account, risk = M.money(kind)
    r = call(K.cmd_scan, only="stocks" if stock else "coins", symbols=None, json=True, account=account, risk=risk, free_left=10)   # only the prices are used: the size is worked out below
    partial = stock and r["sp500"]["date"] != str(day) or r["checked"] < 0.9 * r["asked"]
    if partial:   # the data isn't all there yet: try again in a quarter of an hour, and give up after six times
        tries = old.get("tries", 0) + 1 if old.get("trying") == str(day) else 1
        print(f"dips, {kind}: data for {day} not complete ({r['checked']} of {r['asked']}, S&P 500 at {r['sp500']['date']}), try {tries}")
        if tries < 6: book[kind] = {**old, "trying": str(day), "tries": tries}; return
        r["setups"] = []

    od = next_day(kind, day); open_ = [s for k, s in state.items() if k.startswith("DIP|")]; staying = [s for s in open_ if not s.get("sell")]
    bought = sum(j.get("setup") == "dip" and j["kind"] == "stock" and str(j.get("triggered", ""))[:7] == str(od)[:7] for j in journal)
    slots = min(MAX_OPEN - len(staying), MAX_BUYS - bought if stock else MAX_OPEN); cash = account - sum(s["qty"] * s["sc"]["entry"] for s in staying if s["sc"]["kind"] == kind)
    skipped = []
    if now > closes(kind, od) - dt.timedelta(hours=2): r["setups"] = []   # the scan itself came late: no time left for the order
    for x in r["setups"]:
        sym, lim, stop = x["symbol"], x["limit_buy"], x["stop"]
        if x["data_day"] != str(day) or sym in {s["sc"]["key"] for s in open_}: continue
        q = min(M.size(kind, lim, stop), max(0, cash) / lim); q = int(q) if stock else M.coin_qty(sym, q, lim); free = bool(M.RULES["free_orders"])
        # this text is public: no amounts of his
        why = ("הפקודה הייתה ליום שישי, לשבת או לחג" if blocked(kind, od) else f"כבר יש {MAX_OPEN} עסקאות פתוחות, או {MAX_BUYS} קניות החודש" if slots <= 0
               else "נגמרו הפעולות בלי עמלה, ובסיכון שהגדרת העמלה אוכלת את הרווח" if stock and not M.dip_pays(kind, free)
               else ("אפילו מניה אחת גדולה מדי לחשבון או לסיכון שהגדרת" if stock else "בסיכון שהגדרת הפקודה קטנה מהמינימום של בינאנס") if q <= 0 else "")
        if why: skipped.append({"symbol": sym, "why": why}); continue
        slots -= 1; cash -= q * lim; sid = f"DIP|{sym}|{od}"
        c = {"key": sym, "kind": kind, "symbol": sym.replace(".", "-"), "published": M.iso(M.NOW), "side": "bull", "title": "ירידה חדה במגמה חזקה",
             "entry": lim, "entry_op": "limit", "entry_tf": "1d", "stop": stop, "targets": []}
        state[sid] = {"status": "order", "hit": [], "day": str(od), "from": M.NOW, "n": MAX_OPEN - slots, "qty": q, "name": x["name"], "sc": c}
        t = M.RULES.get("tested", {}).get("dip", {}).get(kind)
        events.update(EV, {sym: c["symbol"] + ("" if stock else "-USD")}, news_age=300); e = EV.get(sym)
        paid = "" if not stock else " אחרי עמלה" if not free else f". נגמרו לך הפעולות בלי עמלה? {'אז זה' if M.dip_pays(kind, False) else 'אז מוותרים: זה רק'} {M.usd(M.dip_average(kind, False))}"
        M.send("\n".join([f"🔵 {sym}: יש עסקה לפי הכלל שנבדק", *([] if M.MINE else ["⚠️ לא הצלחתי לקרוא את הסכומים שלך, אז הכמות כאן לא נכונה. קח אותה מהאתר, ולחץ שם \"שמור\" בהגדרות"]),
            f"{x['name']}: ירידה חדה במגמה חזקה, {x['above_200day_pct']}% מעל ממוצע 200 הימים",
            "1. מוותרים אם " + ("הכותרות מדברות על הונאה או רכישה" if stock else "יש חדשות על פריצה למטבע או מחיקה מבורסה"),
            f"2. פקודת קנייה בלימיט {M.fmt(lim)}, כמות: {M.qty_txt(kind, q)}. רק ל{when(kind, od)}",
            f"3. סטופ {M.fmt(stop)} {'מיד אחרי שנקנתה' if stock else 'יחד עם הקנייה'}. ההפסד שם: {M.usd(M.pnl(kind, q, lim, stop, free))}", "4. לא נקנתה באותו יום? מבטלים ולא רודפים",
            *([f"בבדיקה {t[1]}% הצליחו. בסיכון שלך זה בממוצע {M.usd(M.dip_average(kind, free))} לעסקה{paid}"] if t else []), *([events.report_line(e, c["symbol"])] if stock else [])]) + events.news_text(e) + f"\n{M.SITE}#{sym}", sid)
    book[kind] = {"day": str(day), "order_day": str(od), "checked": r["checked"], "failed": partial, "strong": r["strong_total"], "skipped": skipped,
                  "watch": [{"symbol": w["symbol"], "above": w["above_200day_pct"], "rsi2": w["rsi2"]} for w in r["strong_but_no_dip_yet"][:5]]}
    if stock: book["sp500"] = {"ok": r["sp500"]["ok"], "close": r["sp500"]["last_close"], "average": r["sp500"]["average_200"], "rising": r["sp500"]["average_rising"]}
    print(f"dips, {kind}: candle of {day}, {r['checked']} checked, {len(r['setups'])} setups, {len(skipped)} skipped")


def main():
    now = dt.datetime.fromtimestamp(M.NOW, UTC); (state, journal), EV = M.read(), events.load()
    book = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    before, cache, blind = json.dumps([state, journal, book], sort_keys=True), {}, []
    # one broken symbol or one bad answer must not stop the rest
    for sid in [k for k in state if k.startswith("DIP|")]:
        try: follow(sid, state[sid], state, journal, now, cache)
        except Exception as e: print(f"{sid}: {type(e).__name__}: {e}"); blind.append(sid)
    for sid, st in state.items():
        if sid[0] == "_" or st.get("status") != "triggered" or not (sid.startswith("DIP|") or st.get("in_price") or st.get("study")): continue   # open trades: bought by the dip rule, approved, or for learning
        try: before_report(sid, st, EV.get(st["sc"]["key"]), journal, now, cache)
        except Exception as e: print(f"{sid}: {type(e).__name__}: {e}")
    for kind in ("stock", "crypto"):
        try: scan(kind, book, state, journal, now, EV)
        except Exception as e: print(f"dips, {kind}: {type(e).__name__}: {e}")
    book["trades"] = [{"symbol": s["sc"]["key"], "name": s["name"], "kind": s["sc"]["kind"], "status": s["status"], "day": s["day"], "entry": s["sc"]["entry"],
                       "stop": s["sc"]["stop"], "sell": s.get("sell")}   # in the order they were found: each one gets what the ones before it left of the account
                      for k, s in sorted(state.items(), key=lambda x: (x[1].get("from", 0), x[1].get("n", 0)) if x[0].startswith("DIP|") else (0, 0)) if k.startswith("DIP|")]
    if M.QUEUE: state["_queue"] = state.get("_queue", []) + M.QUEUE
    if M.UNSENT: state["_unsent"] = state.get("_unsent", []) + M.UNSENT
    if json.dumps([state, journal, book], sort_keys=True) != before:
        M.write(state, journal)
        json.dump(book, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
        print("dips changed")
    events.save(EV, EV)
    if blind: sys.exit("no prices for an open order or trade: " + ", ".join(blind))   # a failed run, so watchdog.py tells him if it happens twice in a row


if __name__ == "__main__":
    main()
