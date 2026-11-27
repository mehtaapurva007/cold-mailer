import base64
import os

import pytest
from cryptography.exceptions import InvalidTag

from src import crypto, scan


def test_roundtrip_json(tmp_path):
    key = os.urandom(32)
    f = tmp_path / "q.enc"
    crypto.write_json_enc(f, {"id": "P0001", "x": "é"}, key)
    assert b"P0001" not in f.read_bytes()
    assert crypto.read_json_enc(f, key) == {"id": "P0001", "x": "é"}


def test_wrong_key_fails():
    blob = crypto.encrypt_bytes(b"secret", os.urandom(32))
    with pytest.raises(InvalidTag):
        crypto.decrypt_bytes(blob, os.urandom(32))


def test_load_key_validates_length():
    with pytest.raises(ValueError):
        crypto.load_key({"DATA_KEY": base64.b64encode(b"short").decode()})


def test_scan_blocks_emails_and_files():
    files = {"a.py": b"x = 'prof" + b"@" + b"uni.edu'", "b.py": b"ok", "data.xlsx": b"",
             "q.enc": b"x" + b"@y.org", "c.md": b"noreply" + b"@anthropic.com"}
    found = scan.problems(files, read=lambda p: files[p])
    assert any(f.startswith("a.py") for f in found)
    assert any(f.startswith("data.xlsx") for f in found)
    assert not any(f.startswith(("b.py", "q.enc", "c.md")) for f in found)
