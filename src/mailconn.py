"""IITB mailbox connections (SMTP for sending, IMAP for Sent copies and replies).

Credentials come from the environment (GitHub Secrets) or the git-ignored .env:
  SMTP_USER         bare LDAP ID
  SENDER_APP_TOKEN  IITB SSO Access Token (not the LDAP password)

`python -m src.mailconn` logs in to both servers, sends nothing, reads nothing,
and prints only "SMTP ok" / "IMAP ok" (or the error class name).
"""
import imaplib
import os
import smtplib
import ssl
import sys

from src.crypto import _dotenv

SMTP_HOST, SMTP_PORT = "smtp-auth.iitb.ac.in", 587
IMAP_HOST, IMAP_PORT = "imap.iitb.ac.in", 993
TIMEOUT = 30


def tls_context():
    """IITB's IMAP server offers only one legacy cipher, so allow it explicitly."""
    ctx = ssl.create_default_context()
    ctx.set_ciphers("DEFAULT:AES256-GCM-SHA384")
    return ctx


def credentials(env=None):
    env = env if env is not None else {**_dotenv(), **os.environ}
    user, token = env.get("SMTP_USER", "").strip(), env.get("SENDER_APP_TOKEN", "").strip()
    if not user or not token:
        raise RuntimeError("SMTP_USER and SENDER_APP_TOKEN must be set")
    return user, token


def smtp_connect(user, token):
    s = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=TIMEOUT)
    s.starttls(context=tls_context())
    s.login(user, token)
    return s


def imap_connect(user, token):
    m = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=tls_context(), timeout=TIMEOUT)
    m.login(user, token)
    return m


def check(user, token, smtp=smtp_connect, imap=imap_connect):
    """Return (ok, lines). Lines never contain the user, token, or server replies."""
    lines, ok = [], True
    for label, connect, close in (("SMTP", smtp, lambda c: c.quit()), ("IMAP", imap, lambda c: c.logout())):
        try:
            close(connect(user, token))
            lines.append(f"{label} ok")
        except Exception as e:  # report the error type only; messages can echo the username
            ok = False
            lines.append(f"{label} failed: {type(e).__name__}")
    return ok, lines


def main():
    ok, lines = check(*credentials())
    print("\n".join(lines))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
