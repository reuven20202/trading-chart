#!/usr/bin/env python3
"""
The Telegram messages, also as notifications of the app itself on his phone (Web Push). monitor.py (_send) and watchdog.py call send() for every message.
There is no service in the middle: a message goes to the push server of whoever made the browser (Apple, for an iPhone), encrypted so that only his
device can read it (RFC 8291) and signed with our own key (RFC 8292).
monitor/push.json is public: "key" is the public key the site needs to connect a device, and "devices" are random names. The private key and the
addresses of the devices are sealed with the bot's token, like his amounts.
Run by itself, by .github/workflows/push-device.yml: sends a test to the device that the site sent (connectPush in app.js), and saves it if the test
was taken. Without a device it only makes the keys, once.
Self-check: python3 monitor/check.py
"""
import base64, hmac, json, os, re, struct, sys, time, urllib.error, urllib.parse, urllib.request
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import monitor as M

FILE = os.path.join(M.ROOT, "monitor", "push.json")
P256 = ec.SECP256R1()

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def un64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
def private(s): return ec.derive_private_key(int.from_bytes(un64(s), "big"), P256)
def public(key): return key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def load():
    """{"private": our key, "devices": {name: {"endpoint", "p256dh", "auth"}}}"""
    return M.unseal(json.load(open(FILE, encoding="utf-8"))["sealed"]) if os.path.exists(FILE) else {"devices": {}}

def save(box):
    json.dump({"_note": "The phones that get the alerts as notifications. Written by monitor/push.py. The addresses are sealed with the bot's token.",
               "key": b64(public(private(box["private"]))), "devices": sorted(box["devices"]), "sealed": M.seal(box)}, open(FILE, "w", encoding="utf-8"), indent=1)


def encrypt(text, p256dh, auth, me=None, salt=None):
    """RFC 8291. me and salt are new for every message; only the self-check gives them."""
    me, salt, his = me or ec.generate_private_key(P256), salt or os.urandom(16), un64(p256dh)
    hkdf = lambda salt, secret, info, n: hmac.digest(hmac.digest(salt, secret, "sha256"), info + b"\1", "sha256")[:n]
    shared = me.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(P256, his))
    secret = hkdf(un64(auth), shared, b"WebPush: info\0" + his + public(me), 32)
    key, nonce = hkdf(salt, secret, b"Content-Encoding: aes128gcm\0", 16), hkdf(salt, secret, b"Content-Encoding: nonce\0", 12)
    return salt + struct.pack(">IB", 4096, 65) + public(me) + AESGCM(key).encrypt(nonce, text.encode() + b"\2", None)

def signature(key, endpoint):
    """RFC 8292: tells the push server that the message is from us."""
    to = urllib.parse.urlsplit(endpoint)
    claims = {"aud": f"{to.scheme}://{to.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": M.SITE}
    text = b64(b'{"typ":"JWT","alg":"ES256"}') + "." + b64(json.dumps(claims).encode())
    r, s = utils.decode_dss_signature(key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64(public(key))}"


def post(box, d, text):
    """One message to one device. Returns the push server's answer: 201 = taken, 404 or 410 = the device is gone, 0 = no answer."""
    link = (re.findall(re.escape(M.SITE) + r"\S*", text) or [M.SITE])[-1]
    title, _, body = re.sub("(?m)^", "\u200f", text.replace(link, "").strip()).partition("\n")   # the mark keeps a line that starts with TSLA right to left
    # "web_push": 8030 = an iPhone can show it by itself. sw.js shows the same JSON in other browsers. The limit is 4 KB, and a Hebrew letter takes 2 bytes
    data = json.dumps({"web_push": 8030, "notification": {"title": title, "body": body[:1500], "navigate": link}}, ensure_ascii=False)
    # the phone is off or has no reception: "enter" and "close to an entry" are dropped after half an hour, because the price has moved. The rest wait a day
    head = {"TTL": "1800" if text[0] in "🟢👀" else "86400", "Urgency": "high", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
            "Authorization": signature(private(box["private"]), d["endpoint"])}
    for wait in (2, 0):
        try: return urllib.request.urlopen(urllib.request.Request(d["endpoint"], data=encrypt(data, d["p256dh"], d["auth"]), headers=head), timeout=10).status
        except urllib.error.HTTPError as e: code, why = e.code, " ".join(re.findall(r'"reason" *: *"(\w+)"', e.read(500).decode(errors="replace")))   # Apple's word for it. Nothing else is printed: the log is public
        except OSError as e: code, why = 0, type(e).__name__
        if 0 < code < 500: break
        time.sleep(wait)
    print("push failed:", code, why)
    return code

def send(text):
    """To every connected device. One that is gone leaves the file, and the site connects it again when he opens it there (healPush in app.js)."""
    box = load()
    for name, d in list(box["devices"].items()):
        if post(box, d, text) in (404, 410): del box["devices"][name]; save(box)


def main():
    try: box = load()
    except ValueError: box = {}   # the bot has a new token, so what was sealed with the old one is lost
    if "private" not in box:
        box = {"private": b64(ec.generate_private_key(P256).private_numbers().private_value.to_bytes(32, "big")), "devices": {}}
        save(box); print("new keys")
    # read from the event file and never printed: the log of a public repository is public
    new = (json.load(open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8")).get("inputs") or {}).get("device")
    if not new: return
    d = json.loads(new)
    if set(d) != {"id", "endpoint", "p256dh", "auth"} or not re.fullmatch("[0-9a-f]{16}", d["id"]) or not d["endpoint"].startswith("https://"): sys.exit("this is not a device")
    name = d.pop("id")
    if post(box, d, "✅ ההתראות של רגע מחוברות\nמעכשיו כל הודעה שנשלחת לטלגרם מגיעה גם לכאן") != 201: sys.exit("the test was not taken, so the device was not saved")
    box["devices"][name] = d
    save(box); print("the device took the test and was saved")


if __name__ == "__main__":
    main()
