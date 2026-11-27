import datetime as dt
import email

import pytest

from src import mailer, runner, schedule, state

UTC = dt.timezone.utc
P = dict(id="P1", email="a" + "@x.test", timezone="Asia/Kolkata", country="IN", subdiv="GJ",
         city="Ahmedabad", institute="Inst", sendable=True)


class FakeStore:
    def __init__(self, queue):
        self.queue, self.touched, self.saves = queue, set(), 0
        self.config = {"live": True, "sender_name": "S", "attachment_name": "R.pdf"}
        self.professors = {"P1": P}
        self.drafts = {"P1": dict(subject="Sub", text="hi", html="<p>hi</p>")}
        self.resume = b"%PDF-1.4"

    def touch(self, pid):
        self.touched.add(pid)

    def save(self):
        self.saves += 1
        return True

    def refresh(self):
        pass


def make(monkeypatch, at, sends=None, fail=None):
    q = schedule.build_queue([P], {})
    st = FakeStore(q)
    r = runner.Runner(st, {}, ("u", "t"), "me" + "@x.test")
    sent = sends if sends is not None else []

    def smtp(msg, u, t):
        assert st.queue["P1"]["status"] == "sending" or r.dry_limit  # marker saved first
        if fail:
            raise fail
        sent.append(msg)

    monkeypatch.setattr(mailer, "smtp_send", smtp)
    monkeypatch.setattr(mailer, "append_sent", lambda m, u, t: None)
    monkeypatch.setattr(runner, "now", lambda: at)
    return r, st, sent


def due(st):
    return dt.datetime.fromisoformat(st.queue["P1"]["send_utc"])


def test_message_is_multipart_alternative_with_pdf():
    msg = mailer.build("me" + "@x.test", "Me", "p" + "@x.test", dict(subject="S", text="t", html="<b>t</b>"),
                       "<id1" + "@iitb.ac.in>", b"%PDF", "A_B_Resume.pdf")
    parsed = email.message_from_bytes(msg.as_bytes())
    types = [p.get_content_type() for p in parsed.walk()]
    assert "multipart/alternative" in types and "text/plain" in types and "text/html" in types
    att = [p for p in parsed.walk() if p.get_filename()]
    assert att[0].get_filename() == "A_B_Resume.pdf" and att[0].get_content_type() == "application/pdf"


def test_sends_when_due_and_marks_sent(monkeypatch):
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 2, 0, 5, tzinfo=UTC))
    assert due(st) == dt.datetime(2026, 11, 30, 2, 0, tzinfo=UTC)
    r.tick_live()
    assert len(sent) == 1 and st.queue["P1"]["status"] == "sent"
    assert st.queue["P1"]["message_id"] == sent[0]["Message-ID"]
    r.tick_live()
    assert len(sent) == 1  # never twice


def test_not_due_yet_waits(monkeypatch):
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 1, 59, tzinfo=UTC))
    r.tick_live()
    assert not sent and st.queue["P1"]["status"] == "scheduled"


def test_late_after_window_moves(monkeypatch):
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 10, 0, tzinfo=UTC))  # 15:30 IST
    r.tick_live()
    assert not sent and st.queue["P1"]["status"] == "scheduled"
    assert schedule.ist_day(due(st)) == dt.date(2026, 12, 1)


def test_smtp_failure_retries_then_fails(monkeypatch):
    import smtplib
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 2, 0, 5, tzinfo=UTC),
                       fail=smtplib.SMTPServerDisconnected("x"))
    r.tick_live()
    e = st.queue["P1"]
    assert e["status"] == "scheduled" and e["reason"] == "SMTPServerDisconnected"
    assert due(st) > dt.datetime(2026, 11, 30, 2, 9, tzinfo=UTC)
    e["attempts"] = runner.MAX_ATTEMPTS - 1
    monkeypatch.setattr(runner, "now", lambda: due(st) + dt.timedelta(seconds=5))
    r.last_send = None
    r.tick_live()
    assert st.queue["P1"]["status"] == "failed"


def test_recover_checks_sent_folder(monkeypatch):
    r, st, _ = make(monkeypatch, dt.datetime(2026, 11, 30, 2, 0, tzinfo=UTC))
    st.queue["P1"].update(status="sending", message_id="<m" + "@iitb.ac.in>")
    monkeypatch.setattr(mailer, "in_sent", lambda mid, u, t: True)
    r.recover()
    assert st.queue["P1"]["status"] == "sent"
    st.queue["P1"]["status"] = "sending"
    monkeypatch.setattr(mailer, "in_sent", lambda mid, u, t: False)
    r.recover()
    assert st.queue["P1"]["status"] == "scheduled"


def test_dry_run_goes_to_sender_and_keeps_queue(monkeypatch):
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 5, 0, tzinfo=UTC))
    r.dry_limit = 1
    before = dict(st.queue["P1"])
    r.tick_dry()
    assert sent[0]["To"] == "me" + "@x.test"
    assert st.queue["P1"] == before


def test_not_live_does_nothing(monkeypatch):
    r, st, sent = make(monkeypatch, dt.datetime(2026, 11, 30, 2, 0, 5, tzinfo=UTC))
    st.config = {"live": False}
    r.run(dt.datetime(2026, 11, 30, 3, 0, tzinfo=UTC))
    assert not sent


def test_merge_queue_runner_wins_for_touched_laptop_for_rest():
    remote = {"A": {"s": "laptop"}, "B": {"s": "laptop"}, "N": {"s": "new"}}
    local = {"A": {"s": "runner"}, "B": {"s": "runner-untouched"}}
    out = state.merge_queue(remote, local, {"A"})
    assert out == {"A": {"s": "runner"}, "B": {"s": "laptop"}, "N": {"s": "new"}}


@pytest.mark.parametrize("line,expected", [
    (b'(\\HasNoChildren \\Sent) "/" "Sent Items"', "Sent Items"),
    (b'(\\HasNoChildren) "." "INBOX.Sent"', "INBOX.Sent"),
])
def test_sent_folder_detection(line, expected):
    class Imap:
        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"', line]
    assert mailer.sent_folder(Imap()) == expected
