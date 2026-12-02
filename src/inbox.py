"""Read-only INBOX polling for replies and bounces (FRIEND_PROMPT 5.9).

Headers are fetched with BODY.PEEK, so nothing is ever marked as read. Bounces get the
first 20 kB of the body (also PEEK) to find our Message-ID.
"""
import datetime as dt
import email
import email.utils
import re

from src import mailconn

HEADERS = "FROM SUBJECT IN-REPLY-TO REFERENCES AUTO-SUBMITTED X-AUTOREPLY CONTENT-TYPE"
BOUNCE_FROM = re.compile(r"mailer-daemon|postmaster|mail delivery", re.I)
AUTO_SUBJ = re.compile(r"out of (the )?office|automatic reply|auto[- ]?reply|away from|on leave|vacation", re.I)
MID = re.compile(r"<[^<>\s]+@[^<>\s]+>")


def classify(h, body=b""):
    frm = h.get("From", "")
    ctype = h.get("Content-Type", "")
    if BOUNCE_FROM.search(frm) or "delivery-status" in ctype.lower() or "report" in ctype.lower():
        return "bounce"
    auto = h.get("Auto-Submitted", "").lower()
    if (auto and auto != "no") or h.get("X-Autoreply") or AUTO_SUBJ.search(h.get("Subject", "")):
        return "auto_reply"
    return "human"


def match(h, body, by_mid, by_addr):
    ids = MID.findall(" ".join([h.get("In-Reply-To", ""), h.get("References", "")]))
    ids += MID.findall(body.decode("latin-1", "ignore"))
    for m in ids:
        if m in by_mid:
            return by_mid[m]
    addr = email.utils.parseaddr(h.get("From", ""))[1].lower()
    return by_addr.get(addr)


def poll(queue, professors, user, token, seen, since_days=21):
    """Return [(pid, kind)] for new messages. `seen` is a set of UIDs kept between calls."""
    by_mid = {e["message_id"]: pid for pid, e in queue.items() if e.get("message_id")}
    by_addr = {professors[pid]["email"].lower(): pid for pid, e in queue.items()
               if pid in professors and e.get("status") in ("sent", "sending")}
    if not by_mid:
        return []
    since = (dt.date.today() - dt.timedelta(days=since_days)).strftime("%d-%b-%Y")
    out = []
    m = mailconn.imap_connect(user, token)
    try:
        m.select("INBOX", readonly=True)
        typ, data = m.uid("SEARCH", None, "SINCE", since)
        for uid in (data[0] or b"").split():
            if uid in seen:
                continue
            typ, d = m.uid("FETCH", uid, f"(BODY.PEEK[HEADER.FIELDS ({HEADERS})])")
            h = email.message_from_bytes(d[0][1]) if d and d[0] else {}
            kind = classify(h)
            body = b""
            if kind == "bounce":
                typ, b = m.uid("FETCH", uid, "(BODY.PEEK[TEXT]<0.20480>)")
                body = b[0][1] if b and b[0] else b""
            pid = match(h, body, by_mid, by_addr)
            seen.add(uid)
            if pid:
                out.append((pid, kind))
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return out
