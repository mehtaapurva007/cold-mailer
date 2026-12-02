"""Build one draft per sendable professor (FRIEND_PROMPT section 4).

    python -m src.drafts            # writes drafts/drafts.json (git-ignored), prints checks
    python -m src.drafts --samples  # also prints 5 varied samples
"""
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NAME = "Apurva Mehta"
SIGNATURE = [NAME, "B.Tech. in Chemical Engineering", "Indian Institute of Technology Bombay",
             json.loads((ROOT / "data/manual.json").read_text())["signature_email"]]

# Hand-shortened areas for cells that are sentences rather than topic lists.
AREA_OVERRIDES = {
    "specializes in consumer ethnographies": ("consumer ethnographies", None),
    "Advertised reference price": ("pricing and consumer purchase intentions",
                                   "advertised reference prices as anchors of expected price"),
    "Response categories in likert": ("survey measurement",
                                      "Likert-scale response categories and measurement invariance"),
    "Dark side of technology": ("the dark side of technology",
                                "cyberloafing, cyberbullying and technostress"),
}

# Projects: (key, bold phrase, sentence) taken straight from the resume.
P_QUANT = ("my **Quant Project** (Summer 2026), I analysed **algorithmic trading strategies**, "
           "backtesting frameworks and risk models, using **statistical time-series analysis** "
           "to assess market volatility")
P_EQUITY = ("in a **Science Project** at IIT Bombay, I developed **mathematical models for pricing "
            "equities** and studied the role of **stochastic calculus and PDEs** in asset pricing")
P_DS = ("in my **AI & Data Science** coursework (CL205), I coded **ordinary least squares from "
        "scratch** (R² = 0.693), built a **logistic regression classifier with 90.7% accuracy**, "
        "and applied **PCA and k-means** clustering")
P_THERMAL = ("I am investigating **waste heat recovery from AI data centers**, applying "
             "**thermodynamics and fluid mechanics** to assess recovery efficiency")
P_ROBOT = ("I fabricated a **pick-and-place robotic arm** with **custom servo control** and "
           "microcontroller-driven actuation")

RULES = [  # (regex on the area, projects, skills phrase)
    (r"financ|quant", [P_QUANT, P_EQUITY], "quantitative modelling and statistical analysis skills"),
    (r"artificial|computational intelligence|text analytics|data science|informatics",
     [P_DS], "data analysis and machine learning skills"),
    (r"decision sciences|multi-criteria", [P_DS], "statistical modelling and data analysis skills"),
    (r"energy|power", [P_THERMAL], "thermodynamics and heat-transfer knowledge"),
    (r"robotic", [P_ROBOT], "hands-on robotics experience"),
]


def bold_md_to_html(s):
    s = html.escape(s)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)


def plain(s):
    return s.replace("**", "")


def split_area(raw):
    raw = (raw or "").strip().rstrip(".")
    for k, v in AREA_OVERRIDES.items():
        if raw.startswith(k) or k in raw[:80]:
            return v
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) == 1:
        return parts[0], None
    # remove the generic tag NTU adds to everyone if something more specific exists
    spec = [p for p in parts if p != "Artificial and Augmented Intelligence"] or parts
    main = spec[0] if len(spec) == 1 else f"{spec[0]} and {spec[1]}"
    aspect = spec[2] if len(spec) > 2 else None
    return main, aspect


def area_phrase(a):
    if a.lower() == "quant":
        return "quantitative finance"
    # keep proper-noun style tags, lowercase plain fields ("Finance" -> "finance")
    if a.isupper() or "&" in a or a.startswith("the "):
        return a
    words = a.split()
    return " ".join(w if w.isupper() else w[0].lower() + w[1:] if w[0].isupper() and not
                    w[1:2].isupper() else w for w in words)


def subject(area):
    area = "Quantitative Finance" if area.lower() == "quant" else area.split(" and ")[0] \
        if len(area.split()) > 8 else area
    words = area.split()[:8]
    while len("Interest in Research on " + " ".join(words)) > 78:
        words.pop()
    return "Interest in Research on " + " ".join(words)


def pick(raw):
    projs, skills = [], None
    for rx, ps, sk in RULES:
        if re.search(rx, raw, re.I):
            for p in ps:
                if p not in projs:
                    projs.append(p)
            skills = skills or sk
    return projs[:2], skills


def draft(p):
    raw = p["research_area"]
    main, aspect = split_area(raw)
    a = area_phrase(main)
    projs, skills = pick(raw)
    intro = (f"I am an undergraduate in Chemical Engineering at the Indian Institute of Technology "
             f"Bombay, and I am writing to express my interest in your research. I am particularly "
             f"interested in your work on {a}")
    intro += f", particularly {area_phrase(aspect)}." if aspect else "."
    paras = [f"Dear Professor {p['surname']},", intro]
    if projs:
        first = "i" + projs[0][1:] if projs[0].startswith("my ") else projs[0]
        first = "in " + projs[0] if projs[0].startswith("my ") else projs[0]
        rest = [x[0].upper() + x[1:] for x in projs[1:]]
        sent = "My project experience relates to this: " + first + "."
        if rest:
            sent += " " + " ".join(r + "." for r in rest)
        paras.append(sent)
        paras.append(f"I would like to build on this background in your research on {a}.")
    paras += [
        "I am keen to learn and willing to pick up any new skills your projects "
        "require. I would be grateful for the opportunity to contribute to ongoing research "
        "under your guidance.",
        "My resume is attached for your review. Thank you for your time and consideration.",
        f"Sincerely,\n{NAME}",
    ]
    sig = "\n".join(SIGNATURE)
    text = "\n\n".join(plain(x) for x in paras) + "\n\n--\n" + sig + "\n"
    htm = "".join(f"<p>{bold_md_to_html(x).replace(chr(10), '<br>')}</p>" for x in paras)
    htm += "<p>--<br>" + "<br>".join(html.escape(x) for x in SIGNATURE) + "</p>"
    return {"subject": subject(main if len(main.split()) <= 6 else main.split(" and ")[0]), "text": text, "html": htm,
            "matched": bool(projs)}


def checks(profs, drafts):
    errs, seen = [], {}
    for p in profs:
        d = drafts[p["id"]]
        if re.search(r"<[a-z ]+>", d["text"]) or "None" in d["text"]:
            errs.append((p["id"], "placeholder"))
        if not p["surname"] or f"Professor {p['surname']}," not in d["text"]:
            errs.append((p["id"], "surname"))
        if not p["research_area"]:
            errs.append((p["id"], "empty area"))
        if len(d["subject"]) > 78:
            errs.append((p["id"], "subject too long"))
        e = p["email"].lower()
        if e in seen:
            errs.append((p["id"], f"duplicate address with {seen[e]}"))
        seen[e] = p["id"]
    return errs


def main():
    profs = [p for p in json.loads((ROOT / "data/professors.json").read_text()) if p["sendable"]]
    drafts = {p["id"]: draft(p) for p in profs}
    out = ROOT / "drafts"
    out.mkdir(exist_ok=True)
    (out / "drafts.json").write_text(json.dumps(drafts, indent=1, ensure_ascii=False))
    errs = checks(profs, drafts)
    m = sum(d["matched"] for d in drafts.values())
    print(f"{len(drafts)} drafts, {m} with a projects paragraph, {len(drafts)-m} without")
    print("quality check problems:", errs or "none")
    if "--samples" in sys.argv:
        want = ["Finance", "Quant", "Artificial and Augmented Intelligence", "Economics",
                "Marketing", "Machines & Systems"]
        shown = set()
        for w in want:
            p = next(p for p in profs if p["research_area"].startswith(w))
            if p["id"] in shown:
                continue
            shown.add(p["id"])
            d = drafts[p["id"]]
            print("=" * 70, f"\n{p['id']}  ({p['institute']})\nSubject: {d['subject']}\n\n{d['text']}")


if __name__ == "__main__":
    main()
