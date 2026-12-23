#!/usr/bin/env python3
"""
The next company report and the latest headlines, for every symbol with a plan, a dip order or a place on the dip watch list.
monitor.py and dips.py look here before they say "enter", and the site shows it (monitor/events.json).

Source: Yahoo, no key. Report dates: once a day, one request for all symbols. Headlines: once an hour, and again right before an entry.
When Yahoo doesn't answer, the last known data stays and the next run tries again. Most report dates are estimates until a week or
two before the report, and the tags only mean that a word appeared in the title, so both help him look and never replace looking.
"""
import datetime as dt, email.utils, html, http.cookiejar, json, os, re, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "events.json")
NY = ZoneInfo("America/New_York")
SOON = 14   # days: from here on the next report gets a warning sign. What blocks a swing entry is in rules.json (report_days_swing)
UA = [("User-Agent", "Mozilla/5.0")]
YAHOO = "https://query1.finance.yahoo.com/"
# (look before buying?, what the title is about, words)
TAGS = [
    (True, "חקירה, תביעה או אזהרה", r"fraud|prob(e|es|ed|ing)|investigat\w*|subpoena\w*|lawsuits?|su(es|ed|ing)|recalls?|short[- ]sell\w*|delist\w*|halt(s|ed)?|bankrupt\w*|restat\w*|violat\w*|antitrust|hack(s|ed)?|data breach|exploit(ed)?|FDA (flags?|warns?|warning|rejects?|notice|probes?)|safety concerns?"),
    (True, "הנפקת מניות", r"(public|stock|share|equity|secondary) offering|offering of|convertible|dilut\w*"),
    (True, "רכישה או מיזוג", r"acqui(re|res|red|ring|sition)|merg(er|es|ing)|takeover|buyout"),
    (False, "תוצאות", r"earnings|results|quarter(ly)?|EPS|revenues?|Q[1-4]"),
    (False, "תחזית", r"guidance|outlook|forecasts?"),
    (False, "אנליסטים", r"upgrad\w*|downgrad\w*|price target|initiates? coverage"),
    (False, "מסירות", r"deliver(y|ies)"),
    (False, "הנהלה", r"resign\w*|steps? down|ousted|new C[EF]O|names .*C[EF]O"),
]
COIN = {"BTC": "bitcoin", "ETH": "ether(eum)?", "SOL": "solana", "XRP": "ripple", "BNB": "binance", "DOGE": "dogecoin", "ADA": "cardano", "LTC": "litecoin",
        "LINK": "chainlink", "AVAX": "avalanche", "DOT": "polkadot", "TRX": "tron", "BCH": "bitcoin cash", "XLM": "stellar"}
OPINION = re.compile(r"motley|fool\.com|trefis|zacks|24/7|247wallst|gurufocus|tikr|insider monkey|simply wall|sector update|top \w+ stories", re.I)


def today(): return dt.datetime.now(NY).date()

def load():
    try: return json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError): return {}


def report_dates(symbols):
    """{symbol: {next, sure, last, fund}} in one request, next and last being times of company reports. This page of Yahoo wants a cookie
    and a token, both free."""
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())); op.addheaders = UA
    try: op.open("https://fc.yahoo.com", timeout=10).read()
    except urllib.error.HTTPError: pass   # it answers with an error page, and the cookie comes with it
    token = urllib.parse.quote(op.open(YAHOO + "v1/test/getcrumb", timeout=10).read().decode())
    names = urllib.parse.quote(",".join(symbols))
    rows = json.load(op.open(f"{YAHOO}v7/finance/quote?symbols={names}&crumb={token}", timeout=10))["quoteResponse"]["result"]
    now, out = time.time(), {}
    for x in rows:
        nxt, last = x.get("earningsTimestampStart") or 0, x.get("earningsTimestamp") or 0   # once the next date is confirmed, both are the next one
        out[x["symbol"]] = {"next": nxt if nxt > now else None, "sure": x.get("isEarningsDateEstimate") is False,
                            "last": last if 0 < last <= now else None, "fund": x.get("quoteType") == "ETF"}
    return out


def headlines(symbol, keep=3):
    """The newest titles about this symbol from the last week: first the ones worth a look before buying, opinion pieces and lists last."""
    get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers=dict(UA)), timeout=10).read().decode("utf-8", "replace")
    q = urllib.parse.quote(symbol)
    coin = symbol.endswith("-USD")
    if coin:
        pick = lambda tag, x: html.unescape((re.search(f"<{tag}>(.*?)</{tag}>", x, re.S) or ["", ""])[1]).strip()
        rows = [{"t": int(email.utils.parsedate_to_datetime(pick("pubDate", x)).timestamp()), "title": pick("title", x), "url": pick("link", x)}
                for x in re.findall(r"<item>(.*?)</item>", get(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={q}&region=US&lang=en-US"), re.S)]
        name = symbol[:-4]; name = rf"\b({name}|{COIN.get(name, name)})\b"   # the feed is about coins in general
        rows = [{**r, "src": urllib.parse.urlparse(r["url"]).netloc.removeprefix("www.")} for r in rows if re.search(name, r["title"], re.I)]
    else:
        rows = [{"t": int(n["providerPublishTime"]), "title": n["title"], "url": n["link"], "src": n.get("publisher", "")}
                for n in json.loads(get(f"{YAHOO}v1/finance/search?q={q}&quotesCount=0&newsCount=20"))["news"]
                if symbol in (n.get("relatedTickers") or [])[:2]]   # mentioned first or second: about this company, not a list of many
    rows = [r for r in rows if r["url"].startswith("http") and time.time() - r["t"] < 7 * 86400]
    talk = lambda r: bool(OPINION.search(r["title"] + r["src"] + r["url"]))
    for r in rows:
        hit = next((t for t in TAGS[:1 if coin else None] if re.search(rf"\b({t[2]})\b", r["title"], re.I)), None)   # a coin has no shares, results or analysts
        r["tag"], r["look"] = hit and hit[1], bool(hit and hit[0] and not talk(r))
    rows.sort(key=lambda r: (not r["look"], talk(r), -r["t"]))
    uniq = {}
    for r in rows: uniq.setdefault(" ".join(r["title"].lower().removeprefix("update: ").split()[:5]), r)   # one story is often sent twice
    return list(uniq.values())[:keep]


def update(book, symbols, news_age=3600, dates_age=86400):
    """Refresh what is older than that (seconds). symbols = {name on the site: Yahoo symbol}. Returns book."""
    now = time.time()
    stocks = {k: s for k, s in symbols.items() if not s.endswith("-USD")}
    old = lambda e: now - e.get("dates_at", 0) > dates_age or last_report(e) == e.get("next")   # a day old, or the date it has is over
    if any(old(book.get(k, {})) for k in stocks):
        try:
            got = report_dates(sorted(set(stocks.values())))
            for k, s in stocks.items():
                if s not in got: continue
                e = book.setdefault(k, {}); was, last = e.get("next"), e.get("last")
                e.update(got[s], dates_at=int(now)); e["last"] = e["last"] or last
                # the date we had has passed, and the next one is a quarter away and not just moved by some days: that report is out
                if was and was < now and (e["next"] or 9e9) - was > 45 * 86400: e["last"] = max(e["last"] or 0, was)
        except Exception as x: print("report dates not available now:", type(x).__name__, x)
    for k, s in symbols.items():
        if now - book.get(k, {}).get("news_at", 0) <= news_age or time.time() - now > 40: continue   # when Yahoo is slow the alerts don't wait: the rest in the next run
        try: book.setdefault(k, {}).update(news=headlines(s), news_at=int(now))
        except Exception as x: print(f"{k}: headlines not available now: {type(x).__name__}")
    return book


def save(book, keep):
    """Write it for the site, without symbols that nobody follows any more."""
    book = {k: v for k, v in sorted(book.items()) if k in keep}
    if book != load(): json.dump(book, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)


# ---------- what it means for a trade ----------
def last_report(e):
    """When the last report came out: what Yahoo said, or the date we were waiting for, once it is over. 0 = unknown."""
    return max(e.get("last") or 0, e["next"] if (e.get("next") or 9e9) < time.time() else 0)

def days_to_report(e):
    """Days until the next report (0 = today), or None: unknown, or a fund, which has no reports."""
    if not e or not e.get("next"): return None
    d = (dt.datetime.fromtimestamp(e["next"], NY).date() - today()).days
    return d if d >= 0 else None

def report_text(e):
    """"27.1 (משוער), בעוד 35 ימים"."""
    d = days_to_report(e); r = dt.datetime.fromtimestamp(e["next"], NY)
    return f"{r.day}.{r.month}{'' if e.get('sure') else ' (משוער)'}, " + ("היום" if d == 0 else "מחר" if d == 1 else f"בעוד {d} ימים")

def report_line(e, symbol):
    """The line about the next report in a message that says to buy a stock. Nothing for a fund."""
    d = days_to_report(e)
    if d is None: return "" if (e or {}).get("fund") else f"⚠️ לא מצאתי את תאריך הדוח הבא. בדוק לפני הקנייה: https://finance.yahoo.com/quote/{symbol}"
    return f"⚠️ דוח כספי ב-{report_text(e)}. המניה יכולה לקפוץ אחריו מעבר לסטופ" if d <= SOON else f"הדוח הבא: {report_text(e)}"

def news_text(e, n=2):
    """Lines for a Telegram message, or nothing."""
    N = (e or {}).get("news") or []
    if not N: return ""
    look = next((x["tag"] for x in N if x["look"]), None)
    return ("\n⚠️ יש כותרת על " + look + ". קרא אותה לפני שאתה קונה" if look else "") + "\nכותרות אחרונות:" + "".join(f"\n• {x['title']} ({x['src']})" for x in N[:n])


if __name__ == "__main__":   # python3 monitor/events.py TSLA BTC-USD : what would be shown now
    import sys
    print(json.dumps(update({}, {s: s for s in sys.argv[1:]}), indent=1, ensure_ascii=False))
