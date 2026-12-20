"""Builds data/symbols.json: every US-listed stock and ETF (Nasdaq Trader symbol directories).
Format: [["AAPL","Apple Inc.","S"], ["SPY","SPDR S&P 500 ETF Trust","E"], ...]  (S=stock, E=ETF)"""
import json, re, sys, urllib.request
SRC = ["https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
       "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"]
CUT = re.compile(r"\s*-\s*(Class [A-Z] )?(Common Stock|Ordinary Shares?|American Depositary Shares?|ADS|Common Shares?|Shares of Beneficial Interest|Units?|Warrants?|Rights?).*$", re.I)
def get(u):
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace").splitlines()
out = {}
for u in SRC:
    lines = get(u); head = lines[0].split("|")
    for ln in lines[1:]:
        r = dict(zip(head, ln.split("|")))
        sym = (r.get("Symbol") or r.get("ACT Symbol") or "").strip()
        if not sym or r.get("Test Issue") == "Y" or "File Creation" in ln: continue
        name = (r.get("Security Name") or "").strip()
        if re.search(r"\b(Warrant|Right|Unit|Preferred|Depositary Shares? Each|Notes? due|Debentures?)\b", name, re.I) and r.get("ETF") != "Y": continue
        if "$" in sym or len(sym) > 6: continue
        out[sym.replace(".", "-") if False else sym] = [sym, re.sub(r"\s+(New )?(Common Stock|Ordinary Shares?|Class [A-Z] Common Stock)$","",CUT.sub("", name),flags=re.I)[:60], "E" if r.get("ETF") == "Y" else "S"]
rows = sorted(out.values(), key=lambda x: x[0])
if len(rows) < 3000: sys.exit("too few symbols, aborting")
json.dump(rows, open("data/symbols.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(len(rows), "symbols")
