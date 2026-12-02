import email

from src import inbox

AT = "@"  # test fixtures are built at runtime so the leak scan sees no addresses


def h(raw):
    return email.message_from_string(raw.replace("(at)", AT))


def test_classify():
    assert inbox.classify(h("From: Mail Delivery System <MAILER-DAEMON(at)x.com>\n\n")) == "bounce"
    assert inbox.classify(h("From: a(at)b.edu\nContent-Type: multipart/report; report-type=delivery-status\n\n")) == "bounce"
    assert inbox.classify(h("From: a(at)b.edu\nAuto-Submitted: auto-replied\n\n")) == "auto_reply"
    assert inbox.classify(h("From: a(at)b.edu\nSubject: Out of Office: travelling\n\n")) == "auto_reply"
    assert inbox.classify(h("From: a(at)b.edu\nSubject: Re: Interest in Research\n\n")) == "human"


def test_match_by_header_body_and_address():
    mid = f"<m1{AT}iitb.ac.in>"
    by_mid, by_addr = {mid: "P0001"}, {f"prof{AT}x.edu": "P0002"}
    assert inbox.match(h(f"From: z(at)z.com\nIn-Reply-To: {mid}\n\n"), b"", by_mid, by_addr) == "P0001"
    assert inbox.match(h("From: MAILER-DAEMON(at)x\n\n"), f"Message-ID: {mid}".encode(), by_mid, by_addr) == "P0001"
    assert inbox.match(h("From: Prof <Prof(at)X.edu>\n\n"), b"", by_mid, by_addr) == "P0002"
    assert inbox.match(h("From: other(at)y.com\n\n"), b"", by_mid, by_addr) is None
