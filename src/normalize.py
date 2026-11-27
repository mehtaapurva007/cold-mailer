"""Step 5.2: turn the Excel database into data/professors.json.

The Excel file is never modified. Research areas come only from the Excel
column; rows without a usable area go on the needs-a-human list.
"""
import csv
import json
import re
import sys
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
HEADERS = {"prof name", "name of professor", "x", "professor name"}
INDIA_SHEET = "IIMs  ISB"

# institute -> (display name, city, state/province, country code, IANA zone)
LOCATIONS = {
    "IIM A": ("IIM Ahmedabad", "Ahmedabad", "GJ", "IN", "Asia/Kolkata"),
    "IIM B": ("IIM Bangalore", "Bengaluru", "KA", "IN", "Asia/Kolkata"),
    "IIM C": ("IIM Calcutta", "Kolkata", "WB", "IN", "Asia/Kolkata"),
    "IIM K": ("IIM Kozhikode", "Kozhikode", "KL", "IN", "Asia/Kolkata"),
    "IIM L": ("IIM Lucknow", "Lucknow", "UP", "IN", "Asia/Kolkata"),
    "ISB": ("Indian School of Business", "Hyderabad", "TS", "IN", "Asia/Kolkata"),
    "NUS": ("National University of Singapore", "Singapore", "", "SG", "Asia/Singapore"),
    "NTU": ("Nanyang Technological University", "Singapore", "", "SG", "Asia/Singapore"),
    "NYU Stern": ("NYU Stern School of Business", "New York", "NY", "US", "America/New_York"),
    "Cambridge": ("University of Cambridge", "Cambridge", "ENG", "GB", "Europe/London"),
    "Umich": ("University of Michigan", "Ann Arbor", "MI", "US", "America/Detroit"),
    "UC Berkeley": ("UC Berkeley", "Berkeley", "CA", "US", "America/Los_Angeles"),
}
DOMAIN_INSTITUTE = {"iiml.ac.in": "IIM L"}
# Excel "areas" that are a school name, not a research area.
NOT_AN_AREA = {"haas school of business"}
PARTICLES = {"van", "von", "de", "der", "den", "da", "di", "del", "la", "le", "du", "bin", "binti"}


def clean(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def read_rows(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        for i, r in enumerate(ws.iter_rows(values_only=True), 1):
            vals = [clean(c) for c in r] + [""] * 4
            if ws.title == "NTU":
                cell = vals[0]
                if not cell.startswith("|") or cell.startswith("|--"):
                    continue
                parts = [p.strip() for p in cell.strip("|").split("|")] + ["", ""]
                if parts[0].lower() in HEADERS:
                    continue
                yield ws.title, i, parts[0], parts[1], parts[2], "NTU"
                continue
            name, area, email = vals[:3]
            inst = vals[3] if ws.max_column >= 4 else ws.title
            if not (name or area or email) or name.lower() in HEADERS:
                continue
            yield ws.title, i, name, area, email, inst


PREFIX_RE = re.compile(r"^((assoc|asst|adjunct)\.?\s+)?(prof|professor|dr)\.?\s+", re.I)
INITIAL_RE = re.compile(r"^([A-Z]\.?)+$")
# Common Chinese/Korean surnames: a name starting with one may be surname-first.
EAST_ASIAN = set("""chan chang chen cheng cheung chia chong chow chua chung fan fang feng goh gu guo
han he ho hu huang jiang jin kim koh kwok lam lau lee leong li liang lim lin liu lo loh low lu luo
ma ng ong pan park peng qian shen song sun tan tang teo toh wang wei wong wu xia xiao xie xu yang yao
ye yeo yu yuan zeng zhang zhao zheng zhou zhu""".split())


def split_name(raw, sheet=""):
    """Return (display name, surname, ambiguity reason or '')."""
    name = PREFIX_RE.sub("", raw.strip())
    if sheet == "NUS":  # NUS writes the surname in capitals: "TAN Mei Ling, Grace"
        caps = [t for t in re.split(r"[\s,]+", name) if len(t) > 1 and t.isupper() and "." not in t and "/" not in t]
        sur = " ".join(t.title() for t in caps)
        disp = " ".join(t.title() if t in caps else t for t in re.split(r"[\s,]+", name) if t)
        return disp, sur, "" if len(caps) == 1 else "NUS name without a single capitalised surname"
    # "AnilKumar" -> "Anil Kumar", "RSharma" -> "R Sharma"
    if " " not in name:  # only glued single tokens; keeps "McDonald"
        name = re.sub(r"(?<=[a-zé])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    if "," in name:  # "Smith, Jane A."
        last, first = [p.strip() for p in name.split(",", 1)]
        return f"{first} {last}", last.title() if last.isupper() else last, ""
    toks = name.split()
    caps = [t for t in toks if t.isupper() and len(t) > 2]
    if caps and not name.isupper() and toks[0] in caps:  # NUS style "TAN Wei Ming"
        sur = " ".join(t.title() for t in toks if t in caps)
        rest = " ".join(t for t in toks if t not in caps)
        return f"{rest} {sur}", sur, ""
    disp = " ".join(t.title() if name.isupper() else t for t in toks)
    toks = disp.split()
    if len(toks) == 1:
        return disp, toks[0], "single-word name"
    if INITIAL_RE.match(toks[-1]):  # "Lakshmi K": south-Indian style, last token is an initial
        given = [t for t in toks if not INITIAL_RE.match(t)]
        return disp, given[-1], ""  # user confirmed 2026-11-28: greet by main name
    if len(toks) >= 3 and toks[-2].lower() in PARTICLES:  # "Anna van Berg"
        return disp, " ".join(toks[-2:]), ""
    if len(toks) == 2 and toks[0].lower() in EAST_ASIAN:
        # user confirmed 2026-11-28: NTU lists surname first, US schools surname last
        return disp, toks[0] if sheet == "NTU" else toks[-1], ""
    return disp, toks[-1], ""


def load_manual():
    """User decisions kept out of the public repo (data/manual.json, git-ignored):
    hold: {email: reason} rows held until the user decides;
    surname_overrides: {raw Excel name: surname} confirmed from official pages."""
    f = DATA / "manual.json"
    m = json.loads(f.read_text()) if f.exists() else {}
    return m.get("hold", {}), m.get("surname_overrides", {})


def load_scraped_areas():
    """Areas found on official pages (data/research_areas.csv), approved by the user."""
    f = DATA / "research_areas.csv"
    if not f.exists():
        return {}
    with open(f) as fh:
        return {r["name"].upper(): r["research_area"].rstrip(".") for r in csv.DictReader(fh)
                if r["status"] == "found"}


def build(path):
    recs, seen = [], {}
    for sheet, row, name, area, email, inst in read_rows(path):
        email = email.lower().strip()
        inst = inst or DOMAIN_INSTITUTE.get(email.split("@")[-1], "")
        key = (email, name.lower())
        if email and key in seen:
            continue  # exact duplicate of the same person
        seen[key] = True
        recs.append(dict(sheet=sheet, row=row, raw_name=name, area=area, email=email, inst=inst))
    recs.sort(key=lambda r: r["sheet"] != INDIA_SHEET)  # India first, stable
    scraped = load_scraped_areas()
    hold, surname_overrides = load_manual()
    out = []
    for n, r in enumerate(recs, 1):
        if not r["area"]:
            r["area"] = scraped.get(r["raw_name"].upper(), "")
        disp, sur, amb = split_name(r["raw_name"], r["sheet"])
        sur = surname_overrides.get(r["raw_name"], sur)
        loc = LOCATIONS.get(r["inst"])
        reasons = []
        e = r["email"]
        if not e:
            reasons.append("missing email")
        elif ";" in e:
            reasons.append("two addresses in one cell")
        elif not EMAIL_RE.match(e):
            reasons.append("invalid email")
        if e in hold:
            reasons.append(hold[e])
        if not r["area"] or r["area"].lower() in NOT_AN_AREA:
            reasons.append("no research area in Excel")
        if amb:
            reasons.append("surname needs confirmation: " + amb)
        if not loc:
            reasons.append("unknown institute")
        out.append(dict(
            id=f"P{n:04d}", name=disp, surname=sur, title="Professor", email=e,
            institute=loc[0] if loc else r["inst"], city=loc[1] if loc else "",
            subdiv=loc[2] if loc else "", country=loc[3] if loc else "",
            timezone=loc[4] if loc else "", research_area=r["area"],
            notes=f"{r['sheet']} row {r['row']}", sendable=not reasons,
            reason="; ".join(reasons)))
    return out


def main(path):
    profs = build(path)
    DATA.mkdir(exist_ok=True)
    (DATA / "professors.json").write_text(json.dumps(profs, indent=1, ensure_ascii=False))
    with open(DATA / "review_people.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["id", "name", "surname", "greeting", "institute",
                               "research_area", "email", "sendable", "reason", "notes"])
        w.writeheader()
        for p in profs:
            w.writerow({k: p.get(k, "") for k in w.fieldnames} |
                       {"greeting": f"Dear Professor {p['surname']},"})
    print(f"{len(profs)} professors, {sum(p['sendable'] for p in profs)} sendable")


if __name__ == "__main__":
    main(sys.argv[1])
