import json

import pytest
from cryptography.exceptions import InvalidTag

from src import dashboard


Q = {"P1": dict(send_utc="2026-11-30T02:00:00+00:00", timezone="Asia/Kolkata", status="scheduled"),
     "P2": dict(send_utc="2026-11-30T02:01:00+00:00", timezone="Asia/Kolkata", status="sent",
                sent_at="2026-11-30T02:01:03+00:00")}
PROFS = {"P1": dict(id="P1", name="A B", institute="X", country="IN", sendable=True),
         "P2": dict(id="P2", name="C D", institute="X", country="IN", sendable=True),
         "P3": dict(id="P3", name="E F", institute="Y", country="SG", sendable=False, reason="missing email")}


def test_snapshot_counts_and_held():
    snap = dashboard.build(Q, PROFS)
    assert snap["counts"]["scheduled"] == 1 and snap["counts"]["sent"] == 1
    assert snap["held"] == 1 and snap["held_rows"][0]["reason"] == "missing email"
    assert snap["per_day"] == {"2026-11-30": {"scheduled": 1, "sent": 1}}


def test_encrypt_roundtrip_and_wire_format():
    blob = dashboard.encrypt({"x": 1}, "pass phrase", iterations=1000)
    wire = json.loads(blob)
    assert set(wire) == {"v", "iter", "salt", "iv", "ct"} and wire["iter"] == 1000
    assert dashboard.decrypt(blob, "pass phrase") == {"x": 1}
    with pytest.raises(InvalidTag):
        dashboard.decrypt(blob, "wrong")


def test_fingerprint_ignores_timestamp():
    a, b = dashboard.build(Q, PROFS), dashboard.build(Q, PROFS)
    b["generated"] = "later"
    assert dashboard.fingerprint(a) == dashboard.fingerprint(b)
