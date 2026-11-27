"""Encrypted runtime state, kept on a separate `state` branch as ONE orphan commit.

Every save replaces that single commit (force-push with lease), so the repo does not
grow with each status change. Files on the branch (all AES-GCM, see src/crypto.py):
  queue.enc       {id: entry}  entry = send_utc, send_local, timezone, status, ...
  professors.enc  [professor]  from data/professors.json
  drafts.enc      {id: {subject, text, html}}
  resume.enc      the resume PDF bytes
  config.enc      {"live": bool, "sender_name": str, "attachment_name": str}
  dashboard.enc   dashboard snapshot, encrypted with DASHBOARD_PASSPHRASE (src/dashboard.py)
  dashboard.meta  plaintext {"fingerprint": sha256} so unchanged snapshots are not re-pushed

Conflicts: the laptop may push new queue items while the runner works. On a rejected
push we re-read the branch and merge: the runner's version wins for ids it touched
this run (anything it sent or re-timed), the branch's version wins for everything else.
"""
import json
import os
import subprocess

from src import crypto

BRANCH = "state"
REF = f"refs/heads/{BRANCH}"
FILES = ("queue.enc", "professors.enc", "drafts.enc", "resume.enc", "config.enc",
         "dashboard.enc", "dashboard.meta")
GIT_ENV = {"GIT_AUTHOR_NAME": "cold-mailer", "GIT_AUTHOR_EMAIL": "cold-mailer@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "cold-mailer", "GIT_COMMITTER_EMAIL": "cold-mailer@users.noreply.github.com"}


def git(*args, data=None, check=True):
    r = subprocess.run(["git", *args], input=data, capture_output=True, env={**os.environ, **GIT_ENV})
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]} failed")  # no stderr: it can echo URLs
    return r


def remote_sha():
    r = git("ls-remote", "origin", REF, check=False)
    out = r.stdout.decode().split()
    return out[0] if out else ""


def fetch():
    """Return (sha, {name: bytes}) of the remote state branch ('' and {} if absent)."""
    sha = remote_sha()
    if not sha:
        return "", {}
    git("fetch", "-q", "origin", f"+{REF}:refs/remotes/origin/{BRANCH}")
    files = {}
    for name in FILES:
        r = git("show", f"{sha}:{name}", check=False)
        if r.returncode == 0:
            files[name] = r.stdout
    return sha, files


def push(files, base_sha):
    """Replace the branch with one orphan commit holding `files`. False if someone else pushed."""
    entries = []
    for name, blob in sorted(files.items()):
        oid = git("hash-object", "-w", "--stdin", data=blob).stdout.decode().strip()
        entries.append(f"100644 blob {oid}\t{name}")
    tree = git("mktree", data=("\n".join(entries) + "\n").encode()).stdout.decode().strip()
    commit = git("commit-tree", tree, "-m", "state", data=b"").stdout.decode().strip()
    r = git("push", "-q", f"--force-with-lease={REF}:{base_sha}", "origin", f"{commit}:{REF}", check=False)
    return r.returncode == 0


def merge_queue(remote, local, touched):
    """Runner wins for ids it touched; remote (laptop) wins for everything else, incl. new ids."""
    out = dict(remote)
    for pid in touched:
        if pid in local:
            out[pid] = local[pid]
    for pid, e in local.items():
        out.setdefault(pid, e)
    return out


class Store:
    def __init__(self, key=None):
        self.key = key or crypto.load_key()
        self.sha, self.raw = "", {}
        self.queue, self.touched = {}, set()

    def dec(self, name, default):
        blob = self.raw.get(name)
        return json.loads(crypto.decrypt_bytes(blob, self.key)) if blob else default

    def load(self):
        self.sha, self.raw = fetch()
        self.queue = self.dec("queue.enc", {})
        return self

    @property
    def professors(self):
        return {p["id"]: p for p in self.dec("professors.enc", [])}

    @property
    def drafts(self):
        return self.dec("drafts.enc", {})

    @property
    def config(self):
        return self.dec("config.enc", {"live": False})

    @property
    def resume(self):
        blob = self.raw.get("resume.enc")
        return crypto.decrypt_bytes(blob, self.key) if blob else None

    def put(self, name, blob):
        """Stage a non-queue file; it goes out with the next save()."""
        self.raw[name] = blob

    def touch(self, pid):
        self.touched.add(pid)

    def save(self, tries=4):
        """Push the queue; on conflict re-read and merge. Returns True on success."""
        for _ in range(tries):
            files = dict(self.raw)
            files["queue.enc"] = crypto.encrypt_bytes(json.dumps(self.queue).encode(), self.key)
            if push(files, self.sha):
                self.sha, self.raw = remote_sha(), files
                return True
            local, staged = self.queue, {k: files[k] for k in ("dashboard.enc", "dashboard.meta") if k in files}
            self.load()
            self.raw.update(staged)
            self.queue = merge_queue(self.queue, local, self.touched)
        return False

    def refresh(self):
        """Pick up laptop changes (new items, drafts, config) without losing our own."""
        sha = remote_sha()
        if sha and sha != self.sha:
            local = self.queue
            self.load()
            self.queue = merge_queue(self.queue, local, self.touched)
