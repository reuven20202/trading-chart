#!/usr/bin/env python3
"""
Backtest the shape of a trade plan on the symbol's own history.

  python3 plan_backtest.py TSLA --tf 1d --entry 396 --stop 384.5 --target 412 --op above

It finds every past breakout of the same kind (op=above: a close above the highest high of the
previous 20 bars; op=below: a close below the lowest low of the previous 20 bars), and replays the
plan with the SAME risk distance in ATR units and the SAME reward:risk as the plan you give:
stop first = -1R, target first = +R (a bar touching both counts as a loss), no hit within the time
limit = closed at the last close. Prints JSON: signals, win rate, average R, expectancy, median bars, and what is left after
commissions on the account of the tests ($1,000, $20 a trade), not on his: his amounts are private and what is published is not.
same_plan_everywhere_pct = the success of the same stop and target in all S&P 500 stocks (or 14 coins). It is the better guess for the next trade:
a stock whose own past looked good did no better afterwards (tools/strong-dip-finder/references/evidence.md).
Run it once per plan. Changing the stop or the target until the numbers look good only fits the plan to the past.
"""
import argparse, json, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze as A  # noqa: E402

MAX_BARS = {"15m": 32, "1h": 30, "4h": 40, "1d": 30, "1wk": 20}
RULES = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "rules.json"), encoding="utf-8"))

# Success % of daily breakouts by the shape of the plan, measured like here: S&P 500 members 2005-2026 without commission (42,000 to 120,000 trades
# a cell), and 14 coins 2022-2026 with the fee (412 to 946). Rows: the stop in ATR. Columns: the target as a multiple of the risk.
STOPS, TARGETS = [.5, .75, 1, 1.5, 2, 3], [1, 1.5, 2, 2.5, 3, 4]
EVERYWHERE = {"stock": [[46, 39, 33, 29, 25, 21], [49, 40, 34, 30, 27, 23], [50, 41, 36, 32, 29, 26], [52, 44, 39, 36, 35, 34], [54, 46, 43, 42, 41, 41], [55, 51, 50, 50, 50, 50]],
              "crypto": [[40, 35, 32, 30, 28, 23], [44, 38, 35, 30, 26, 22], [47, 40, 35, 30, 26, 23], [52, 44, 37, 32, 30, 28], [52, 44, 39, 35, 35, 34], [53, 47, 45, 43, 43, 41]]}

def everywhere(kind, stop_atr, rr):
    return round(float(np.interp(stop_atr, STOPS, [np.interp(rr, TARGETS, row) for row in EVERYWHERE[kind]])))


def plan_past(symbol, sc):
    """The success of a bull scenario for publish.py, by the target the site and Telegram hold it to (best_target in monitor.py)."""
    E, S, f = float(sc["entry"]), float(sc["stop"]), RULES["crypto_fee_pct_per_side"] / 100 if A.norm_symbol(symbol)[1] == "crypto" else 0
    rr = lambda t: ((t - E) - (E + t) * f) / ((E - S) + (E + S) * f)
    T = sorted(float(t) for t in sc["targets"] if float(t) > E)[:2]; t = next((t for t in T if rr(t) >= RULES["min_reward_risk"]), max(T))
    r = test(symbol, sc.get("entry_tf", "4h"), E, S, t); m = r["money"] or {}
    pct = {"win": m.get("after_fees") or m.get("with_free_orders"), "win_paid": m.get("with_commission")}
    return {"stop": S, "target": t, "n": r["signals"], **{k: round(v["success_pct"]) for k, v in pct.items() if v}, **({"all": r["same_plan_everywhere_pct"]} if r["same_plan_everywhere_pct"] else {})}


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
    print(json.dumps(test(a.symbol, a.tf, a.entry, a.stop, a.target, a.op, a.lookback), indent=1))


def test(symbol, tf, entry, stop_, target, op="above", lookback=20):
    sym, kind = A.norm_symbol(symbol)
    interval, rng, rs = A.TF[tf]
    rng = {"1d": "5y", "1wk": "10y"}.get(tf, rng)
    df, _ = A.fetch(sym, interval, rng)
    if rs:
        df = df.resample(rs, origin="epoch").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    df = A.add_indicators(df)
    atr_now = float(df.atr.iat[-1])
    risk = abs(entry - stop_)
    if risk <= 0 or atr_now <= 0:
        sys.exit("entry and stop must differ")
    risk_atr = risk / atr_now
    rr = abs(target - entry) / risk
    long = op == "above"

    H, L, C, ATR = df.high.values, df.low.values, df.close.values, df.atr.values
    n, mx = len(df), MAX_BARS.get(tf, 30)
    trades, money, i = [], [], max(lookback, 30)
    coin = "crypto_" if kind == "crypto" else ""
    account, usd_risk = 1000, RULES["tested_risk_usd"]
    fees = [0] if coin else [0, 2 * RULES["stock_commission_min"]]

    def left(R, e, r_, fee):
        """Dollars left from one trade: the risk with the commissions inside it, and no more than the account in the position."""
        f = 0.02 * RULES["crypto_fee_pct_per_side"] * e if coin else 0
        q = min(max(0, usd_risk - fee) / (r_ + f), account / e)
        return q * (R * r_ - f) - fee
    while i < n - 1:
        prev_hi, prev_lo = H[i - lookback:i].max(), L[i - lookback:i].min()
        sig = C[i] > prev_hi if long else C[i] < prev_lo
        if not sig or np.isnan(ATR[i]):
            i += 1; continue
        e = C[i]; r_ = risk_atr * ATR[i]
        stop = e - r_ if long else e + r_
        tgt = e + rr * r_ if long else e - rr * r_
        res, bars, how = None, None, "timeout"
        for j in range(i + 1, min(n, i + 1 + mx)):
            hit_stop = L[j] <= stop if long else H[j] >= stop
            hit_tgt = H[j] >= tgt if long else L[j] <= tgt
            if hit_stop: res, bars, how = -1.0, j - i, "stop"; break
            if hit_tgt: res, bars, how = rr, j - i, "win"; break
        if res is None:
            j = min(n - 1, i + mx)
            if j - i < mx and j == n - 1:
                break  # still open at the end of the data
            res, bars = ((C[j] - e) / r_ if long else (e - C[j]) / r_), j - i
        trades.append({"date": df.index[i].strftime("%Y-%m-%d %H:%M"), "outcome": how, "R": round(float(res), 2), "bars": int(bars)})
        money.append([left(res, e, r_, fee) for fee in fees])
        i += bars + 1  # no overlapping trades

    Rs = np.array([t["R"] for t in trades]) if trades else np.array([])
    pct = lambda k: round(sum(t["outcome"] == k for t in trades) / len(trades) * 100, 1) if trades else None
    net = {n: {"success_pct": round(float(np.mean([m[k] > 0 for m in money]) * 100), 1), "avg_usd_per_trade": round(float(np.mean([m[k] for m in money])), 2)}
           for k, n in enumerate(["after_fees"] if coin else ["with_free_orders", "with_commission"])} if money else None
    if net: net.update(risk_usd=usd_risk, he_pays_now="after_fees" if coin else "with_free_orders" if RULES["free_orders"] else "with_commission")
    return {
        "symbol": sym, "timeframe": tf, "setup": f"close {'above 20-bar high' if long else 'below 20-bar low'}",
        "plan": {"entry": entry, "stop": stop_, "target": target, "reward_risk": round(rr, 2), "risk_in_atr": round(risk_atr, 2)},
        "history_bars": n, "signals": int(len(trades)),
        "win_rate_pct": pct("win"), "stop_rate_pct": pct("stop"), "timeout_pct": pct("timeout"),
        "avg_R": round(float(Rs.mean()), 2) if len(Rs) else None,
        "breakeven_win_rate_pct": round(100 / (1 + rr), 1), "money": net,
        "same_plan_everywhere_pct": everywhere(kind, risk_atr, rr) if long and tf == "1d" else None,
        "median_bars": int(np.median([t["bars"] for t in trades])) if trades else None,
        "last_signals": trades[-5:],
        "note": "under 30 past trades: too few to mean anything" if len(trades) < 30 else "",
    }


if __name__ == "__main__":
    main()
