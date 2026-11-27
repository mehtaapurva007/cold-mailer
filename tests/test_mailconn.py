import smtplib

import pytest

from src import mailconn


class FakeConn:
    def quit(self):
        pass

    def logout(self):
        pass


def test_tls_context_allows_iitb_cipher():
    names = {c["name"] for c in mailconn.tls_context().get_ciphers()}
    assert "AES256-GCM-SHA384" in names


def test_check_reports_ok():
    ok, lines = mailconn.check("u", "t", smtp=lambda u, t: FakeConn(), imap=lambda u, t: FakeConn())
    assert ok and lines == ["SMTP ok", "IMAP ok"]


def test_check_failure_does_not_leak_details():
    def bad(u, t):
        raise smtplib.SMTPAuthenticationError(535, b"auth failed for ldapuser123")

    ok, lines = mailconn.check("ldapuser123", "tok", smtp=bad, imap=lambda u, t: FakeConn())
    assert not ok
    assert lines == ["SMTP failed: SMTPAuthenticationError", "IMAP ok"]
    assert all("ldapuser123" not in ln and "tok" not in ln for ln in lines)


def test_credentials_required():
    with pytest.raises(RuntimeError):
        mailconn.credentials({})
