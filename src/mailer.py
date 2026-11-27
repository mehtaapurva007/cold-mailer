"""Build and send one email, and keep a copy in the IMAP Sent folder."""
import email.utils
import imaplib
import re
import time
from email.message import EmailMessage

from src import mailconn

SENT_NAMES = ("Sent", "Sent Items", "Sent Messages", "INBOX.Sent", "Sent Mail")
LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) "(?P<sep>[^"]*)" (?P<name>.+)')


def new_message_id():
    return email.utils.make_msgid(domain="iitb.ac.in")


def build(sender, sender_name, to, draft, message_id, resume=None, attachment_name="Resume.pdf"):
    """multipart/alternative (text + HTML) with the resume attached."""
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((sender_name, sender))
    msg["To"] = to
    msg["Subject"] = draft["subject"]
    msg["Date"] = email.utils.formatdate(localtime=False)
    msg["Message-ID"] = message_id
    msg.set_content(draft["text"])
    msg.add_alternative(draft["html"], subtype="html")
    if resume:
        msg.add_attachment(resume, maintype="application", subtype="pdf", filename=attachment_name)
    return msg


def smtp_send(msg, user, token):
    s = mailconn.smtp_connect(user, token)
    try:
        s.send_message(msg)
    finally:
        try:
            s.quit()
        except Exception:
            pass


def sent_folder(imap):
    """Find the Sent mailbox by the \\Sent flag, else by common names."""
    typ, lines = imap.list()
    names = []
    for raw in lines or []:
        m = LIST_RE.match(raw.decode(errors="replace"))
        if not m:
            continue
        name = m.group("name").strip().strip('"')
        if "\\sent" in m.group("flags").lower():
            return name
        names.append(name)
    for cand in SENT_NAMES:
        for n in names:
            if n.lower() == cand.lower():
                return n
    return None


def quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def append_sent(msg, user, token):
    imap = mailconn.imap_connect(user, token)
    try:
        folder = sent_folder(imap)
        if not folder:
            raise RuntimeError("no Sent folder")
        typ, _ = imap.append(quote(folder), "(\\Seen)", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        if typ != "OK":
            raise RuntimeError("append refused")
    finally:
        imap.logout()


def in_sent(message_id, user, token):
    """True if a message with this Message-ID is already in the Sent folder (crash recovery)."""
    imap = mailconn.imap_connect(user, token)
    try:
        folder = sent_folder(imap)
        if not folder:
            return False
        imap.select(quote(folder), readonly=True)
        typ, data = imap.search(None, "HEADER", "Message-ID", quote(message_id.strip("<>")))
        return typ == "OK" and bool(data and data[0].split())
    finally:
        imap.logout()
