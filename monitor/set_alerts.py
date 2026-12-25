#!/usr/bin/env python3
"""
Keeps the price alerts that he sets on the site, so that they come when it is closed too. .github/workflows/sync-alerts.yml runs this whenever he adds or
deletes one (sendAlerts in app.js). A device sends all the alerts that are waiting on it, "on", and the names of the ones that rang or were deleted, "gone".
They are added to what is here and never replace it, so a device that has not seen the news of the other one cannot delete or bring back anything.
They are read from the event file, because the log of a public repository is public.
monitor/alerts.json is public too, so the list is there twice, closed both times: "sealed" with the bot's token, for monitor.py, which decides and sends,
and "worker", which only the Cloudflare Worker can open. It looks at the prices every minute (cloudflare/alerts-cron.js). "ids" are random names: the
site sees by them that its alerts arrived.
"""
import json, os, re, sys
import monitor as M, push as P

WORKER = "BPZs8geE-zN8WkWB9e7_7W5DmdDCYRBPMZsOT0kGY3_dAqISWqCpdjmnAUAzMHrB94Pynt7t4a1KD_3aitfq9OI"   # the Worker's public key. The private half is its secret ALERTS_KEY, and is nowhere else
ID = "[0-9a-f]{16}"
TEXTS = {"id": ID, "key": r"[A-Z0-9.^-]{1,15}", "kind": "stock|crypto", "dir": "up|down"}   # and "price", and "at" = when he set it


def check(new):
    if not isinstance(new, dict) or set(new) != {"on", "gone"} or not all(isinstance(new[k], list) and len(new[k]) <= 1000 for k in new): raise ValueError("this is not a message of the site")
    if not all(isinstance(i, str) and re.fullmatch(ID, i) for i in new["gone"]): raise ValueError("one of the names is not a name")
    for a in new["on"]:
        if (not isinstance(a, dict) or set(a) != {*TEXTS, "price", "at"} or not all(isinstance(a[k], str) and re.fullmatch(p, a[k]) for k, p in TEXTS.items())
                or not all(type(a[k]) in (int, float) and 0 < a[k] < 1e12 for k in ("price", "at"))): raise ValueError("one of these is not a price alert")

def lock(text):
    """For the Worker only: a key made for this message, agreed with the Worker's public key (ECDH), and AES-GCM."""
    me, nonce = P.ec.generate_private_key(P.P256), os.urandom(12)
    key = me.exchange(P.ec.ECDH(), P.ec.EllipticCurvePublicKey.from_encoded_point(P.P256, P.un64(WORKER)))
    return ".".join(map(P.b64, (P.public(me), nonce, P.AESGCM(key).encrypt(nonce, text.encode(), None))))


def main():
    new = (json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8")).get("inputs") or {}).get("alerts")
    try: new = json.loads(new) if new else {"on": [], "gone": []}; check(new)   # without a message (this file changed) his alerts stay as they are
    except ValueError as e: sys.exit(f"the alerts were not changed: {e}")
    try: old = M.my_alerts()
    except ValueError: old = {"on": [], "gone": []}   # the bot has a new token. The site sees that its alerts are missing and sends them again
    gone = [*dict.fromkeys(old["gone"] + new["gone"])][-1000:]
    on = [*{a["id"]: a for a in old["on"] + new["on"] if a["id"] not in gone}.values()]
    json.dump({"_note": "The price alerts he set on the site, closed. Written by monitor/set_alerts.py.", "ids": [a["id"] for a in on],
               "sealed": M.seal({"on": on, "gone": gone}), "worker": lock(json.dumps(on))}, open(M.ALERTS, "w", encoding="utf-8"), indent=1)
    print("price alerts saved:", len(on))


if __name__ == "__main__":
    main()
