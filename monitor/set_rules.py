#!/usr/bin/env python3
"""
Writes his settings from the site into rules.json, so Telegram and the analyses work by the same numbers.
.github/workflows/sync-rules.yml runs this when he changes them on the site (sendRules in app.js), with the settings as JSON in RULES.
Only these fields can change, and all of them come together. One missing, unknown or impossible value stops it, and the old numbers stay.
"""
import json, os, re, sys

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules.json")
MOST = {"account": 1e7, "risk_usd": 1e7, "crypto_account": 1e7, "crypto_risk_usd": 1e7, "stock_commission_per_share": 100, "stock_commission_min": 1000,
        "crypto_fee_pct_per_side": 50, "min_reward_risk": 100}   # each one is from 0 up to this


def update(text, new):
    """The text of rules.json with the new numbers. Everything else in it stays as it is."""
    if not isinstance(new, dict) or set(new) != {*MOST, "free_orders"}: raise ValueError("the fields must be exactly " + ", ".join([*MOST, "free_orders"]))
    for k, v in new.items():
        if not (isinstance(v, bool) if k == "free_orders" else type(v) in (int, float) and 0 <= v <= MOST[k]): raise ValueError(f"{k} cannot be {v!r}")
        text, n = re.subn(rf'(?m)^( "{k}": )[^,\n]+', lambda m: m[1] + json.dumps(v), text)
        if n != 1: raise ValueError(f"{k} is missing in rules.json")
    json.loads(text)
    return text


if __name__ == "__main__":
    old = open(FILE, encoding="utf-8").read()
    try: new = update(old, json.loads(os.environ.get("RULES", "")))
    except ValueError as e: sys.exit(f"rules.json was not changed: {e}")
    if new != old: open(FILE, "w", encoding="utf-8").write(new)
    print("rules.json updated" if new != old else "nothing changed")
