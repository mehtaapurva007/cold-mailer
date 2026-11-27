"""Step 5.3: build holidays.csv (date, scope, place, name, source_url).

National and state holidays come from the `holidays` library. City and
institute closures found by web search are kept in data/local_holidays.csv
(same columns) and merged in. The scheduler reads holidays.csv only.
"""
import csv
import datetime as dt
import json
from pathlib import Path

import holidays

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
START = dt.date(2026, 11, 30)
END = dt.date(2027, 3, 31)
LIB_URL = "https://pypi.org/project/holidays/"


def library_rows(locations):
    rows = []
    for country, subdiv in sorted(locations):
        national = holidays.country_holidays(country, years=[2026, 2027])
        local = holidays.country_holidays(country, subdiv=subdiv or None, years=[2026, 2027])
        for day, name in sorted(local.items()):
            if not START <= day <= END:
                continue
            is_national = day in national and national.get(day) == name
            scope = "national" if is_national or not subdiv else "state"
            place = country if scope == "national" else f"{country}-{subdiv}"
            rows.append(dict(date=day.isoformat(), scope=scope, place=place, name=name, source_url=LIB_URL))
    return rows


def main():
    profs = json.loads((DATA / "professors.json").read_text())
    locations = {(p["country"], p["subdiv"] if p["country"] != "SG" else "") for p in profs if p["country"]}
    rows = library_rows(locations)
    extra = DATA / "local_holidays.csv"
    if extra.exists():
        with open(extra) as f:
            rows += list(csv.DictReader(f))
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: (r["date"], r["place"])):
        key = (r["date"], r["place"], r["name"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    with open(ROOT / "holidays.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["date", "scope", "place", "name", "source_url"])
        w.writeheader()
        w.writerows(out)
    print(len(out), "holiday rows written")


if __name__ == "__main__":
    main()
