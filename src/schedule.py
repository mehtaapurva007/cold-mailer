"""Step 5.7: place every sendable professor at a one-minute send slot (section 3 rules).

Rules:
- send window 07:30-14:30 inclusive in the professor's local time (421 slots/day)
- only working days that are not a national/state/city/institute holiday there
- at least one minute between any two emails, globally, in UTC
- professors in priority order; each takes the earliest free minute on its earliest valid day
- sticky: anything already placed keeps its minute; pulled mails leave a gap

Usage:
  python -m src.schedule queue --dry-run [--cap N] [--start YYYY-MM-DD]
  python -m src.schedule queue [--cap N]        # writes data/queue.json
"""
import argparse
import collections
import csv
import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UTC = dt.timezone.utc
IST = ZoneInfo("Asia/Kolkata")
WINDOW_START, WINDOW_END = dt.time(7, 30), dt.time(14, 30)
DEFAULT_START = dt.date(2026, 11, 30)
HORIZON_DAYS = 120
DEFAULT_CAP = 50  # emails per IST day (user decision 2026-11-28)
# Weekend days per country (Mon=0). Every country in the current list uses Sat-Sun.
WEEKENDS = collections.defaultdict(lambda: {5, 6}, {"IL": {4, 5}, "AE": {5, 6}, "SA": {4, 5}})
HOLDS_SLOT = {"scheduled", "sending", "sent"}  # statuses whose minute is taken


def minute(t):
    return t.astimezone(UTC).replace(second=0, microsecond=0)


def load_holidays(path=ROOT / "holidays.csv"):
    """place -> set(date). Place is a country code, 'CC-SUB', a city, or an institute name."""
    out = collections.defaultdict(set)
    with open(path) as f:
        for r in csv.DictReader(f):
            out[r["place"]].add(dt.date.fromisoformat(r["date"]))
    return out


def blocked_dates(prof, holidays):
    places = (prof["country"], f"{prof['country']}-{prof['subdiv']}", prof["city"], prof["institute"])
    return set().union(*(holidays.get(p, set()) for p in places))


def is_valid_day(prof, day, holidays, start=DEFAULT_START, breaks=()):
    if day < start or day.weekday() in WEEKENDS[prof["country"]]:
        return False
    if any(a <= day <= b for a, b in breaks):
        return False
    return day not in blocked_dates(prof, holidays)


def window_minutes(prof, day):
    """All UTC minutes of the local 07:30-14:30 window on `day`, inclusive, in order."""
    tz = ZoneInfo(prof["timezone"])
    t = dt.datetime.combine(day, WINDOW_START)
    end = dt.datetime.combine(day, WINDOW_END)
    out = []
    while t <= end:
        local = t.replace(tzinfo=tz)
        # skip wall-clock times that do not exist on a DST change day
        if local.astimezone(UTC).astimezone(tz).replace(tzinfo=None) == t:
            out.append(minute(local))
        t += dt.timedelta(minutes=1)
    return out


def in_window(prof, when):
    local = when.astimezone(ZoneInfo(prof["timezone"])).time()
    return WINDOW_START <= local <= WINDOW_END


def ist_day(t):
    return t.astimezone(IST).date()


def next_slot(prof, holidays, taken, not_before, start=DEFAULT_START, cap=None, per_day=None, breaks=()):
    """Earliest free UTC minute >= not_before on a valid local day, or None within the horizon."""
    tz = ZoneInfo(prof["timezone"])
    day = max(not_before.astimezone(tz).date(), start)
    for _ in range(HORIZON_DAYS):
        if is_valid_day(prof, day, holidays, start, breaks):
            for m in window_minutes(prof, day):
                if m < not_before or m in taken:
                    continue
                if cap and per_day[ist_day(m)] >= cap:
                    continue  # that IST day is full (a US window can span two IST days)
                return m
        day += dt.timedelta(days=1)
    return None


def entry(prof, m, status="scheduled"):
    tz = ZoneInfo(prof["timezone"])
    return dict(id=prof["id"], send_utc=m.isoformat(), send_local=m.astimezone(tz).isoformat(),
                timezone=prof["timezone"], status=status)


def build_queue(profs, holidays, queue=None, start=DEFAULT_START, cap=None, breaks=()):
    """Place new sendable professors; never move existing entries (sticky)."""
    queue = {k: dict(v) for k, v in (queue or {}).items()}
    taken, per_day = set(), collections.Counter()
    for e in queue.values():
        if e["status"] in HOLDS_SLOT:
            m = dt.datetime.fromisoformat(e["send_utc"])
            taken.add(m)
            per_day[ist_day(m)] += 1
    first = dt.datetime.combine(start, dt.time(0), tzinfo=UTC) - dt.timedelta(days=1)
    for p in profs:
        if not p.get("sendable") or p["id"] in queue:
            continue
        m = next_slot(p, holidays, taken, first, start, cap, per_day, breaks)
        if m is None:
            queue[p["id"]] = dict(id=p["id"], send_utc="", send_local="", timezone=p["timezone"],
                                  status="unplaced")
            continue
        taken.add(m)
        per_day[ist_day(m)] += 1
        queue[p["id"]] = entry(p, m)
    return queue


def decide(e, prof, now, last_send, holidays, taken, start=DEFAULT_START, cap=None, per_day=None):
    """Section 3.7 re-check at send time. Returns ('skip'|'wait'|'send', None) or ('move', new_minute)."""
    if e["status"] != "scheduled" or prof.get("replied") or prof.get("bounced"):
        return "skip", None
    due = dt.datetime.fromisoformat(e["send_utc"])
    if now < due:
        return "wait", None
    gap_ok = last_send is None or (now - last_send).total_seconds() >= 60
    today_ok = is_valid_day(prof, now.astimezone(ZoneInfo(prof["timezone"])).date(), holidays, start)
    if today_ok and in_window(prof, now):
        return ("send", None) if gap_ok else ("wait", None)
    others = taken - {due}
    return "move", next_slot(prof, holidays, others, minute(now) + dt.timedelta(minutes=1),
                             start, cap, per_day or collections.Counter())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["queue"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cap", type=int, default=DEFAULT_CAP, help="max emails per IST day (0 = no cap)")
    ap.add_argument("--start", type=dt.date.fromisoformat, default=DEFAULT_START)
    a = ap.parse_args()
    profs = json.loads((DATA / "professors.json").read_text())
    holidays = load_holidays()
    qfile = DATA / "queue.json"
    old = json.loads(qfile.read_text()) if qfile.exists() else {}
    q = build_queue(profs, holidays, old, a.start, a.cap)
    placed = sorted((e for e in q.values() if e["send_utc"]), key=lambda e: e["send_utc"])
    print(f"placed {len(placed)}, unplaced {sum(e['status'] == 'unplaced' for e in q.values())}, cap={a.cap}")
    print("\nFirst 30 by priority (id, institute, local time, IST, UTC):")
    for p in [p for p in profs if p["id"] in q and q[p["id"]]["send_utc"]][:30]:
        m = dt.datetime.fromisoformat(q[p["id"]]["send_utc"])
        loc = m.astimezone(ZoneInfo(p["timezone"]))
        print(f"  {p['id']} {p['institute'][:26]:26} {loc:%a %d %b %H:%M} local  "
              f"{m.astimezone(IST):%d %b %H:%M} IST  {m:%H:%M} UTC")
    print("\nEmails per IST day:")
    for d, n in sorted(collections.Counter(ist_day(dt.datetime.fromisoformat(e["send_utc"])) for e in placed).items()):
        print(f"  {d:%a %d %b %Y}: {n}")
    print("\nPer time zone, first and last send (local):")
    for tz in sorted({e["timezone"] for e in placed}):
        es = [e for e in placed if e["timezone"] == tz]
        print(f"  {tz:20} {len(es):3}  {es[0]['send_local'][:16]} .. {es[-1]['send_local'][:16]}")
    if not a.dry_run:
        qfile.write_text(json.dumps(q, indent=1))
        print(f"\nwrote {qfile}")
    else:
        print("\n(dry run: nothing written)")


if __name__ == "__main__":
    main()
