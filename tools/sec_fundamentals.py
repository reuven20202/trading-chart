#!/usr/bin/env python3
"""
Quarterly fundamentals from SEC EDGAR (XBRL company facts) for the stocks on the watchlist
(or the symbols given as arguments). Writes data/fundamentals/<SYM>.json.

SEC requires a User-Agent that identifies the requester. It is read ONLY from the
SEC_USER_AGENT environment variable (a GitHub secret); it is never written to the repo.
"""
import json, os, sys, time, urllib.request, datetime as dt
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "fundamentals")
UA = os.environ.get("SEC_USER_AGENT", "").strip()

TAGS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss"],
    "eps_diluted": ["EarningsPerShareDiluted"],
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def days(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days


def series(facts, tags, unit):
    """Quarterly values by period end: 3-month entries, plus Q4 derived as FY minus the three quarters.
    Companies switch tags over the years, so every tag is read and merged (earlier tags in the list win)."""
    merged = {}
    for tag in tags:
        for e, v in _series_one(facts, tag, unit).items():
            merged.setdefault(e, v)
    return dict(sorted(merged.items()))


def _series_one(facts, tag, unit):
    for _ in (0,):
        node = facts.get("us-gaap", {}).get(tag)
        if not node or unit not in node.get("units", {}): continue
        rows = [r for r in node["units"][unit] if r.get("start") and r.get("form") in ("10-Q", "10-K", "10-Q/A", "10-K/A")]
        q, fy = {}, {}
        for r in sorted(rows, key=lambda r: r.get("filed", "")):
            d = days(r["start"], r["end"])
            if 80 <= d <= 100: q[r["end"]] = (r["start"], r["val"])
            elif 350 <= d <= 380: fy[r["end"]] = (r["start"], r["val"])
        for end, (start, val) in fy.items():
            if end in q: continue
            inside = [v for e, (s, v) in q.items() if s and s >= start and e < end]
            if len(inside) == 3:  # Q4 = FY minus Q1-Q3 (approximate for EPS)
                q[end] = (None, val - sum(inside))
        return {e: v for e, (_, v) in sorted(q.items())}
    return {}


def get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def insiders(cik, days_back=90, max_filings=40):
    """Open-market insider purchases (code P) and sales (code S) from Form 4 filings in the last N days."""
    sub = get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")["filings"]["recent"]
    cutoff = (dt.date.today() - dt.timedelta(days=days_back)).isoformat()
    buys, sells, people_buy, people_sell, filings = [], [], set(), set(), 0
    for form, date, acc, doc in zip(sub["form"], sub["filingDate"], sub["accessionNumber"], sub["primaryDocument"]):
        if date < cutoff: break
        if form != "4" or filings >= max_filings: continue
        filings += 1
        try:
            xml = get_text(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{doc.split('/')[-1]}")
            root = ET.fromstring(xml)
        except Exception:
            continue
        name = (root.findtext(".//reportingOwner/reportingOwnerId/rptOwnerName") or "").strip()
        title = (root.findtext(".//reportingOwner/reportingOwnerRelationship/officerTitle") or "").strip()
        if not title and (root.findtext(".//reportingOwner/reportingOwnerRelationship/isDirector") or "").strip() in ("1", "true"):
            title = "Director"
        for t in root.findall(".//nonDerivativeTable/nonDerivativeTransaction"):
            code = (t.findtext("transactionCoding/transactionCode") or "").strip()
            try:
                sh = float(t.findtext("transactionAmounts/transactionShares/value") or 0)
                px = float(t.findtext("transactionAmounts/transactionPricePerShare/value") or 0)
            except ValueError:
                continue
            row = {"date": date, "name": name, "title": title, "shares": sh, "price": px, "value_usd": round(sh * px)}
            if code == "P": buys.append(row); people_buy.add(name)
            elif code == "S": sells.append(row); people_sell.add(name)
        time.sleep(0.12)
    return {"days": days_back, "form4_checked": filings,
            "open_market_buys": len(buys), "buyers": len(people_buy), "buy_value_usd": sum(r["value_usd"] for r in buys),
            "open_market_sells": len(sells), "sellers": len(people_sell), "sell_value_usd": sum(r["value_usd"] for r in sells),
            "largest_buys": sorted(buys, key=lambda r: -r["value_usd"])[:3],
            "note": "Sales are often planned (10b5-1) or for taxes; purchases with own money are the stronger signal."}


def build(sym, cik):
    facts = get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
    f = facts.get("facts", {})
    s = {k: series(f, t, "USD/shares" if k == "eps_diluted" else "USD") for k, t in TAGS.items()}
    ends = sorted(s["revenue"])[-9:] or sorted(s["net_income"])[-9:]
    quarters = []
    for e in ends:
        rev = s["revenue"].get(e)
        gp = s["gross_profit"].get(e)
        if gp is None and rev is not None and s["cost_of_revenue"].get(e) is not None:
            gp = rev - s["cost_of_revenue"][e]
        row = {"end": e, "revenue": rev, "net_income": s["net_income"].get(e), "eps_diluted": s["eps_diluted"].get(e),
               "gross_margin_pct": round(gp / rev * 100, 1) if gp is not None and rev else None,
               "operating_margin_pct": round(s["operating_income"][e] / rev * 100, 1) if rev and s["operating_income"].get(e) is not None else None}
        quarters.append(row)
    # year-over-year vs. the quarter ending ~1 year earlier
    by_end = {q["end"]: q for q in quarters}
    for q in quarters:
        prev = next((p for e, p in by_end.items() if 350 <= days(e, q["end"]) <= 380), None)
        for k in ("revenue", "eps_diluted", "net_income"):
            if prev and prev.get(k) not in (None, 0) and q.get(k) is not None:
                q[f"{k}_yoy_pct"] = round((q[k] - prev[k]) / abs(prev[k]) * 100, 1)
    last4 = quarters[-4:]
    ttm = {k: sum(q[k] for q in last4) if len(last4) == 4 and all(q.get(k) is not None for q in last4) else None
           for k in ("revenue", "net_income", "eps_diluted")}
    return {"symbol": sym, "cik": cik, "company": facts.get("entityName"), "source": "SEC EDGAR XBRL company facts",
            "fetched": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
            "quarters": quarters[-8:], "ttm": ttm}


def main():
    if not UA or "@" not in UA:
        sys.exit("SEC_USER_AGENT secret is missing (format: 'Name email').")
    syms = [a.upper() for a in sys.argv[1:] if a.strip()]
    if not syms:
        w = json.load(open(os.path.join(ROOT, "watchlist.json")))
        syms = list(w.get("stocks", []))
        for p in os.listdir(os.path.join(ROOT, "analysis")):
            if p.endswith(".json") and p != "index.json":
                a = json.load(open(os.path.join(ROOT, "analysis", p), encoding="utf-8"))
                if a.get("kind") == "stock" and a["key"] not in syms: syms.append(a["key"])
    tickers = {v["ticker"].upper(): int(v["cik_str"]) for v in get("https://www.sec.gov/files/company_tickers.json").values()}
    os.makedirs(OUT, exist_ok=True)
    for sym in syms:
        cik = tickers.get(sym.replace(".", "-")) or tickers.get(sym)
        if not cik:
            print(f"{sym}: not an SEC filer (ETF, index or foreign company?), skipped"); continue
        try:
            d = build(sym, cik)
            try:
                d["insiders"] = insiders(cik)
            except Exception as e:
                d["insiders"] = {"error": f"{type(e).__name__}: {e}"}
            json.dump(d, open(os.path.join(OUT, sym + ".json"), "w"), indent=1)
            last = d["quarters"][-1] if d["quarters"] else {}
            ins = d.get("insiders", {})
            print(f"{sym}: {len(d['quarters'])} quarters, last {last.get('end')} revenue {last.get('revenue')} yoy {last.get('revenue_yoy_pct')}% | insiders 90d: {ins.get('open_market_buys')} buys / {ins.get('open_market_sells')} sells ({ins.get('form4_checked')} Form 4) {ins.get('error','')}")
        except Exception as e:
            print(f"{sym}: failed {type(e).__name__}: {e}")
        time.sleep(0.3)  # SEC fair-access: well under 10 requests/second


if __name__ == "__main__":
    main()
