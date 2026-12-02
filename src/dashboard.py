"""Step 5.10: data for the private status dashboard (site/index.html).

The runner builds a JSON snapshot and encrypts it with DASHBOARD_PASSPHRASE
(PBKDF2-HMAC-SHA256 -> AES-256-GCM). The page and the encrypted file are public;
the browser decrypts after the user types the passphrase.

Wire format (dashboard.enc, JSON): {"v":1,"iter":N,"salt":b64,"iv":b64,"ct":b64}
"""
import base64
import collections
import datetime as dt
import hashlib
import json
import os
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ITERATIONS = 310_000
STATUSES = ("scheduled", "sending", "sent", "failed", "bounced", "replied", "auto_reply", "pulled", "unplaced")


def b64(b):
    return base64.b64encode(b).decode()


def derive(passphrase, salt, iterations=ITERATIONS):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(passphrase.encode())


def encrypt(obj, passphrase, iterations=ITERATIONS):
    salt, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(derive(passphrase, salt, iterations)).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    return json.dumps({"v": 1, "iter": iterations, "salt": b64(salt), "iv": b64(iv), "ct": b64(ct)}).encode()


def decrypt(blob, passphrase):
    w = json.loads(blob)
    key = derive(passphrase, base64.b64decode(w["salt"]), w["iter"])
    return json.loads(AESGCM(key).decrypt(base64.b64decode(w["iv"]), base64.b64decode(w["ct"]), None))


REPLY_STATUS = {"human": "replied", "bounce": "bounced", "auto_reply": "auto_reply"}


def shown_status(e):
    if e.get("status") == "sent" and e.get("reply") in REPLY_STATUS:
        return REPLY_STATUS[e["reply"]]
    return e.get("status", "")


def build(queue, professors, conversations=None, live=False):
    """Snapshot for the page. Row times stay in UTC (the browser shows local and IST); per_day is by IST date."""
    rows = []
    for pid, e in sorted(queue.items()):
        p = professors.get(pid, {})
        rows.append(dict(id=pid, name=p.get("name", ""), institute=p.get("institute", ""),
                         country=p.get("country", ""), tz=e.get("timezone") or p.get("timezone", ""),
                         send_utc=e.get("send_utc", ""), sent_at=e.get("sent_at", ""),
                         status=shown_status(e), area=p.get("research_area", "")))
    held = [dict(id=p["id"], name=p.get("name", ""), institute=p.get("institute", ""), reason=p.get("reason", ""))
            for p in professors.values() if not p.get("sendable")]
    counts = collections.Counter(r["status"] for r in rows)
    per_day = collections.defaultdict(collections.Counter)
    for r in rows:
        when = r["sent_at"] or r["send_utc"]
        if when:  # IST days, matching the 50/day cap
            day = dt.datetime.fromisoformat(when).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()
            per_day[day][r["status"]] += 1
    return dict(
        generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        live=live,
        counts={s: counts.get(s, 0) for s in STATUSES},
        held=len(held),
        per_day={d: dict(c) for d, c in sorted(per_day.items())},
        rows=rows,
        held_rows=held,
        conversations=conversations or [],
    )


def fingerprint(snapshot):
    """Hash without the timestamp, to skip pushes when nothing changed."""
    body = {k: v for k, v in snapshot.items() if k != "generated"}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
