#!/usr/bin/env python3
"""
Watches the alerts themselves: the last step of every alerts run (.github/workflows/monitor.yml). One message, to Telegram and to his phone, when
  * two runs in a row failed, so messages about a stop or a sale may be missing, and one when they work again
  * the Cloudflare Worker stopped starting runs (its GitHub token ran out, for example), and only GitHub's own schedule is left,
    which is supposed to come twice an hour and really comes once in a few hours
It needs no file of its own: what already happened, and whether he was already told, is read from the list of past runs. On Shabbat and
holidays nothing is sent, and the first run after them tells him if it is still so.
RESULT = "success" when every step of this run worked. Anything else also makes this step fail, so that the next run sees it in the list.
"""
import datetime as dt, json, os, sys, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

IL = ZoneInfo("Asia/Jerusalem")
try: from monitor import is_shabbat
except Exception as e:   # the alerts' own file is broken, and that is exactly what he has to hear about. Rough hours, only for that case
    print("monitor.py cannot be loaded:", type(e).__name__)
    is_shabbat = lambda t: (lambda x: x.weekday() == 4 and x.hour >= 15 or x.weekday() == 5 and x.hour < 21)(t.astimezone(IL))

QUIET = 2 * 3600   # seconds without a run started by the Worker, which starts one every quarter of an hour


def news(runs, now, this, event, result, shabbat):
    """The message to send now, or None. runs = the past runs, newest first; shabbat(time) = was it a time without messages."""
    at = lambda r: dt.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00"))
    past = [r for r in runs if r["id"] != this and r["conclusion"] in ("success", "failure", "timed_out")]
    failed = next((i for i, r in enumerate(past) if r["conclusion"] == "success"), len(past))   # how many failed in a row just before this one
    told = any(not shabbat(at(r)) for r in past[:max(0, failed - 1)])   # he hears about it from the second failure on
    if result != "success":
        if failed and not told:
            return ("⚠️ בדיקת ההתראות נכשלה פעמיים ברצף, ולכן אולי לא תגיע הודעה על סטופ או על מכירה\nעד שתקבל ✅, בדוק עסקאות פתוחות בעצמך"
                    "\nכדי לתקן, כתוב ל-Claude: ההתראות של רגע נכשלות")
        return None
    if told: return "✅ ההתראות חזרו לעבוד"
    if event != "schedule": return None
    last = next((at(r) for r in runs if r["event"] == "workflow_dispatch"), None)
    if last and (now - last).total_seconds() < QUIET: return None
    if any(r["event"] == "schedule" and (not last or (at(r) - last).total_seconds() >= QUIET) and not shabbat(at(r)) for r in past): return None   # already told
    return ("⚠️ השעון שמפעיל את ההתראות (Cloudflare) נעצר" + (f" ב-{last.astimezone(IL).strftime('%d/%m %H:%M')}" if last else "") +
            "\nהודעות יגיעו באיחור של כמה שעות, אז בדוק עסקאות פתוחות בעצמך\nכדי לתקן, כתוב ל-Claude: השעון של ההתראות של רגע נעצר")


def main():
    result, now = os.environ.get("RESULT", "success"), dt.datetime.now(dt.timezone.utc)
    try:
        url = f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/monitor.yml/runs?per_page=100"
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json"})
        runs = json.load(urllib.request.urlopen(req, timeout=20))["workflow_runs"]
        text = None if is_shabbat(now) else news(runs, now, int(os.environ["GITHUB_RUN_ID"]), os.environ["GITHUB_EVENT_NAME"], result, is_shabbat)
        if text:
            print("ALERT:", text.split("\n")[0])
            data = urllib.parse.urlencode({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage", data=data, timeout=20)
            import push; push.send(text)
    except Exception as e: print("the watchdog could not look or tell:", type(e).__name__)   # by itself this doesn't mean that the alerts don't work
    if result != "success": sys.exit("a step of this run failed")


if __name__ == "__main__":
    main()
