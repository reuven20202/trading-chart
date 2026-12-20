#!/usr/bin/env python3
"""
Background analysis for the site's "נתח עכשיו" button (runs in GitHub Actions, free):
  1. data: tools/chart-analyst/analyze.py on the style's two timeframes (+ SEC fundamentals file, Yahoo headlines)
  2. reasoning: Google Gemini (free tier) reads the numbers and the chart image and writes the analysis as JSON
  3. checks in code: scenario fields are validated, every plan is backtested (plan_backtest.py), sized by
     Reuven's rules (rules.json), and checked against the next earnings date
  4. publish: tools/chart-analyst/publish.py writes analysis/<KEY>.json; a Telegram message says it's ready

  python3 tools/gemini_analyze.py TSLA swing quick
Secrets (env): GEMINI_API_KEY (required), FMP_API_KEY (earnings date), TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID.
"""
import base64, json, math, os, re, subprocess, sys, time, urllib.parse, urllib.request, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CA = os.path.join(ROOT, "tools", "chart-analyst")
WORK = os.path.join(ROOT, ".work")
STYLES = {"swing": ("1d", "4h", "סווינג", 21), "day": ("1h", "15m", "מסחר יומי", 1), "long": ("1wk", "1d", "טווח ארוך", 120)}
SITE = "https://reuven20202.github.io/trading-chart/"


def log(*a): print(*a, flush=True)


def get_json(url, data=None, headers=None, timeout=120):
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def run_analyze(sym, tf):
    out = subprocess.run([sys.executable, os.path.join(CA, "analyze.py"), sym, "--tf", tf, "--out", WORK],
                         capture_output=True, text=True, timeout=240)
    if out.returncode != 0:
        raise SystemExit(f"analyze.py {tf} failed: {out.stderr[-400:]}")
    t = out.stdout
    summary = json.loads(t[:t.rfind("CHART:")])
    png = t[t.rfind("CHART:") + 6:].strip()
    js = png[:-4] + ".json"
    return summary, png, js


def news(sym):
    try:
        j = get_json("https://query1.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode({"q": sym, "quotesCount": 0, "newsCount": 8}))
        return [{"title": n.get("title"), "publisher": n.get("publisher"),
                 "time": dt.datetime.fromtimestamp(n.get("providerPublishTime", 0), dt.timezone.utc).strftime("%Y-%m-%d %H:%M")}
                for n in j.get("news", [])]
    except Exception as e:
        return [{"error": str(e)}]


# ---------- Gemini ----------
def pick_models(key):
    try:
        ms = get_json(f"https://generativelanguage.googleapis.com/v1beta/models?pageSize=200&key={key}").get("models", [])
    except Exception:
        ms = []
    names = []
    for m in ms:
        n = m["name"].split("/")[-1]
        if "generateContent" not in m.get("supportedGenerationMethods", []): continue
        if not n.startswith("gemini"): continue
        if any(x in n for x in ("lite", "tts", "image", "embedding", "live", "audio", "vision", "thinking-exp", "nano", "robotics", "computer")): continue
        names.append(n)
    ver = lambda n: float((re.findall(r"gemini-(\d+(?:\.\d+)?)", n) or ["0"])[0])
    rank = lambda n: ((2 if "pro" in n else 1 if "flash" in n else 0), ver(n), "preview" not in n and "exp" not in n)
    names = sorted(set(names), key=rank, reverse=True)
    return names[:4] or ["gemini-2.5-pro", "gemini-2.5-flash"]


def gemini(key, prompt, images):
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/png", "data": base64.b64encode(open(p, "rb").read()).decode()}} for p in images]
    body = json.dumps({"contents": [{"role": "user", "parts": parts}],
                       "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"}}).encode()
    last = None
    for model in pick_models(key):
        for attempt in range(2):
            try:
                log("Gemini model:", model)
                r = get_json(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                             data=body, headers={"Content-Type": "application/json"}, timeout=240)
                txt = "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
                txt = txt.strip().removeprefix("```json").removesuffix("```").strip()
                return json.loads(txt), model
            except urllib.error.HTTPError as e:
                last = f"{model}: HTTP {e.code}"
                log(last)
                if e.code == 429 and attempt == 0: time.sleep(20); continue
                break
            except Exception as e:
                last = f"{model}: {type(e).__name__}"; log(last); break
    raise SystemExit("Gemini failed: " + str(last))


def trim(summary):
    s = dict(summary); s.pop("site", None)
    return s


PROMPT = """אתה אנליסט טכני מנוסה. נתח את {sym} עבור ראובן, סוחר מתחיל שמתרגל בחשבון דמו. סגנון: {style_he} (טווח כניסה {entry_tf}, טווח גבוה {high_tf}). עומק: {depth_he}.
יש לך נתונים מספריים מדויקים (JSON) ותמונה של הגרף{img_note}. השתמש רק בנתונים האלה. אל תמציא מספרים, אל תמציא חדשות, ואל תשתמש בידע חיצוני על המחיר.

כללים:
- אל תגיד שהמחיר "יעלה" או "ירד". תן נטייה, תנאים שמאשרים או מבטלים אותה, והסתברות היסטורית כנה (קרוב ל-50% = אין יתרון).
- טריגר = סגירת נר בטווח {entry_tf} מעבר לרמה אמיתית (התנגדות/תמיכה/קו מגמה/ממוצע). סטופ מעבר למבנה אמיתי, לא צמוד מדי (לפחות כ-0.8 ATR). יעדים ברמות הבאות האמיתיות.
- הכללים שלו: סיכון $20 לעסקה כולל עמלות, עמלה $4.90 לכל צד במניות, 0.1% בקריפטו, יחס רווח-סיכון מינימלי 2.
- אם יש דוח רבעוני בתוך זמן ההחזקה (כ-{hold_days} ימים), ציין זאת בכותרת.
- כתוב בעברית פשוטה וברורה. זה ניתוח לימודי, לא המלצת השקעה.

החזר JSON בלבד, בדיוק במבנה הזה:
{{
 "bias": "bullish" | "bearish" | "neutral",
 "bias_strength": מספר 0-100,
 "score": מספר 0-100 (0 דובי מאוד, 50 ניטרלי, 100 שורי מאוד),
 "headline": "משפט או שניים: השורה התחתונה",
 "scenarios": [
  {{"side": "bull", "title": "תרחיש שורי: ...", "trigger": "סגירת נר ... מעל X", "entry": X, "entry_op": "above", "entry_tf": "{entry_tf_code}", "stop": S (מתחת ל-X), "targets": [T1, T2] (מעל X, מהקרוב לרחוק), "invalidation": "...", "text": "שורת הקשר"}},
  {{"side": "bear", "title": "תרחיש דובי: ...", "trigger": "סגירת נר ... מתחת ל-Y", "entry": Y, "entry_op": "below", "entry_tf": "{entry_tf_code}", "stop": Z (מעל Y, המחיר שמבטל), "targets": [B1, B2] (מתחת ל-Y), "invalidation": "...", "text": "..."}}
 ],
 "extra_levels": [{{"price": P, "type": "support" | "resistance", "label": "..."}}],
 "sections": [{{"title": "מגמה", "items": ["..."]}}, {{"title": "מומנטום", "items": ["..."]}}, {{"title": "מצב השוק", "items": ["..."]}}{extra_sections}]
}}

נתוני טווח הכניסה ({entry_tf}):
{entry_json}

נתוני הטווח הגבוה ({high_tf}):
{high_json}
{more}"""


def main():
    sym_in = (sys.argv[1] if len(sys.argv) > 1 else "").strip().upper()
    style = (sys.argv[2] if len(sys.argv) > 2 else "swing").strip().lower()
    depth = (sys.argv[3] if len(sys.argv) > 3 else "quick").strip().lower()
    if not re.fullmatch(r"[A-Z0-9.^=-]{1,15}", sym_in): sys.exit("bad symbol")
    if style not in STYLES: style = "swing"
    if depth not in ("quick", "full"): depth = "quick"
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key: sys.exit("GEMINI_API_KEY secret is missing")
    os.makedirs(WORK, exist_ok=True)
    high_tf, entry_tf, style_he, hold = STYLES[style]

    entry, entry_png, entry_js = run_analyze(sym_in, entry_tf)
    high, high_png, high_js = run_analyze(sym_in, high_tf)
    sym, kind = entry["symbol"], entry["kind"]
    key_site = entry["site"]["key"]

    more = ""
    if depth == "full":
        if kind == "stock":
            fp = os.path.join(ROOT, "data", "fundamentals", key_site + ".json")
            if os.path.exists(fp):
                f = json.load(open(fp))
                more += "\nדוחות כספיים מ-SEC (רבעונים אחרונים) וקניות/מכירות של מנהלים ב-90 יום:\n" + json.dumps(
                    {"quarters": f.get("quarters", [])[-5:], "ttm": f.get("ttm"), "insiders": f.get("insiders")}, ensure_ascii=False)
        more += "\nכותרות חדשות אחרונות (Yahoo Finance; כותרות בלבד, לא עובדות מאומתות):\n" + json.dumps(news(key_site if kind == "stock" else sym), ensure_ascii=False)
    extra_sections = (', {"title": "חדשות ודוחות", "items": ["..."]}' if depth == "full" and kind == "stock" else
                      ', {"title": "חדשות", "items": ["..."]}' if depth == "full" else "")
    entry_tf_code = {"1wk": "1d"}.get(entry_tf, entry_tf)
    prompt = PROMPT.format(sym=key_site, style_he=style_he, entry_tf=entry_tf, high_tf=high_tf, entry_tf_code=entry_tf_code,
                           depth_he="מלא" if depth == "full" else "מהיר", hold_days=hold,
                           img_note=" (טווח הכניסה והטווח הגבוה)" if depth == "full" else " (טווח הכניסה)",
                           extra_sections=extra_sections,
                           entry_json=json.dumps(trim(entry), ensure_ascii=False, default=str),
                           high_json=json.dumps(trim(high), ensure_ascii=False, default=str), more=more)
    imgs = [entry_png] + ([high_png] if depth == "full" else [])
    T, model = gemini(key, prompt, imgs)

    # ---------- checks in code ----------
    rules = {"risk_usd": 20, "stock_commission_per_side": 4.9, "crypto_fee_pct_per_side": 0.1, "account": 1000}
    try: rules.update(json.load(open(os.path.join(ROOT, "rules.json"))))
    except Exception: pass
    price = float(entry["price"])
    checks = []
    good = []
    for sc in T.get("scenarios", []):
        try:
            sc["entry"], sc["stop"] = float(sc["entry"]), float(sc["stop"])
            sc["targets"] = [float(x) for x in sc.get("targets", [])][:3]
        except Exception:
            continue
        bull = sc.get("side") == "bull"
        sc["entry_op"] = "above" if bull else "below"
        sc["entry_tf"] = entry_tf_code
        if bull and not (sc["stop"] < sc["entry"] and all(t > sc["entry"] for t in sc["targets"]) and sc["targets"]): continue
        if not bull and not (sc["stop"] > sc["entry"] and all(t < sc["entry"] for t in sc["targets"]) and sc["targets"]): continue
        bt = subprocess.run([sys.executable, os.path.join(CA, "plan_backtest.py"), sym_in, "--tf", entry_tf_code if entry_tf != "1wk" else "1d",
                             "--entry", str(sc["entry"]), "--stop", str(sc["stop"]), "--target", str(sc["targets"][0]),
                             "--op", sc["entry_op"]], capture_output=True, text=True, timeout=180)
        try:
            b = json.loads(bt.stdout)
            line = (f"{'שורי' if bull else 'דובי'}: בדיקה לאחור של {b['signals']} פריצות דומות ב-{key_site}: "
                    f"{b['win_rate_pct']}% הגיעו ליעד, {b['stop_rate_pct']}% לסטופ, ממוצע {b['avg_R']}R "
                    f"(נקודת איזון {b['breakeven_win_rate_pct']}%)." + (" מדגם קטן." if b["signals"] < 15 else ""))
            if b["avg_R"] is not None and b["avg_R"] < 0 and b["signals"] >= 15:
                line += " ⚠️ התוכנית הזו לא הרוויחה בעבר על הסמל הזה."
            checks.append(line)
        except Exception:
            checks.append("בדיקה לאחור לא הצליחה לרוץ.")
        if bull:
            E, S, T1 = sc["entry"], sc["stop"], sc["targets"][0]
            if kind == "crypto":
                f = rules["crypto_fee_pct_per_side"] / 100
                q = min(rules["risk_usd"] / ((E - S) + (E + S) * f), rules["account"] / (E * (1 + f)))
                loss = (E - S) * q + (E + S) * q * f; prof = (T1 - E) * q - (E + T1) * q * f
            else:
                c = rules["stock_commission_per_side"]
                q = max(0, min(math.floor((rules["risk_usd"] - 2 * c) / (E - S)), math.floor((rules["account"] - c) / E)))
                loss = (E - S) * q + 2 * c; prof = (T1 - E) * q - 2 * c
            if q <= 0:
                verdict = f"❌ לא עובר את הכללים: גם יחידה אחת מסכנת יותר מ-${rules['risk_usd']:.0f}."
            elif prof < 2 * loss:
                verdict = f"❌ לא עובר את הכללים: יחס {prof / loss:.2f} ליעד הראשון (מינימום 2)."
            else:
                verdict = f"✅ עובר את הכללים: סיכון ${loss:.2f}, רווח ביעד הראשון ${prof:.2f} ({prof / loss:.2f}R)."
            sc["text"] = (sc.get("text", "") + " " + verdict).strip()
            checks.append(verdict)
        good.append(sc)
    if not good:
        sys.exit("Gemini returned no valid scenarios")
    T["scenarios"] = good
    earn = entry.get("earnings") or {}
    if earn.get("days_until") is not None and earn["days_until"] <= hold:
        msg = f"⚠️ דוח רבעוני בעוד {earn['days_until']} ימים ({earn['next_date']}), בתוך זמן ההחזקה. לפי הכללים: לא להיכנס לפני הדוח, או לצאת לפניו."
        T["headline"] = msg + " " + T.get("headline", "")
        checks.append(msg)
    T.setdefault("sections", []).append({"title": "בדיקות אוטומטיות", "items": checks + [
        f"נכתב אוטומטית על ידי Gemini ({model}) מהנתונים של הכלים. ניתוח מעמיק יותר: הניתוח היומי של Claude ב-14:40."]})
    T["headline"] = ("⚡ " if depth == "quick" else "🔬 ") + f"{style_he} · " + T.get("headline", "")

    tp = os.path.join(WORK, key_site + "_text.json")
    json.dump(T, open(tp, "w"), ensure_ascii=False, indent=1)
    subprocess.run([sys.executable, os.path.join(CA, "publish.py"), "--summary", entry_js, "--extra-summary", high_js,
                    "--text", tp, "--repo", ROOT], check=True)
    # telegram
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        bull = next((s for s in good if s["side"] == "bull"), None)
        lines = [f"🧠 ניתוח חדש ל-{key_site} מוכן ({style_he}, {'מלא' if depth == 'full' else 'מהיר'})", T["headline"][:300]]
        if bull: lines.append(f"כניסה מעל {bull['entry']:g} · סטופ {bull['stop']:g} · יעד {bull['targets'][0]:g}")
        lines.append(SITE + "#" + key_site)
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                data=urllib.parse.urlencode({"chat_id": chat, "text": "\n".join(lines), "disable_web_page_preview": "true"}).encode()), timeout=20)
        except Exception as e:
            log("telegram failed:", type(e).__name__)
    log("done", key_site)


if __name__ == "__main__":
    main()
