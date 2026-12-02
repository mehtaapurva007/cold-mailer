"""The sender loop that runs inside GitHub Actions (tick.yml).

Each run lives ~5 h 40 min. Every minute it sends at most one due email, re-checking
the section-3 rules at send time, saves state, and at the end starts its successor.

Real sends happen only when config.enc has "live": true (set at step 5.11 after the
user's go). With DRY_RUN=true, the next DRY_RUN_LIMIT scheduled emails are sent to
SENDER_EMAIL instead of the professors, and the queue is not changed.

Logs contain only internal ids (P0123) and status words.
"""
import collections
import datetime as dt
import os
import smtplib
import socket
import subprocess
import sys
import time

import json

from src import dashboard, inbox, mailconn, mailer, schedule
from src.state import Store

UTC = dt.timezone.utc
RUN_SECONDS = int(os.environ.get("RUN_SECONDS", 5 * 3600 + 40 * 60))
KEEP_POLLING_DAYS = 14
MAX_ATTEMPTS = 3  # first try + at most two retries
DASHBOARD_EVERY = dt.timedelta(minutes=15)  # keeps state pushes (and repo traffic) small


def now():
    return dt.datetime.now(UTC)


def log(*words):
    print(f"{now():%H:%M:%S}", *words, flush=True)


def taken_and_counts(queue):
    taken, per_day = set(), collections.Counter()
    for e in queue.values():
        if e["status"] in schedule.HOLDS_SLOT and e.get("send_utc"):
            m = dt.datetime.fromisoformat(e["send_utc"])
            taken.add(m)
            per_day[schedule.ist_day(m)] += 1
    return taken, per_day


def retime(e, prof, m):
    e["send_utc"] = m.isoformat()
    e["send_local"] = m.astimezone(schedule.ZoneInfo(prof["timezone"])).isoformat()


class Runner:
    def __init__(self, store, holidays, creds, sender, dry_limit=0):
        self.st, self.holidays, self.creds, self.sender = store, holidays, creds, sender
        self.dry_limit, self.dry_sent = dry_limit, set()
        self.last_send = None
        self.passphrase = os.environ.get("DASHBOARD_PASSPHRASE", "")
        self.last_dashboard = None
        self.seen_uids, self.last_poll = set(), None

    # --- crash recovery -------------------------------------------------
    def recover(self):
        for pid, e in self.st.queue.items():
            if e["status"] != "sending":
                continue
            try:
                found = mailer.in_sent(e["message_id"], *self.creds)
            except (OSError, mailconn.imaplib.IMAP4.error):
                log(pid, "recover-check-skipped")
                continue
            e["status"] = "sent" if found else "scheduled"
            self.st.touch(pid)
            log(pid, "recovered", e["status"])
        self.st.save()

    # --- one email ------------------------------------------------------
    def send_one(self, pid, e, to, dry=False):
        cfg, prof = self.st.config, self.st.professors[pid]
        draft = self.st.drafts.get(pid)
        if not draft:
            log(pid, "no-draft")
            return
        mid = mailer.new_message_id()
        msg = mailer.build(self.sender, cfg.get("sender_name", ""), to, draft, mid,
                           self.st.resume, cfg.get("attachment_name", "Resume.pdf"))
        if not dry:  # durable "sending" marker before the SMTP call (idempotency)
            e.update(status="sending", message_id=mid, attempts=e.get("attempts", 0) + 1)
            self.st.touch(pid)
            if not self.st.save():
                e["status"] = "scheduled"
                log(pid, "state-push-failed-not-sent")
                return
        try:
            mailer.smtp_send(msg, *self.creds)
        except (smtplib.SMTPException, OSError) as err:
            self.last_send = now()
            self.fail(pid, e, prof, type(err).__name__, dry)
            return
        self.last_send = now()
        if dry:
            self.dry_sent.add(pid)
            log(pid, "test-sent")
        else:
            e.update(status="sent", sent_at=self.last_send.isoformat())
            log(pid, "sent")
        try:
            mailer.append_sent(msg, *self.creds)
        except Exception:
            if not dry:
                e["sent_copy_failed"] = True
            log(pid, "sent_copy_failed")
        if not dry:
            self.st.save()

    def fail(self, pid, e, prof, reason, dry):
        log(pid, "failed", reason)
        if dry:
            self.dry_sent.add(pid)
            return
        e["reason"] = reason
        if e.get("attempts", 1) >= MAX_ATTEMPTS:
            e["status"] = "failed"
        else:
            taken, per_day = taken_and_counts(self.st.queue)
            m = schedule.next_slot(prof, self.holidays, taken - {dt.datetime.fromisoformat(e["send_utc"])},
                                   schedule.minute(now()) + dt.timedelta(minutes=10),
                                   cap=schedule.DEFAULT_CAP, per_day=per_day)
            e["status"] = "scheduled" if m else "failed"
            if m:
                retime(e, prof, m)
        self.st.save()

    # --- one minute -----------------------------------------------------
    def tick_live(self):
        q, profs = self.st.queue, self.st.professors
        due = sorted((e["send_utc"], pid) for pid, e in q.items()
                     if e["status"] == "scheduled" and e.get("send_utc") and pid in profs)
        t = now()
        for send_utc, pid in due:
            if dt.datetime.fromisoformat(send_utc) > t:
                break
            e, prof = q[pid], profs[pid]
            taken, per_day = taken_and_counts(q)
            action, new = schedule.decide(e, prof, t, self.last_send, self.holidays, taken,
                                          cap=schedule.DEFAULT_CAP, per_day=per_day)
            if action == "send":
                self.send_one(pid, e, prof["email"])
                return  # at most one email per minute
            if action == "wait":
                return
            if action == "move":
                if new:
                    retime(e, prof, new)
                    log(pid, "moved")
                else:
                    e["status"] = "unplaced"
                    log(pid, "unplaced")
                self.st.touch(pid)
                self.st.save()

    def tick_dry(self):
        """Send the next scheduled emails to the sender's own address, now, if inside that
        professor's window on a valid day. Queue unchanged."""
        q, profs, t = self.st.queue, self.st.professors, now()
        if self.last_send and (t - self.last_send).total_seconds() < 60:
            return
        for send_utc, pid in sorted((e["send_utc"], pid) for pid, e in q.items()
                                    if e["status"] == "scheduled" and e.get("send_utc")):
            if pid in self.dry_sent or pid not in profs:
                continue
            prof = profs[pid]
            local_day = t.astimezone(schedule.ZoneInfo(prof["timezone"])).date()
            if schedule.in_window(prof, t) and schedule.is_valid_day(prof, local_day, self.holidays, start=local_day):
                self.send_one(pid, q[pid], self.sender, dry=True)
                return

    # --- replies and bounces (5.9) ---------------------------------------
    def poll_inbox(self):
        t = now()
        if self.last_poll and (t - self.last_poll).total_seconds() < 55:
            return
        self.last_poll = t
        try:
            hits = inbox.poll(self.st.queue, self.st.professors, *self.creds, self.seen_uids)
        except (OSError, mailconn.imaplib.IMAP4.error):
            log("poll-skipped")
            return
        changed = False
        for pid, kind in hits:
            e = self.st.queue[pid]
            if e.get("reply") == kind or (e.get("reply") in ("human", "bounce") and kind == "auto_reply"):
                continue
            e["reply"] = kind
            e["reply_at"] = t.isoformat()
            if kind in ("human", "bounce") and e["status"] == "scheduled":
                e["status"] = "pulled"  # never mailed
            self.st.touch(pid)
            changed = True
            log(pid, kind)
        if changed:
            self.st.save()

    # --- dashboard ------------------------------------------------------
    def publish_dashboard(self, force=False):
        """Rebuild the encrypted snapshot at most every 15 min, and only if something changed."""
        if not self.passphrase:
            return
        t = now()
        if not force and self.last_dashboard and t - self.last_dashboard < DASHBOARD_EVERY:
            return
        self.last_dashboard = t
        snap = dashboard.build(self.st.queue, self.st.professors, live=bool(self.st.config.get("live")))
        fp = dashboard.fingerprint(snap)
        meta = self.st.raw.get("dashboard.meta")
        if meta and json.loads(meta).get("fingerprint") == fp:
            return
        self.st.put("dashboard.enc", dashboard.encrypt(snap, self.passphrase))
        self.st.put("dashboard.meta", json.dumps({"fingerprint": fp}).encode())
        self.st.save()
        log("dashboard", "updated")

    # --- whole run ------------------------------------------------------
    def should_continue(self):
        q = self.st.queue.values()
        if not self.st.config.get("live"):
            return False
        if any(e["status"] in ("scheduled", "sending") for e in q):
            return True
        recent = [dt.datetime.fromisoformat(e["sent_at"]) for e in q if e.get("sent_at")]
        return bool(recent) and now() - max(recent) < dt.timedelta(days=KEEP_POLLING_DAYS)

    def run(self, deadline):
        dry = self.dry_limit > 0
        if not dry and not self.st.config.get("live"):
            self.publish_dashboard(force=True)
            log("not-live", "exiting")
            return
        if not dry:
            self.recover()
        while now() < deadline:
            try:
                self.st.refresh()
                if dry:
                    self.tick_dry()
                    if len(self.dry_sent) >= self.dry_limit:
                        log("dry-run-done")
                        return
                else:
                    self.tick_live()
                    self.publish_dashboard()
                    self.poll_inbox()
            except (OSError, socket.gaierror, RuntimeError) as err:  # transient: log and go on
                log("transient", type(err).__name__)
            time.sleep(60 - now().second + 1)


def start_successor():
    r = subprocess.run(["gh", "workflow", "run", "tick.yml", "--ref", "main"], capture_output=True)
    log("successor", "started" if r.returncode == 0 else "start-failed")


def main():
    started = now()
    deadline = started + dt.timedelta(seconds=RUN_SECONDS)
    dry_limit = int(os.environ.get("DRY_RUN_LIMIT", "2")) if os.environ.get("DRY_RUN") == "true" else 0
    if dry_limit:
        deadline = min(deadline, started + dt.timedelta(minutes=30))
    creds = mailconn.credentials()
    sender = os.environ["SENDER_EMAIL"].strip()
    store = Store().load()
    r = Runner(store, schedule.load_holidays(), creds, sender, dry_limit)
    r.run(deadline)
    if not dry_limit and r.should_continue():
        start_successor()
    log("run-end")


if __name__ == "__main__":
    sys.exit(main())
