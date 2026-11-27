import collections
import datetime as dt
from zoneinfo import ZoneInfo

from src import schedule as s

UTC = dt.timezone.utc
MON = dt.date(2026, 11, 30)


def prof(pid, tz="Asia/Kolkata", country="IN", subdiv="UP", city="Lucknow", inst="Inst L"):
    return dict(id=pid, timezone=tz, country=country, subdiv=subdiv, city=city,
                institute=inst, sendable=True)


def local(m, tz):
    return dt.datetime.fromisoformat(m).astimezone(ZoneInfo(tz))


def no_holidays():
    return collections.defaultdict(set)


def test_window_is_0730_to_1430_inclusive_local():
    mins = s.window_minutes(prof("P1"), MON)
    assert len(mins) == 421
    ist = ZoneInfo("Asia/Kolkata")
    assert mins[0].astimezone(ist).time() == dt.time(7, 30)
    assert mins[-1].astimezone(ist).time() == dt.time(14, 30)


def test_dst_day_keeps_local_window():
    p = prof("P1", tz="America/Los_Angeles", country="US", subdiv="CA", city="Berkeley")
    before, after = s.window_minutes(p, dt.date(2027, 3, 12)), s.window_minutes(p, dt.date(2027, 3, 15))
    assert before[0].hour == 15 and after[0].hour == 14  # 07:30 PST = 15:30Z, PDT = 14:30Z
    assert len(before) == len(after) == 421
    uk = prof("P2", tz="Europe/London", country="GB", subdiv="ENG", city="Cambridge")
    assert s.window_minutes(uk, dt.date(2027, 3, 29))[0].astimezone(ZoneInfo("Europe/London")).time() == dt.time(7, 30)


def test_weekend_and_holiday_excluded():
    h = no_holidays()
    h["IN"].add(dt.date(2026, 12, 1))
    p = prof("P1")
    assert not s.is_valid_day(p, dt.date(2026, 12, 5), h)  # Saturday
    assert not s.is_valid_day(p, dt.date(2026, 12, 6), h)  # Sunday
    assert not s.is_valid_day(p, dt.date(2026, 12, 1), h)  # national holiday
    assert s.is_valid_day(p, dt.date(2026, 12, 2), h)
    assert not s.is_valid_day(p, dt.date(2026, 11, 27), h)  # before start date


def test_city_holiday_blocks_only_that_city():
    h = no_holidays()
    h["Lucknow"].add(MON)
    lko, ahd = prof("P1"), prof("P2", subdiv="GJ", city="Ahmedabad", inst="Inst A")
    q = s.build_queue([lko, ahd], h)
    assert local(q["P1"]["send_utc"], "Asia/Kolkata").date() == dt.date(2026, 12, 1)
    assert local(q["P2"]["send_utc"], "Asia/Kolkata").date() == MON


def test_state_and_institute_holidays():
    h = no_holidays()
    h["IN-UP"].add(MON)
    h["Inst A"].add(MON)
    assert not s.is_valid_day(prof("P1"), MON, h)
    assert not s.is_valid_day(prof("P2", subdiv="GJ", city="Ahmedabad", inst="Inst A"), MON, h)
    assert s.is_valid_day(prof("P3", subdiv="KA", city="Bengaluru", inst="Inst B"), MON, h)


def test_global_one_minute_gap_across_overlapping_zones():
    profs = [prof(f"I{i}") for i in range(300)] + \
            [prof(f"S{i}", tz="Asia/Singapore", country="SG", subdiv="", city="Singapore", inst="NUS")
             for i in range(300)]
    q = s.build_queue(profs, no_holidays())
    mins = sorted(dt.datetime.fromisoformat(e["send_utc"]) for e in q.values())
    assert len(mins) == len(set(mins)) == 600
    assert all((b - a) >= dt.timedelta(minutes=1) for a, b in zip(mins, mins[1:]))
    for p in profs:
        assert s.in_window(p, dt.datetime.fromisoformat(q[p["id"]]["send_utc"]))


def test_day_overflow_goes_to_next_valid_day():
    profs = [prof(f"P{i}") for i in range(422)]
    q = s.build_queue(profs, no_holidays())
    assert local(q["P420"]["send_utc"], "Asia/Kolkata").date() == MON
    assert local(q["P421"]["send_utc"], "Asia/Kolkata").date() == dt.date(2026, 12, 1)


def test_overflow_skips_weekend():
    fri = dt.date(2026, 12, 4)
    q = s.build_queue([prof(f"P{i}") for i in range(422)], no_holidays(), start=fri)
    assert local(q["P421"]["send_utc"], "Asia/Kolkata").date() == dt.date(2026, 12, 7)


def test_sticky_requeue_and_pulled_gap():
    h = no_holidays()
    profs = [prof(f"P{i}") for i in range(5)]
    q1 = s.build_queue(profs, h)
    q1["P1"]["status"] = "pulled"
    q2 = s.build_queue(profs + [prof("P9")], h, queue=q1)
    for pid in ("P0", "P2", "P3", "P4"):
        assert q2[pid]["send_utc"] == q1[pid]["send_utc"]
    assert q2["P1"]["status"] == "pulled"
    assert q2["P9"]["send_utc"] not in {q2[p]["send_utc"] for p in ("P0", "P2", "P3", "P4")}


def test_daily_cap():
    q = s.build_queue([prof(f"P{i}") for i in range(10)], no_holidays(), cap=4)
    days = collections.Counter(local(e["send_utc"], "Asia/Kolkata").date() for e in q.values())
    assert days == {MON: 4, dt.date(2026, 12, 1): 4, dt.date(2026, 12, 2): 2}


def test_late_mail_inside_window_is_sent():
    h, p = no_holidays(), prof("P1")
    e = s.build_queue([p], h)["P1"]
    due = dt.datetime.fromisoformat(e["send_utc"])
    assert s.decide(e, p, due + dt.timedelta(minutes=30), None, h, {due}) == ("send", None)
    # but not within 60 s of the previous send
    now = due + dt.timedelta(minutes=30)
    assert s.decide(e, p, now, now - dt.timedelta(seconds=20), h, {due})[0] == "wait"


def test_late_mail_after_window_moves_to_next_day():
    h, p = no_holidays(), prof("P1")
    e = s.build_queue([p], h)["P1"]
    due = dt.datetime.fromisoformat(e["send_utc"])
    action, new = s.decide(e, p, due + dt.timedelta(hours=8), None, h, {due})
    assert action == "move"
    assert new.astimezone(ZoneInfo("Asia/Kolkata")).date() == dt.date(2026, 12, 1)
    assert s.in_window(p, new)


def test_replied_or_not_scheduled_is_skipped():
    h, p = no_holidays(), prof("P1")
    e = s.build_queue([p], h)["P1"]
    due = dt.datetime.fromisoformat(e["send_utc"])
    assert s.decide(e, dict(p, replied=True), due, None, h, {due})[0] == "skip"
    assert s.decide(dict(e, status="sent"), p, due, None, h, {due})[0] == "skip"
    assert s.decide(e, p, due - dt.timedelta(minutes=5), None, h, {due})[0] == "wait"
