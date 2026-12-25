#!/usr/bin/env python3
"""
Writes his settings from the site, so Telegram works by the same numbers. .github/workflows/sync-rules.yml runs this when he saves them there
(sendRules in app.js). They come as the input of the run and are read from the event file, because the log of a public repository is public.
  * what is not personal (commissions, the free-orders box, the reward for a dollar of risk) goes into rules.json
  * his amounts go into monitor/settings.json, sealed with the bot's token (monitor.py: seal). "id" is a random number from the site: it lets
    his phone see that these are the settings it sent, and says nothing about them
All the fields come together. One missing, unknown or impossible value stops it, and the old numbers stay.
"""
import json, os, re, sys
import monitor as M

RULES, SETTINGS = os.path.join(M.ROOT, "rules.json"), os.path.join(M.ROOT, "monitor", "settings.json")
MOST = {"stock_commission_per_share": 100, "stock_commission_min": 1000, "crypto_fee_pct_per_side": 50, "min_reward_risk": 100}   # each one is from 0 up to this
OWN = dict.fromkeys(("account", "risk_usd", "crypto_account", "crypto_risk_usd", "max_weekly_loss_usd"), 1e7)


def check(new):
    if not isinstance(new, dict) or set(new) != {*MOST, *OWN, "free_orders", "id"}: raise ValueError("the fields must be exactly " + ", ".join([*MOST, *OWN, "free_orders", "id"]))
    for k, v in new.items():
        ok = isinstance(v, bool) if k == "free_orders" else isinstance(v, str) and re.fullmatch("[0-9a-f]{16}", v) if k == "id" else type(v) in (int, float) and 0 <= v <= {**MOST, **OWN}[k]
        if not ok: raise ValueError(f"{k} is not a possible value")   # without the value itself: this is printed in a public log

def public(text, new):
    """The text of rules.json with the new numbers. Everything else in it stays as it is."""
    for k in (*MOST, "free_orders"):
        text, n = re.subn(rf'(?m)^( "{k}": )[^,\n]+', lambda m: m[1] + json.dumps(new[k]), text)
        if n != 1: raise ValueError(f"{k} is missing in rules.json")
    json.loads(text)
    return text


if __name__ == "__main__":
    try:
        new = json.loads(json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8"))["inputs"]["rules"]); check(new)
        text = public(open(RULES, encoding="utf-8").read(), new); box = M.seal({k: new[k] for k in OWN})
    except (ValueError, KeyError) as e: sys.exit(f"the settings were not changed: {e}")
    open(RULES, "w", encoding="utf-8").write(text)
    json.dump({"_note": "His amounts, sealed with the bot's token. Written by monitor/set_rules.py whenever he saves his settings on the site.", "id": new["id"], "sealed": box}, open(SETTINGS, "w", encoding="utf-8"), indent=1)
    print("settings saved")
