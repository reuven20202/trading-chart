#!/usr/bin/env python3
"""
Backtest the shape of a trade plan on the symbol's own history.

  python3 plan_backtest.py TSLA --tf 1d --entry 396 --stop 384.5 --target 412 --op above

It finds every past breakout of the same kind (op=above: a close above the highest high of the
previous 20 bars; op=below: a close below the lowest low of the previous 20 bars), and replays the
plan with the SAME risk distance in ATR units and the SAME reward:risk as the plan you give:
stop first = -1R, target first = +R (a bar touching both counts as a loss), no hit within the time
limit = closed at the last close. Prints JSON: signals, win rate, average R, expectancy, median bars.
"""
import argparse, json, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze as A  # noqa: E402

MAX_BARS = {"15m": 32, "1h": 30, "4h": 40, "1d": 30, "1wk": 20}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--tf", default="4h", choices=list(A.TF))
    ap.add_argument("--entry", type=float, required=True)
    ap.add_argument("--stop", type=float, required=True)
    ap.add_argument("--target", type=float, required=True)
    ap.add_argument("--op", choices=["above", "below"], default="above")
    ap.add_argument("--lookback", type=int, default=20)
    a = ap.parse_args()

    sym, _ = A.norm_symbol(a.symbol)
    interval, rng, rs = A.TF[a.tf]
    rng = {"1d": "5y", "1wk": "10y"}.get(a.tf, rng)
    df, _ = A.fetch(sym, interval, rng)
    if rs:
        df = df.resample(rs, origin="epoch").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    df = A.add_indicators(df)
    atr_now = float(df.atr.iat[-1])
    risk = abs(a.entry - a.stop)
    if risk <= 0 or atr_now <= 0:
        sys.exit("entry and stop must differ")
    risk_atr = risk / atr_now
    rr = abs(a.target - a.entry) / risk
    long = a.op == "above"

    H, L, C, ATR = df.high.values, df.low.values, df.close.values, df.atr.values
    n, mx = len(df), MAX_BARS.get(a.tf, 30)
    trades, i = [], max(a.lookback, 30)
    while i < n - 1:
        prev_hi, prev_lo = H[i - a.lookback:i].max(), L[i - a.lookback:i].min()
        sig = C[i] > prev_hi if long else C[i] < prev_lo
        if not sig or np.isnan(ATR[i]):
            i += 1; continue
        e = C[i]; r_ = risk_atr * ATR[i]
        stop = e - r_ if long else e + r_
        tgt = e + rr * r_ if long else e - rr * r_
        res, bars, kind = None, None, "timeout"
        for j in range(i + 1, min(n, i + 1 + mx)):
            hit_stop = L[j] <= stop if long else H[j] >= stop
            hit_tgt = H[j] >= tgt if long else L[j] <= tgt
            if hit_stop: res, bars, kind = -1.0, j - i, "stop"; break
            if hit_tgt: res, bars, kind = rr, j - i, "win"; break
        if res is None:
            j = min(n - 1, i + mx)
            if j - i < mx and j == n - 1:
                break  # still open at the end of the data
            res, bars = ((C[j] - e) / r_ if long else (e - C[j]) / r_), j - i
        trades.append({"date": df.index[i].strftime("%Y-%m-%d %H:%M"), "outcome": kind, "R": round(float(res), 2), "bars": int(bars)})
        i += bars + 1  # no overlapping trades

    Rs = np.array([t["R"] for t in trades]) if trades else np.array([])
    pct = lambda k: round(sum(t["outcome"] == k for t in trades) / len(trades) * 100, 1) if trades else None
    out = {
        "symbol": sym, "timeframe": a.tf, "setup": f"close {'above 20-bar high' if long else 'below 20-bar low'}",
        "plan": {"entry": a.entry, "stop": a.stop, "target": a.target, "reward_risk": round(rr, 2), "risk_in_atr": round(risk_atr, 2)},
        "history_bars": n, "signals": int(len(trades)),
        "win_rate_pct": pct("win"), "stop_rate_pct": pct("stop"), "timeout_pct": pct("timeout"),
        "avg_R": round(float(Rs.mean()), 2) if len(Rs) else None,
        "breakeven_win_rate_pct": round(100 / (1 + rr), 1),
        "median_bars": int(np.median([t["bars"] for t in trades])) if trades else None,
        "last_signals": trades[-5:],
        "note": "small sample, read with care" if len(trades) < 15 else "",
    }
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
