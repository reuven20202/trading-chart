#!/usr/bin/env python3
"""
chart-analyst: fetch market data for a stock or coin, compute technical
indicators, find support/resistance and trendlines, draw an annotated
candlestick chart (PNG) and write a JSON summary for deep analysis.

Usage:
  python3 analyze.py BTC                 # daily candles, ~1 year
  python3 analyze.py TSLA --tf 1h        # hourly candles, ~60 days
  python3 analyze.py ETH --tf 4h
  python3 analyze.py NVDA --tf 1wk
  python3 analyze.py BTC --out /path/dir

Data: Yahoo Finance chart API (free, no key; stocks ~15 min delayed, crypto live).
"""
import argparse, json, math, os, sys, time, urllib.request, urllib.parse, datetime as dt
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
from matplotlib.patches import Rectangle

CRYPTO = {"BTC","ETH","SOL","XRP","BNB","ADA","DOGE","AVAX","DOT","LINK","MATIC","POL",
          "LTC","TRX","SHIB","TON","SUI","PEPE","NEAR","ATOM","UNI","ARB","OP","APT","XLM","BCH","HBAR","FIL"}
ALIASES = {"ביטקוין":"BTC","אתריום":"ETH","סולנה":"SOL","טסלה":"TSLA","אפל":"AAPL","אנבידיה":"NVDA",
           "מיקרוסופט":"MSFT","אמזון":"AMZN","גוגל":"GOOGL","מטא":"META","SP500":"^GSPC","S&P500":"^GSPC",
           "SPX":"^GSPC","NASDAQ":"^IXIC","נאסדק":"^IXIC","GOLD":"GC=F","זהב":"GC=F","OIL":"CL=F","נפט":"CL=F"}

TF_SEC = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400, "1wk": 604800}
TF = {  # tf -> (yahoo interval, range, resample rule or None)
    "15m": ("15m", "30d", None),
    "1h":  ("60m", "60d", None),
    "4h":  ("60m", "180d", "4h"),
    "1d":  ("1d",  "2y",  None),
    "1wk": ("1wk", "10y", None),
}
SHOW_BARS = {"15m": 160, "1h": 180, "4h": 180, "1d": 220, "1wk": 200}


def norm_symbol(s):
    s = s.strip()
    s = ALIASES.get(s, s).upper()
    if s.endswith("USDT"):
        s = s[:-4]
    if s in CRYPTO:
        return s + "-USD", "crypto"
    if s.endswith("-USD"):
        return s, "crypto"
    return s, "stock"


def fetch(symbol, interval, rng):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol)
           + "?" + urllib.parse.urlencode({"interval": interval, "range": rng, "includePrePost": "false"}))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.load(r)
    res = j.get("chart", {}).get("result")
    if not res:
        raise SystemExit(f"No data for {symbol}: {j.get('chart',{}).get('error')}")
    res = res[0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"],
                       "close": q["close"], "volume": q["volume"]},
                      index=pd.to_datetime(res["timestamp"], unit="s", utc=True))
    if interval == "1d":
        df = rebuild_days(df, symbol, res.get("meta", {}))
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    return df, res.get("meta", {})


def rebuild_days(df, symbol, meta):
    """Yahoo often publishes a finished day late: a row without prices, or no row at all. Without this the day would simply
    disappear, and every average, signal and "daily close" after it would be wrong. It is rebuilt from the hourly candles."""
    late = [t for t in df.index[df.close.isna()] if t > df.index[-1] - pd.Timedelta(days=15)]
    last = pd.to_datetime(meta.get("regularMarketTime", 0), unit="s", utc=True)
    if last.date() > df.index[-1].date(): late.append(last)
    if late:
        h, _ = fetch(symbol, "60m", "1mo")
        # hourly candles miss part of the volume (the auctions, and most of it for an index), so it is scaled by the days that have both
        by_day = h.volume.groupby(h.index.date).sum()
        k = np.nanmedian([df.volume[t] / by_day[t.date()] for t in df.index[-12:-1] if t not in late and by_day.get(t.date())] or [1])
        for t in late:
            x = h[h.index.date == t.date()]
            if len(x): df.loc[t] = [x.open.iloc[0], x.high.max(), x.low.min(), x.close.iloc[-1], x.volume.sum() * k]
    return df.sort_index()


def finished(df, meta, tf, kind):
    """False while the last candle is still forming: its close, volume and shape are not final."""
    t = df.index[-1].timestamp(); end = t + TF_SEC[tf]
    reg = meta.get("currentTradingPeriod", {}).get("regular", {})
    if kind == "stock" and reg.get("start"):
        if t < reg["start"] - 3600: return True
        end = min(end, reg["end"])
    return time.time() >= end


# ---------- indicators ----------
def ema(s, n): return s.ewm(span=n, adjust=False).mean()

def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1/n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1/n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))

def atr(df, n=14):
    pc = df.close.shift()
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False).mean()

def adx(df, n=14):
    up = df.high.diff(); dn = -df.low.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    ndm = np.where((dn > up) & (dn > 0), dn, 0.0)
    a = atr(df, n)
    pdi = 100 * pd.Series(pdm, index=df.index).ewm(alpha=1/n, adjust=False).mean() / a
    ndi = 100 * pd.Series(ndm, index=df.index).ewm(alpha=1/n, adjust=False).mean() / a
    dx = 100 * (pdi - ndi).abs() / (pdi + ndi).replace(0, np.nan)
    return dx.ewm(alpha=1/n, adjust=False).mean(), pdi, ndi


def add_indicators(df):
    c = df.close
    for n in (20, 50, 200):
        df[f"ema{n}"] = ema(c, n)
    df["rsi"] = rsi(c)
    m = ema(c, 12) - ema(c, 26)
    df["macd"], df["macd_sig"] = m, ema(m, 9)
    df["macd_hist"] = m - df.macd_sig
    df["atr"] = atr(df)
    mid = c.rolling(20).mean(); sd = c.rolling(20).std()
    df["bb_mid"], df["bb_up"], df["bb_lo"] = mid, mid + 2*sd, mid - 2*sd
    df["vol_avg"] = df.volume.rolling(20).mean()
    df["adx"], df["pdi"], df["ndi"] = adx(df)
    # --- extra indicators (pandas-ta equivalents, computed here) ---
    # Supertrend (10, 3)
    hl2 = (df.high + df.low) / 2; a10 = atr(df, 10)
    up, dn = (hl2 - 3 * a10).values, (hl2 + 3 * a10).values
    cl = c.values; st = np.full(len(df), np.nan); d = np.ones(len(df))
    fu, fd = up.copy(), dn.copy()
    for i in range(1, len(df)):
        fu[i] = max(up[i], fu[i-1]) if cl[i-1] > fu[i-1] else up[i]
        fd[i] = min(dn[i], fd[i-1]) if cl[i-1] < fd[i-1] else dn[i]
        d[i] = 1 if cl[i] > fd[i-1] else -1 if cl[i] < fu[i-1] else d[i-1]
        st[i] = fu[i] if d[i] == 1 else fd[i]
    df["supertrend"], df["supertrend_dir"] = st, d
    # Ichimoku (9, 26, 52)
    tenkan = (df.high.rolling(9).max() + df.low.rolling(9).min()) / 2
    kijun = (df.high.rolling(26).max() + df.low.rolling(26).min()) / 2
    df["tenkan"], df["kijun"] = tenkan, kijun
    df["senkou_a"] = ((tenkan + kijun) / 2).shift(26)
    df["senkou_b"] = ((df.high.rolling(52).max() + df.low.rolling(52).min()) / 2).shift(26)
    # OBV
    df["obv"] = (np.sign(c.diff()).fillna(0) * df.volume).cumsum()
    # Stochastic RSI (14, 14, 3, 3)
    r = df.rsi; rr = (r - r.rolling(14).min()) / (r.rolling(14).max() - r.rolling(14).min())
    df["stochrsi_k"] = (rr.rolling(3).mean() * 100); df["stochrsi_d"] = df.stochrsi_k.rolling(3).mean()
    return df


# ---------- structure ----------
def pivots(df, w=5):
    hi, lo = [], []
    H, L = df.high.values, df.low.values
    for i in range(w, len(df) - w):
        if H[i] == H[i-w:i+w+1].max(): hi.append(i)
        if L[i] == L[i-w:i+w+1].min(): lo.append(i)
    return hi, lo


def levels(df, hi, lo, tol):
    pts = [(df.high.iat[i], i) for i in hi] + [(df.low.iat[i], i) for i in lo]
    pts.sort()
    clusters = []
    for p, i in pts:
        if clusters and abs(p - clusters[-1]["price_sum"] / clusters[-1]["n"]) <= tol:
            c = clusters[-1]; c["price_sum"] += p; c["n"] += 1; c["last"] = max(c["last"], i)
        else:
            clusters.append({"price_sum": p, "n": 1, "last": i})
    out = []
    N = len(df)
    for c in clusters:
        price = c["price_sum"] / c["n"]
        recency = 1 - (N - c["last"]) / N
        out.append({"price": float(price), "touches": c["n"], "score": c["n"] + 2*recency})
    return out


def trendline(df, idx, kind):
    """Line through the last two pivots that isn't broken by closes since."""
    if len(idx) < 2: return None
    for a_pos in range(len(idx) - 2, max(-1, len(idx) - 7), -1):
        a, b = idx[a_pos], idx[-1]
        if b - a < 5: continue
        ya = df.low.iat[a] if kind == "support" else df.high.iat[a]
        yb = df.low.iat[b] if kind == "support" else df.high.iat[b]
        slope = (yb - ya) / (b - a)
        if kind == "support" and slope <= 0: continue
        if kind == "resistance" and slope >= 0: continue
        xs = np.arange(a, len(df))
        line = ya + slope * (xs - a)
        closes = df.close.values[a:]
        tol = df.atr.iat[-1] * 0.3
        broken = (closes < line - tol).sum() if kind == "support" else (closes > line + tol).sum()
        if broken <= 2:
            return {"kind": kind, "a": int(a), "b": int(b), "ya": float(ya), "slope": float(slope),
                    "now": float(ya + slope * (len(df) - 1 - a))}
    return None


def fib(df, look):
    d = df.iloc[-look:]
    hi_i, lo_i = d.high.values.argmax(), d.low.values.argmin()
    hi, lo = float(d.high.max()), float(d.low.min())
    up_move = lo_i < hi_i  # low came first -> retracement of an up move
    rng = hi - lo
    ratios = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1]
    lv = {r: (hi - r*rng) if up_move else (lo + r*rng) for r in ratios}
    return {"swing_high": hi, "swing_low": lo, "direction": "up" if up_move else "down",
            "levels": {str(k): float(v) for k, v in lv.items()}}


def candle_patterns(df):
    o, h, l, c = [df[k].values[-3:] for k in ("open", "high", "low", "close")]
    out = []
    body = abs(c[-1] - o[-1]); rng = h[-1] - l[-1] or 1e-9
    upper = h[-1] - max(c[-1], o[-1]); lower = min(c[-1], o[-1]) - l[-1]
    if body / rng < 0.1: out.append("doji")
    if lower > 2*body and upper < body: out.append("hammer / bullish pin bar")
    if upper > 2*body and lower < body: out.append("shooting star / bearish pin bar")
    if c[-2] < o[-2] and c[-1] > o[-1] and c[-1] >= o[-2] and o[-1] <= c[-2]: out.append("bullish engulfing")
    if c[-2] > o[-2] and c[-1] < o[-1] and c[-1] <= o[-2] and o[-1] >= c[-2]: out.append("bearish engulfing")
    if all(c[i] > o[i] for i in range(3)) and c[2] > c[1] > c[0]: out.append("three rising candles")
    if all(c[i] < o[i] for i in range(3)) and c[2] < c[1] < c[0]: out.append("three falling candles")
    return out


def divergence(df, hi, lo, look=60):
    N = len(df); out = []
    lo_r = [i for i in lo if i > N - look]; hi_r = [i for i in hi if i > N - look]
    if len(lo_r) >= 2:
        a, b = lo_r[-2], lo_r[-1]
        if df.low.iat[b] < df.low.iat[a] and df.rsi.iat[b] > df.rsi.iat[a]:
            out.append("bullish RSI divergence (lower low in price, higher low in RSI)")
    if len(hi_r) >= 2:
        a, b = hi_r[-2], hi_r[-1]
        if df.high.iat[b] > df.high.iat[a] and df.rsi.iat[b] < df.rsi.iat[a]:
            out.append("bearish RSI divergence (higher high in price, lower high in RSI)")
    return out


def base_rates(df, horizons=(5, 20)):
    """How did price behave after past bars in a similar state? (trend + RSI bucket)"""
    d = df.dropna(subset=["ema50", "rsi"]).copy()
    trend = np.sign(d.close - d.ema50) + np.sign(d.ema20 - d.ema50)
    rb = pd.cut(d.rsi, [0, 30, 45, 55, 70, 100], labels=False)
    state_now = (trend.iat[-1], rb.iat[-1])
    out = {"state": {"trend_score": int(trend.iat[-1]), "rsi_bucket": ["<30", "30-45", "45-55", "55-70", ">70"][int(rb.iat[-1])]}}
    for h in horizons:
        fwd = d.close.shift(-h) / d.close - 1
        mask = (trend == state_now[0]) & (rb == state_now[1]) & fwd.notna()
        mask.iloc[-h:] = False
        s = fwd[mask]
        allf = fwd.dropna()
        out[f"{h}_bars"] = {
            "similar_cases": int(s.size),
            "pct_up": round(float((s > 0).mean() * 100), 1) if s.size else None,
            "median_return_pct": round(float(s.median() * 100), 2) if s.size else None,
            "p10_pct": round(float(s.quantile(.1) * 100), 2) if s.size else None,
            "p90_pct": round(float(s.quantile(.9) * 100), 2) if s.size else None,
            "all_bars_pct_up": round(float((allf > 0).mean() * 100), 1),
        }
    return out


def trend_label(row):
    c, e20, e50, e200 = row.close, row.ema20, row.ema50, row.ema200
    if np.isnan(e200):
        return "uptrend" if c > e50 > 0 and e20 > e50 else ("downtrend" if c < e50 and e20 < e50 else "range")
    if c > e20 > e50 > e200: return "strong uptrend"
    if c > e50 and e50 > e200: return "uptrend"
    if c < e20 < e50 < e200: return "strong downtrend"
    if c < e50 and e50 < e200: return "downtrend"
    return "mixed / range"


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def distribution_days(d):
    """IBD-style: close down >= 0.2% on higher volume than the prior session, last 25 sessions."""
    d = d.iloc[-26:]
    dd = ((d.close.pct_change() <= -0.002) & (d.volume > d.volume.shift())).iloc[1:]
    return int(dd.sum())


def market_context(kind, sym, df_daily):
    out = {}
    try:
        if kind == "stock":
            for idx, name in (("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq")):
                d, _ = fetch(idx, "1d", "1y"); d = add_indicators(d)
                n = distribution_days(d)
                out[name] = {"trend": trend_label(d.iloc[-1]), "rsi": round(float(d.rsi.iat[-1]), 1),
                             "change_20d_pct": round(float(d.close.iat[-1] / d.close.iat[-21] - 1) * 100, 2),
                             "distribution_days_25": n,
                             "distribution_risk": "NORMAL" if n <= 3 else "CAUTION" if n <= 5 else "HIGH"}
            try:
                v, _ = fetch("^VIX", "1d", "3mo"); out["VIX"] = round(float(v.close.iat[-1]), 2)
            except Exception: pass
            if df_daily is not None and len(df_daily) > 65:
                spy, _ = fetch("SPY", "1d", "1y")
                r = lambda s, n: float(s.close.iat[-1] / s.close.iat[-1-n] - 1) * 100
                out["relative_strength_vs_SPY_pct"] = {"1m": round(r(df_daily, 21) - r(spy, 21), 2),
                                                       "3m": round(r(df_daily, 63) - r(spy, 63), 2)}
        else:
            g = get_json("https://api.coingecko.com/api/v3/global")["data"]
            out["btc_dominance_pct"] = round(g["market_cap_percentage"]["btc"], 2)
            out["eth_dominance_pct"] = round(g["market_cap_percentage"]["eth"], 2)
            out["total_mcap_change_24h_pct"] = round(g["market_cap_change_percentage_24h_usd"], 2)
            f = get_json("https://api.alternative.me/fng/?limit=8")["data"]
            out["fear_greed"] = {"now": int(f[0]["value"]), "label": f[0]["value_classification"],
                                 "week_ago": int(f[-1]["value"])}
            try:  # derivatives positioning from OKX perpetual swaps (public, keyless)
                inst = sym.replace("-USD", "") + "-USDT-SWAP"
                fr = get_json(f"https://www.okx.com/api/v5/public/funding-rate?instId={inst}")["data"][0]
                hist = get_json(f"https://www.okx.com/api/v5/public/funding-rate-history?instId={inst}&limit=21")["data"]
                rates = [float(h["realizedRate"]) for h in hist if h.get("realizedRate")]
                oi = get_json(f"https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId={inst}")["data"][0]
                cur = float(fr["fundingRate"])
                out["funding_okx"] = {
                    "current_pct_per_8h": round(cur * 100, 4),
                    "avg_7d_pct_per_8h": round(sum(rates) / len(rates) * 100, 4) if rates else None,
                    "annualized_pct": round(cur * 3 * 365 * 100, 1),
                    "read": "longs pay shorts (crowded long)" if cur > 0.0003 else "shorts pay longs (crowded short)" if cur < -0.0001 else "neutral",
                    "open_interest_usd": round(float(oi.get("oiUsd", 0)), 0),
                }
            except Exception as e:
                out["funding_okx"] = {"error": str(e)}
            if sym != "BTC-USD":
                b, _ = fetch("BTC-USD", "1d", "6mo"); b = add_indicators(b)
                out["BTC"] = {"trend": trend_label(b.iloc[-1]), "rsi": round(float(b.rsi.iat[-1]), 1)}
                if df_daily is not None and len(df_daily) > 30:
                    out["relative_strength_vs_BTC_30d_pct"] = round(
                        (float(df_daily.close.iat[-1] / df_daily.close.iat[-31]) - float(b.close.iat[-1] / b.close.iat[-31])) * 100, 2)
    except Exception as e:
        out["error"] = str(e)
    return out


SECTOR_ETF = {"Technology": "XLK", "Consumer Cyclical": "XLY", "Communication Services": "XLC", "Financial Services": "XLF",
              "Healthcare": "XLV", "Energy": "XLE", "Industrials": "XLI", "Basic Materials": "XLB", "Utilities": "XLU",
              "Real Estate": "XLRE", "Consumer Defensive": "XLP"}


def sector_strength(sym, df_daily):
    q = get_json("https://query1.finance.yahoo.com/v1/finance/search?" + urllib.parse.urlencode({"q": sym, "quotesCount": 1, "newsCount": 0}))
    q = (q.get("quotes") or [{}])[0]
    sector, industry = q.get("sector"), q.get("industry")
    etf = SECTOR_ETF.get(sector)
    out = {"sector": sector, "industry": industry, "sector_etf": etf}
    if not etf: return out
    e, _ = fetch(etf, "1d", "1y"); e = add_indicators(e)
    spy, _ = fetch("SPY", "1d", "1y")
    r = lambda s_, n: float(s_.close.iat[-1] / s_.close.iat[-1-n] - 1) * 100
    out.update({"etf_trend": trend_label(e.iloc[-1]),
                "etf_vs_SPY_pct": {"1m": round(r(e, 21) - r(spy, 21), 2), "3m": round(r(e, 63) - r(spy, 63), 2)}})
    if df_daily is not None and len(df_daily) > 65:
        out["stock_vs_sector_pct"] = {"1m": round(r(df_daily, 21) - r(e, 21), 2), "3m": round(r(df_daily, 63) - r(e, 63), 2)}
    return out


def earnings_info(sym):
    """Next earnings date and recent surprises from FMP (needs FMP_API_KEY; the earnings-calendar skill's data source)."""
    key = os.environ.get("FMP_API_KEY")
    if not key: return {"note": "no FMP_API_KEY: next earnings date unknown"}
    rows = get_json("https://financialmodelingprep.com/stable/earnings?" + urllib.parse.urlencode({"symbol": sym, "limit": 5, "apikey": key}))
    today = dt.date.today()
    fut = sorted([r for r in rows if r.get("epsActual") is None and r.get("date") and dt.date.fromisoformat(r["date"]) >= today], key=lambda r: r["date"])
    past = [r for r in rows if r.get("epsActual") is not None][:4]
    out = {}
    if fut:
        d = dt.date.fromisoformat(fut[0]["date"])
        out.update(next_date=fut[0]["date"], days_until=(d - today).days, eps_estimate=fut[0].get("epsEstimated"),
                   revenue_estimate=fut[0].get("revenueEstimated"))
    out["last_quarters"] = [{"date": r["date"], "eps": r["epsActual"], "eps_est": r.get("epsEstimated"),
                             "eps_surprise_pct": round((r["epsActual"] - r["epsEstimated"]) / abs(r["epsEstimated"]) * 100, 1) if r.get("epsEstimated") else None,
                             "revenue": r.get("revenueActual"), "revenue_est": r.get("revenueEstimated")} for r in past]
    return out


def site_payload(df, sym, kind, res, sup, tls, fb):
    key = sym[:-4] if sym.endswith("-USD") else sym
    lv = [{"price": round(l["price"], 6), "type": "resistance", "label": f"התנגדות ({l['touches']})"} for l in res]
    lv += [{"price": round(l["price"], 6), "type": "support", "label": f"תמיכה ({l['touches']})"} for l in sup]
    for k in ("0.382", "0.5", "0.618"):
        lv.append({"price": round(fb["levels"][k], 6), "type": "fib", "label": f"Fib {k}"})
    t = []
    for tl in tls:
        if not tl: continue
        t1 = int(df.index[tl["a"]].timestamp()); t2 = int(df.index[-1].timestamp())
        t.append({"kind": tl["kind"], "t1": t1, "p1": round(tl["ya"], 6), "t2": t2, "p2": round(tl["now"], 6)})
    return {"key": key, "kind": kind, "levels": lv, "trendlines": t}


# ---------- chart ----------
def draw(df, show, sym, tf, lv_sup, lv_res, tls, fibd, out_png, last_price):
    d = df.iloc[-show:].copy()
    off = len(df) - show
    x = np.arange(len(d))
    bg, ink, grid = "#0f1115", "#d9dde5", "#222733"
    upc, dnc = "#26a69a", "#ef5350"
    fig = plt.figure(figsize=(14, 10), dpi=130, facecolor=bg)
    gs = fig.add_gridspec(4, 1, height_ratios=[5.2, 1.1, 1.3, 1.3], hspace=0.04)
    ax = fig.add_subplot(gs[0]); axv = fig.add_subplot(gs[1], sharex=ax)
    axr = fig.add_subplot(gs[2], sharex=ax); axm = fig.add_subplot(gs[3], sharex=ax)
    for a in (ax, axv, axr, axm):
        a.set_facecolor(bg); a.tick_params(colors=ink, labelsize=8)
        for s in a.spines.values(): s.set_color(grid)
        a.grid(color=grid, lw=0.6); a.yaxis.tick_right()
    w = 0.65
    for i, r in enumerate(d.itertuples()):
        col = upc if r.close >= r.open else dnc
        ax.vlines(i, r.low, r.high, color=col, lw=0.9)
        ax.add_patch(Rectangle((i - w/2, min(r.open, r.close)), w, max(abs(r.close - r.open), 1e-9),
                               color=col, lw=0))
    ax.plot(x, d.ema20, color="#ffca28", lw=1.1, label="EMA 20")
    ax.plot(x, d.ema50, color="#42a5f5", lw=1.2, label="EMA 50")
    if d.ema200.notna().any():
        ax.plot(x, d.ema200, color="#ab47bc", lw=1.4, label="EMA 200")
    ax.fill_between(x, d.bb_up, d.bb_lo, color="#90a4ae", alpha=0.06, label="Bollinger 20,2")
    xr = len(d) - 1 + 6
    for L in lv_res:
        ax.axhline(L["price"], color=dnc, lw=1.1, ls="--", alpha=0.85)
        ax.text(xr, L["price"], f" R {L['price']:,.2f}", color=dnc, va="center", fontsize=8, fontweight="bold")
    for L in lv_sup:
        ax.axhline(L["price"], color=upc, lw=1.1, ls="--", alpha=0.85)
        ax.text(xr, L["price"], f" S {L['price']:,.2f}", color=upc, va="center", fontsize=8, fontweight="bold")
    for t in tls:
        if not t: continue
        a0 = max(t["a"], off)
        xs = np.arange(a0, len(df) + 5)
        ys = t["ya"] + t["slope"] * (xs - t["a"])
        ax.plot(xs - off, ys, color="#00e5ff" if t["kind"] == "support" else "#ff9100", lw=1.6,
                label="rising trendline" if t["kind"] == "support" else "falling trendline")
    if fibd:
        for k, v in fibd["levels"].items():
            if k in ("0.382", "0.5", "0.618"):
                ax.axhline(v, color="#b0bec5", lw=0.7, ls=":", alpha=0.7)
                ax.text(0, v, f"Fib {k}  {v:,.2f}", color="#b0bec5", fontsize=7, va="bottom")
    ax.axhline(last_price, color=ink, lw=0.6, alpha=0.5)
    ax.text(xr, last_price, f" {last_price:,.2f}", color=bg, fontsize=8, va="center",
            bbox=dict(boxstyle="square,pad=0.2", fc=ink, ec=ink))
    lo_, hi_ = d.low.min(), d.high.max(); pad = (hi_ - lo_) * 0.06
    ax.set_ylim(lo_ - pad, hi_ + pad); ax.set_xlim(-1, len(d) + 12)
    ax.legend(loc="upper left", fontsize=8, facecolor=bg, edgecolor=grid, labelcolor=ink)
    ax.set_title(f"{sym}  ·  {tf}  ·  last {last_price:,.2f}  ·  {d.index[-1].strftime('%Y-%m-%d %H:%M UTC')}",
                 color=ink, fontsize=12, loc="left", fontweight="bold")
    vc = [upc if c >= o else dnc for o, c in zip(d.open, d.close)]
    axv.bar(x, d.volume, color=vc, width=w, alpha=0.7); axv.plot(x, d.vol_avg, color="#ffca28", lw=0.9)
    axv.set_ylabel("Vol", color=ink, fontsize=8)
    axv.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v/1e9:.1f}B" if v >= 1e9 else f"{v/1e6:.0f}M" if v >= 1e6 else f"{v:,.0f}"))
    axr.plot(x, d.rsi, color="#ce93d8", lw=1.1)
    for lvl, c_ in ((70, dnc), (30, upc), (50, grid)): axr.axhline(lvl, color=c_, lw=0.8, ls="--")
    axr.set_ylim(5, 95); axr.set_ylabel("RSI", color=ink, fontsize=8)
    axm.bar(x, d.macd_hist, color=[upc if v >= 0 else dnc for v in d.macd_hist], width=w, alpha=0.6)
    axm.plot(x, d.macd, color="#42a5f5", lw=1); axm.plot(x, d.macd_sig, color="#ff9100", lw=1)
    axm.set_ylabel("MACD", color=ink, fontsize=8)
    step = max(1, len(d) // 8)
    fmt = "%d %b" if tf in ("15m", "1h", "4h") else "%b %Y" if tf == "1wk" else "%d %b %y"
    axm.set_xticks(x[::step]); axm.set_xticklabels([t.strftime(fmt) for t in d.index[::step]])
    for a in (ax, axv, axr): plt.setp(a.get_xticklabels(), visible=False)
    fig.text(0.01, 0.005, "Data: Yahoo Finance · Educational analysis, not investment advice",
             color="#6b7280", fontsize=7)
    fig.savefig(out_png, facecolor=bg, bbox_inches="tight")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--tf", default="1d", choices=list(TF))
    ap.add_argument("--out", default=".")
    a = ap.parse_args()
    sym, kind = norm_symbol(a.symbol)
    interval, rng, rs = TF[a.tf]
    df, meta = fetch(sym, interval, rng)
    if rs:
        df = df.resample(rs, origin="epoch").agg({"open": "first", "high": "max", "low": "min",
                                                  "close": "last", "volume": "sum"}).dropna()
    if len(df) < 60:
        raise SystemExit(f"Not enough data for {sym} ({len(df)} bars)")
    df = add_indicators(df)
    last = df.iloc[-1]; price = float(last.close); A = float(last.atr)
    whole = finished(df, meta, a.tf, kind); done = df if whole else df.iloc[:-1]   # volume and candle shapes only from finished candles
    hi, lo = pivots(df, 5 if a.tf != "1wk" else 3)
    lv = levels(df.iloc[-400:].reset_index(drop=True), *pivots(df.iloc[-400:].reset_index(drop=True), 5), tol=A * 0.6)
    res = sorted([l for l in lv if l["price"] > price + A * 0.15], key=lambda l: l["price"])
    sup = sorted([l for l in lv if l["price"] < price - A * 0.15], key=lambda l: -l["price"])
    # keep the strongest near levels
    res = sorted(sorted(res[:6], key=lambda l: -l["score"])[:3], key=lambda l: l["price"])
    sup = sorted(sorted(sup[:6], key=lambda l: -l["score"])[:3], key=lambda l: -l["price"])
    tl_s, tl_r = trendline(df, lo, "support"), trendline(df, hi, "resistance")
    fb = fib(df, min(len(df), SHOW_BARS[a.tf]))

    # higher timeframe context
    htf = None
    try:
        htf_tf = {"15m": "1h", "1h": "1d", "4h": "1d", "1d": "1wk", "1wk": None}[a.tf]
        if htf_tf:
            hi_, hr_, hrs = TF[htf_tf]
            h, _ = fetch(sym, hi_, hr_)
            h = add_indicators(h)
            htf = {"tf": htf_tf, "trend": trend_label(h.iloc[-1]), "rsi": round(float(h.rsi.iat[-1]), 1),
                   "above_ema50": bool(h.close.iat[-1] > h.ema50.iat[-1]),
                   "above_ema200": bool(h.close.iat[-1] > h.ema200.iat[-1]) if not np.isnan(h.ema200.iat[-1]) else None}
    except Exception as e:
        htf = {"error": str(e)}

    def chg(n):
        return round(float(df.close.iat[-1] / df.close.iat[-1-n] - 1) * 100, 2) if len(df) > n else None

    summary = {
        "symbol": sym, "kind": kind, "timeframe": a.tf, "bars": len(df),
        "last_bar_utc": df.index[-1].strftime("%Y-%m-%d %H:%M"), "last_bar_finished": whole,
        "currency": meta.get("currency"), "exchange": meta.get("fullExchangeName"),
        "market_state_note": "stocks: Yahoo ~15 min delayed during US session; crypto near-live",
        "price": round(price, 6),
        "change_pct": {"1_bar": chg(1), "5_bars": chg(5), "20_bars": chg(20), "60_bars": chg(60)},
        "range_high": float(df.high.iloc[-252:].max()), "range_low": float(df.low.iloc[-252:].min()),
        "trend": trend_label(last),
        "ema": {k: round(float(last[k]), 4) for k in ("ema20", "ema50", "ema200") if not np.isnan(last[k])},
        "rsi": round(float(last.rsi), 1),
        "macd": {"macd": round(float(last.macd), 4), "signal": round(float(last.macd_sig), 4),
                 "hist": round(float(last.macd_hist), 4),
                 "hist_rising": bool(df.macd_hist.iat[-1] > df.macd_hist.iat[-2]),
                 "cross_last_5": bool(((np.sign(df.macd - df.macd_sig)).diff().abs().iloc[-5:] > 0).any())},
        "adx": {"adx": round(float(last.adx), 1), "+di": round(float(last.pdi), 1), "-di": round(float(last.ndi), 1)},
        "atr": round(A, 4), "atr_pct": round(A / price * 100, 2),
        "bollinger": {"upper": round(float(last.bb_up), 4), "lower": round(float(last.bb_lo), 4),
                      "width_pct": round(float((last.bb_up - last.bb_lo) / last.bb_mid * 100), 2),
                      "width_percentile_1y": round(float(((df.bb_up - df.bb_lo) / df.bb_mid).iloc[-252:].rank(pct=True).iat[-1] * 100), 0)},
        "volume_vs_avg20": round(float(done.volume.iat[-1] / done.vol_avg.iat[-1]), 2) if done.vol_avg.iat[-1] else None,
        "resistance": [{"price": round(l["price"], 4), "touches": l["touches"]} for l in res],
        "support": [{"price": round(l["price"], 4), "touches": l["touches"]} for l in sup],
        "trendline_support_now": round(tl_s["now"], 4) if tl_s else None,
        "trendline_resistance_now": round(tl_r["now"], 4) if tl_r else None,
        "fibonacci": fb,
        "candles_last_bars": candle_patterns(done),
        "divergences": divergence(df, hi, lo),
        "higher_timeframe": htf,
        "base_rates": base_rates(df),
        "market_context": market_context(kind, sym, df if a.tf == "1d" else None),
        "extra_indicators": {
            "supertrend": {"value": round(float(last.supertrend), 4), "direction": "up" if last.supertrend_dir > 0 else "down",
                           "flipped_last_5": bool((df.supertrend_dir.diff().abs().iloc[-5:] > 0).any())},
            "ichimoku": {"tenkan": round(float(last.tenkan), 4), "kijun": round(float(last.kijun), 4),
                         "cloud_top": round(float(max(last.senkou_a, last.senkou_b)), 4) if not np.isnan(last.senkou_b) else None,
                         "cloud_bottom": round(float(min(last.senkou_a, last.senkou_b)), 4) if not np.isnan(last.senkou_b) else None,
                         "price_vs_cloud": ("above" if price > max(last.senkou_a, last.senkou_b) else "below" if price < min(last.senkou_a, last.senkou_b) else "inside") if not np.isnan(last.senkou_b) else None,
                         "tenkan_above_kijun": bool(last.tenkan > last.kijun)},
            "obv_trend_20": "rising" if df.obv.iat[-1] > df.obv.iat[-21] else "falling",
            "obv_vs_price_20": ("confirming" if (df.obv.iat[-1] > df.obv.iat[-21]) == (df.close.iat[-1] > df.close.iat[-21]) else "diverging"),
            "stochrsi": {"k": round(float(last.stochrsi_k), 1), "d": round(float(last.stochrsi_d), 1)},
        },
        "site": site_payload(df, sym, kind, res, sup, [tl_s, tl_r], fb),
    }
    if kind == "stock":
        for name, fn in (("sector", lambda: sector_strength(sym, df if a.tf == "1d" else None)), ("earnings", lambda: earnings_info(sym))):
            try: summary[name] = fn()
            except Exception as e: summary[name] = {"error": f"{type(e).__name__}: {e}"}
    os.makedirs(a.out, exist_ok=True)
    base = f"{sym.replace('^','').replace('=','').replace('-','_')}_{a.tf}"
    png = os.path.join(a.out, base + ".png")
    draw(df, min(SHOW_BARS[a.tf], len(df)), sym, a.tf, sup, res, [tl_s, tl_r], fb, png, price)
    js = os.path.join(a.out, base + ".json")
    with open(js, "w") as f: json.dump(summary, f, indent=1, default=str)
    print(json.dumps(summary, indent=1, default=str))
    print("CHART:", png)


if __name__ == "__main__":
    main()
