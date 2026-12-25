#!/usr/bin/env python3
"""
Publish an analysis to Reuven's chart site (GitHub repo reuven20202/trading-chart).

  python3 publish.py --summary out/BTC_USD_1d.json --text text.json --repo /path/to/trading-chart [--push]

--summary : the JSON written by analyze.py (its "site" part gives levels + trendlines)
--text    : JSON written by Claude, in Hebrew:
  {
    "bias": "bullish|bearish|neutral", "bias_strength": 0-100, "score": 0-100 (0 = very bearish, 100 = very bullish),
    "headline": "...", "style": "swing|day|long",
    "scenarios": [{"side":"bull|bear|neutral","title":"...","trigger":"...","targets":[...],"invalidation":"...","text":"..."}],
    "sections": [{"title":"...","body":"line\\nline"} or {"title":"...","items":["...","..."]}],
    "markers": [{"time": unix, "position":"aboveBar|belowBar", "text":"...", "color":"#..."}],   (optional)
    "extra_levels": [{"price": n, "type":"support|resistance|fib", "label":"..."}],               (optional)
    "drop_levels": [prices to remove]                                                            (optional)
  }
Writes analysis/<KEY>.json and updates analysis/index.json. With --push it commits and pushes.
It also runs plan_backtest.py on the bull plan and writes the result into the scenario ("past"): the site's card and the Telegram message show it.
"""
import argparse, json, os, subprocess, sys, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan_backtest as B

ap = argparse.ArgumentParser()
ap.add_argument("--summary", required=True)
ap.add_argument("--extra-summary", action="append", default=[], help="other timeframes' summaries: their trendlines are added too")
ap.add_argument("--text", required=True)
ap.add_argument("--repo", required=True)
ap.add_argument("--push", action="store_true")
a = ap.parse_args()

S = json.load(open(a.summary)); T = json.load(open(a.text))
if T.get("style") not in (None, "swing", "day", "long"): raise SystemExit("style must be swing, day or long")   # it decides what a coming company report does to the plan
site = S["site"]; key = site["key"]
levels = [l for l in site["levels"] if round(l["price"], 4) not in {round(x, 4) for x in T.get("drop_levels", [])}]
levels += T.get("extra_levels", [])
trend = list(site["trendlines"])
for p in a.extra_summary:
    for t in json.load(open(p))["site"]["trendlines"]:
        t = dict(t); t["color"] = "#80deea" if t["kind"] == "support" else "#ffcc80"; trend.append(t)

out = {
    "key": key, "symbol": S["symbol"], "kind": site["kind"],
    "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    "price": S["price"], "timeframe": S["timeframe"],
    "bias": T.get("bias", "neutral"), "bias_strength": T.get("bias_strength"), "score": T.get("score", 50),
    "headline": T.get("headline", ""), "style": T.get("style"),
    "levels": levels, "trendlines": trend, "markers": T.get("markers", []),
    "scenarios": T.get("scenarios", []), "sections": T.get("sections", []),
}
for sc in out["scenarios"]:
    if sc.get("side") != "bull" or not (sc.get("entry") and sc.get("stop") and sc.get("targets")): continue
    try: sc["past"] = B.plan_past(S["symbol"], sc); print("success of the bull plan in the past:", sc["past"])
    except (Exception, SystemExit) as e: print("WARNING: the success rate of the bull plan is missing, so he will not see it. Publish again.", type(e).__name__, e)
d = os.path.join(a.repo, "analysis"); os.makedirs(d, exist_ok=True)
with open(os.path.join(d, key + ".json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
ix_path = os.path.join(d, "index.json")
ix = json.load(open(ix_path, encoding="utf-8")) if os.path.exists(ix_path) else []
ix = [x for x in ix if x["key"] != key]
ix.insert(0, {"key": key, "kind": out["kind"], "bias": out["bias"], "updated": out["updated"], "headline": out["headline"]})
with open(ix_path, "w", encoding="utf-8") as f:
    json.dump(ix, f, ensure_ascii=False, indent=1)
print("wrote", os.path.join(d, key + ".json"))

if a.push:
    g = lambda *c: subprocess.run(["git", "-C", a.repo, *c], check=True)
    g("add", "analysis")
    g("-c", "user.name=Claude", "-c", "user.email=noreply@anthropic.com", "commit", "-m", f"Analysis: {key} ({out['bias']})")
    g("-c", "push.negotiate=true", "push", "origin", "HEAD:main")
    print("pushed")
