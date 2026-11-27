"""Pre-push leak scan: refuse to push files that contain email addresses or personal data files.

Scans every file tracked by git (what a push would publish). Exit code 1 on any hit.
"""
import json
import re
import subprocess
import sys

EMAIL_RE = re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
ALLOWED_EMAILS = {b"noreply@anthropic.com", b"you@example.com", b"cold-mailer@users.noreply.github.com"}
FORBIDDEN_SUFFIXES = (".xlsx", ".xls", ".pdf", ".env")
FORBIDDEN_PARTS = ("resume", "professors.json", "review_people", "drafts/")


def local_names():
    """Professor names from the local (git-ignored) list, to catch them in tracked files."""
    try:
        profs = json.loads(open("data/professors.json").read())
    except FileNotFoundError:
        return []
    return [p["name"].encode() for p in profs if len(p["name"]) >= 8]


def problems(files, read=lambda p: open(p, "rb").read(), names=()):
    out = []
    for path in files:
        low = path.lower()
        if low.endswith(FORBIDDEN_SUFFIXES) or any(part in low for part in FORBIDDEN_PARTS):
            out.append(f"{path}: forbidden file")
            continue
        if low.endswith(".enc"):
            continue  # ciphertext
        body = read(path)
        if any(n in body for n in names):
            out.append(f"{path}: contains a professor name")
            continue
        for m in EMAIL_RE.finditer(body):
            if m.group(0).lower() not in ALLOWED_EMAILS:
                out.append(f"{path}: contains an email address")
                break
    return out


def main():
    files = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    found = problems(files, names=local_names())
    for line in found:
        print("BLOCKED", line)
    if found:
        sys.exit(1)
    print(f"scan ok: {len(files)} files, no emails or personal files")


if __name__ == "__main__":
    main()
