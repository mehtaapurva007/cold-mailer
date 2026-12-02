"""Laptop-side control of the encrypted `state` branch.

  python -m src.statectl upload-test   # professors + queue + TEST drafts + resume, live=false
  python -m src.statectl status        # counts per status (no personal data)

Uploading never makes anything live: config.enc is written with "live": false.
Going live is a separate, explicit step (5.11) after the user's go.
"""
import collections
import json
import sys
from pathlib import Path

from src import crypto, schedule, state

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SENDER_NAME = "Apurva Mehta"
ATTACHMENT = "Apurva_Mehta_Resume.pdf"


def enc_json(obj, key):
    return crypto.encrypt_bytes(json.dumps(obj, ensure_ascii=False).encode(), key)


def test_draft(p):
    text = (f"This is a TEST of the cold-mailer sender for {p['id']} ({p['institute']}).\n"
            f"In live mode this email would go to the professor at this minute "
            f"in their local time ({p['timezone']}).\nThe resume should be attached.\n")
    html = "<p>" + text.replace("\n", "<br>").replace("TEST", "<b>TEST</b>") + "</p>"
    return dict(subject=f"[TEST] cold-mailer delivery check {p['id']}", text=text, html=html)


def upload_test():
    key = crypto.load_key()
    profs = json.loads((DATA / "professors.json").read_text())
    queue = schedule.build_queue(profs, schedule.load_holidays(), cap=schedule.DEFAULT_CAP)
    drafts = {p["id"]: test_draft(p) for p in profs if p["id"] in queue}
    files = {
        "professors.enc": enc_json(profs, key),
        "queue.enc": enc_json(queue, key),
        "drafts.enc": enc_json(drafts, key),
        "config.enc": enc_json({"live": False, "sender_name": SENDER_NAME, "attachment_name": ATTACHMENT}, key),
        "resume.enc": crypto.encrypt_bytes((ROOT / "resume.pdf").read_bytes(), key),
    }
    sha = state.remote_sha()
    print("uploaded" if state.push(files, sha) else "upload rejected (state branch changed); retry")


REAL_START = schedule.dt.date(2026, 12, 3)


def upload_real():
    """Real drafts + final resume + queue from REAL_START, still live=false."""
    key = crypto.load_key()
    profs = json.loads((DATA / "professors.json").read_text())
    queue = schedule.build_queue(profs, schedule.load_holidays(), start=REAL_START, cap=schedule.DEFAULT_CAP)
    all_drafts = json.loads((ROOT / "drafts/drafts.json").read_text())
    drafts = {pid: {k: d[k] for k in ("subject", "text", "html")} for pid, d in all_drafts.items() if pid in queue}
    missing = [pid for pid in queue if pid not in drafts]
    if missing:
        sys.exit(f"{len(missing)} queued professors have no draft; stopping")
    files = {
        "professors.enc": enc_json(profs, key),
        "queue.enc": enc_json(queue, key),
        "drafts.enc": enc_json(drafts, key),
        "config.enc": enc_json({"live": False, "sender_name": SENDER_NAME, "attachment_name": ATTACHMENT}, key),
        "resume.enc": crypto.encrypt_bytes((ROOT / "Apurva_Mehta_Resume.pdf").read_bytes(), key),
    }
    sha = state.remote_sha()
    print(f"queue {len(queue)}, drafts {len(drafts)}:",
          "uploaded" if state.push(files, sha) else "upload rejected (state branch changed); retry")


def go_live():
    st = state.Store().load()
    cfg = dict(st.config, live=True)
    st.put("config.enc", enc_json(cfg, crypto.load_key()))
    print("live" if st.save() else "save failed")


def status():
    st = state.Store().load()
    print("live:", st.config.get("live"))
    print(dict(collections.Counter(e["status"] for e in st.queue.values())))


if __name__ == "__main__":
    {"upload-test": upload_test, "upload-real": upload_real, "go-live": go_live, "status": status}[sys.argv[1]]()
