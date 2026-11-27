"""Fill missing research areas for IIM Kozhikode professors from their official profile pages.

Writes data/research_areas.csv (id, name, research_area, source_url, status) for review.
Nothing is used in an email until the user approves the file.
"""
import csv
import html
import json
import re
import time
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
BASE = "https://iimk.ac.in/faculty-profiles/"


def page_lines(url):
    req = urllib.request.Request(url, headers={"User-Agent": "cold-mailer-research/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        text = r.read().decode("utf-8", "replace")
    text = re.sub(r"<script.*?</script>|<style.*?</style>", "", text, flags=re.S)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", text))
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def research_area(lines):
    for i, ln in enumerate(lines):
        if ln.lower() == "research areas" and i + 1 < len(lines):
            return lines[i + 1]
    return ""


def main():
    profs = json.loads((DATA / "professors.json").read_text())
    todo = [p for p in profs if p["institute"] == "IIM Kozhikode" and not p["research_area"]]
    rows = []
    for p in todo:
        raw = p["notes"]  # sheet/row; slug comes from the name as IIM K writes it
        slug = re.sub(r"[^A-Za-z ]", " ", p["name"]).upper().split()
        url = BASE + "-".join(slug)
        try:
            area = research_area(page_lines(url))
            status = "found" if area else "no_area_on_page"
        except Exception as e:  # 404 or network: leave for a human
            area, status = "", f"error: {type(e).__name__}"
        rows.append(dict(id=p["id"], name=p["name"], research_area=area, source_url=url, status=status))
        print(p["id"], status)
        time.sleep(1)
    with open(DATA / "research_areas.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["id", "name", "research_area", "source_url", "status"])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
