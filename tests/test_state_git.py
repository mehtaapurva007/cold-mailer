"""The state branch round-trip, against a throwaway local 'origin'."""
import os
import subprocess

from src import crypto, state


def sh(*a, cwd):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True)


def test_push_fetch_and_conflict(tmp_path, monkeypatch):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    sh("git", "init", "-q", "--bare", str(origin), cwd=tmp_path)
    sh("git", "init", "-q", str(work), cwd=tmp_path)
    sh("git", "remote", "add", "origin", str(origin), cwd=work)
    monkeypatch.chdir(work)
    key = os.urandom(32)

    assert state.fetch() == ("", {})
    assert state.push({"queue.enc": b"one"}, "")
    sha1, files = state.fetch()
    assert files == {"queue.enc": b"one"}
    assert state.push({"queue.enc": b"two"}, sha1)
    assert not state.push({"queue.enc": b"stale"}, sha1)  # lease protects the newer version
    # history stays one commit long
    state.fetch()
    assert subprocess.run(["git", "rev-list", "--count", state.remote_sha()],
                          capture_output=True, text=True).stdout.strip() == "1"

    # Store.save merges after a conflict: runner keeps touched ids, laptop's new ids survive
    enc = lambda q: crypto.encrypt_bytes(__import__("json").dumps(q).encode(), key)
    assert state.push({"queue.enc": enc({"A": {"status": "scheduled"}})}, state.remote_sha())
    st = state.Store(key).load()
    st.queue["A"]["status"] = "sent"
    st.touch("A")
    assert state.push({"queue.enc": enc({"A": {"status": "scheduled"}, "B": {"status": "scheduled"}})},
                      state.remote_sha())  # laptop adds B meanwhile
    assert st.save()
    final = state.Store(key).load().queue
    assert final == {"A": {"status": "sent"}, "B": {"status": "scheduled"}}
