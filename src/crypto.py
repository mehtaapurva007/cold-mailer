"""AES-256-GCM helpers. The key is DATA_KEY: 32 random bytes, base64-encoded.

Encrypted file format: b"CM1" + 12-byte nonce + ciphertext (with GCM tag).

Usage:
  python -m src.crypto genkey          # writes DATA_KEY into .env (never prints it)
  python -m src.crypto encrypt IN OUT  # IN plaintext file -> OUT .enc
  python -m src.crypto decrypt IN OUT
"""
import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"CM1"
ROOT = Path(__file__).resolve().parent.parent


def load_key(env=os.environ):
    raw = env.get("DATA_KEY") or _dotenv().get("DATA_KEY")
    if not raw:
        raise RuntimeError("DATA_KEY is not set (GitHub Secret or .env)")
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise ValueError("DATA_KEY must decode to 32 bytes")
    return key


def _dotenv():
    f = ROOT / ".env"
    if not f.exists():
        return {}
    pairs = (ln.split("=", 1) for ln in f.read_text().splitlines() if "=" in ln and not ln.startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def encrypt_bytes(data: bytes, key: bytes) -> bytes:
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, MAGIC)


def decrypt_bytes(blob: bytes, key: bytes) -> bytes:
    if not blob.startswith(MAGIC):
        raise ValueError("not an encrypted cold-mailer file")
    nonce, ct = blob[3:15], blob[15:]
    return AESGCM(key).decrypt(nonce, ct, MAGIC)


def write_json_enc(path, obj, key):
    Path(path).write_bytes(encrypt_bytes(json.dumps(obj, ensure_ascii=False).encode(), key))


def read_json_enc(path, key):
    return json.loads(decrypt_bytes(Path(path).read_bytes(), key))


def genkey():
    env = ROOT / ".env"
    if "DATA_KEY" in _dotenv():
        print(".env already has DATA_KEY; not overwriting")
        return
    with open(env, "a") as f:
        f.write(f"DATA_KEY={base64.b64encode(os.urandom(32)).decode()}\n")
    os.chmod(env, 0o600)
    print("DATA_KEY written to .env (not shown)")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "genkey":
        genkey()
    elif cmd in ("encrypt", "decrypt"):
        fn = encrypt_bytes if cmd == "encrypt" else decrypt_bytes
        Path(sys.argv[3]).write_bytes(fn(Path(sys.argv[2]).read_bytes(), load_key()))
    else:
        print(__doc__)
