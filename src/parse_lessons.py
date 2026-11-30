"""Parse lessons-learned documents and Done Done sign-offs from cached Box text.

Formats handled (all seen in the 2026-11-30 pilot):
  hcs_log      HCS "Lessons Learned Log" workbook: sections (PRECONSTRUCTION, CONSTRUCTION, SAFETY,
               SCHEDULING, ...) with Item #, Description, Trades Involved, Suggested Improvements.
               Free-form lines below the grid are kept as items in section "NOTES".
               A "Sub-Evaluation" tab becomes subcontractor evaluation rows.
  aar          After-action worksheet (docx): category headings with Challenge / Sustain / Improve lists.
  numbered     Plain numbered list (for example an owner-side lessons memo).
  done_done    HCS Done Done sign-off sheet: anticipated/actual completion, extension days, final billing.

Rules: text is kept verbatim. Phase, trade and buyout tags are keyword hints with confidence "low".
Job attribution comes from the "Project Number" written in each tab when present, otherwise from
the job the document was linked to in config/tier2_docs.yaml.
"""
import re
from datetime import datetime

SECTION_PHASE = {
    "PRECONSTRUCTION": "precon", "CONSTRUCTION": "construction", "SAFETY": "construction",
    "SCHEDULING": "construction", "NOTES": None,
}
AAR_PHASE = [
    (r"preconstruction|preparation", "precon"), (r"contract|client requirement", "precon"),
    (r"budget|change order", "construction"), (r"subcontractor performance", "construction"),
    (r"closeout|turnover", "closeout"), (r"rfi|submittal|procurement|schedule|site|structure|mep|quality|"
                                         r"safety|course of construction|client-specific", "construction"),
]
TRADE_HINTS = [
    ("roofing", r"\broof|tpo|skylight|roof drain"), ("plumbing", r"plumb|cleanout|sanitary|isolation valve"),
    ("electrical", r"electric|voltage|conduit|receptacle|\bpower\b|lighting|lights?\b|light fixture|data plug"),
    ("fire protection", r"sprinkler|fire protection|fire alarm|fm200|pre-action"),
    ("hvac", r"\bhvac|\brtus?\b|\bduct|\bdoas\b|exhaust fan|\bahus?\b"), ("concrete", r"concrete|slab|pour|paving"),
    ("drywall", r"drywall|ceiling|level 5"), ("doors and hardware", r"\bdoor|hardware|drip cap|threshold"),
    ("dock equipment", r"dock|leveler|track guard"), ("sitework", r"grading|utility|civil|trench|crane road|asphalt|"
                                                                r"striping|traffic control"),
    ("structural steel", r"steel|pipe support|pipe rack|bracing|joist"), ("glazing", r"glass|glazing|storefront"),
    ("general conditions", r"general conditions|trailer|generator|temporary power|temp power"),
]
BUYOUT_RE = re.compile(r"bought out|buy ?out|scope gap|not scoped|be scoped|in bid|outline spec|in the bid|"
                       r"subcontract language|exhibit a|scope of work|allowance|budget for", re.I)


def tag(text):
    t = text.lower()
    trades = [name for name, rx in TRADE_HINTS if re.search(rx, t)]
    return ("; ".join(trades) or None), int(bool(BUYOUT_RE.search(text)))


def cells(line):
    return [c.strip() for c in line.split("\t")]


def parse_hcs_log(text):
    """Returns (lessons, sub_evals). Each lesson carries the tab's own project number when written."""
    lessons, evals = [], []
    tab_job, section, mode = None, None, None
    for raw in text.splitlines():
        c = [x for x in cells(raw) if x]
        if not c:
            continue
        joined = " ".join(c)
        m = re.match(r"Project Number:\s*(\d{6})", joined)
        if m:
            tab_job = m.group(1)
            continue
        if re.match(r"^(\d{6}\s*-\s*)?Sub-Evaluation$", joined) or joined == "SUB-CONTRACTOR EVALUATION":
            mode = "eval"
            mm = re.match(r"^(\d{6})", joined)
            if mm:
                tab_job = mm.group(1)
            continue
        if joined == "LESSONS LEARNED LOG":
            mode, section = "log", None
            continue
        if mode == "eval":
            mm = re.match(r"^(\d{6})\s*-", joined)
            if len(c) == 1 and mm:
                tab_job = mm.group(1)
            if joined.startswith(("PROJECT EVALUATION", "HIP EVALUATION")):
                section = "PROJECT EVALUATION" if joined.startswith("PROJECT") else "HIP EVALUATION"
                mode = "eval_notes"
                continue
            if c[0].isdigit() and len(c) >= 2:
                evals.append({"tab_job": tab_job, "subcontractor": c[1],
                              "pros": c[2] if len(c) > 2 else None, "cons": c[3] if len(c) > 3 else None})
            continue
        if mode == "eval_notes":
            if joined.startswith("HIP EVALUATION"):
                section = "HIP EVALUATION"
                continue
            if c[0].isdigit() and len(c) >= 2:
                lessons.append({"tab_job": tab_job, "section": section, "lesson": c[1], "trades_involved": None,
                                "recommended_action": None})
            continue
        if mode != "log":
            continue
        if joined.startswith(("&", "Item #", "Project Name", "Instructions")):
            continue
        if joined.isupper() and len(c) == 1:
            section = joined
            continue
        if c[0].isdigit():
            if len(c) == 1:
                continue
            desc = c[1]
            rest = c[2:]
            action = rest[-1] if rest else None
            trades = rest[0] if len(rest) >= 2 else None
            lessons.append({"tab_job": tab_job, "section": section, "lesson": desc, "trades_involved": trades,
                            "recommended_action": action if action != desc else None})
        elif len(c) == 1 and section and len(joined) > 12:
            lessons.append({"tab_job": tab_job, "section": "NOTES", "lesson": joined, "trades_involved": None,
                            "recommended_action": None})
    return lessons, evals


def parse_aar(text):
    out, category, kind = [], None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^([A-Z][A-Za-z/&,\- ]+?):\s*(.*)$", line)
        if m and raw.startswith("\t") and not line.startswith(("Challenge", "Sustain", "Improve", "Purpose")):
            category, kind = m.group(1).strip(), None
            continue
        if re.match(r"^(Challenge|Sustain|Improve|Corrective Action|Best Practice)", line, re.I):
            kind = line.split(":")[0].strip()
            continue
        mm = re.match(r"^(\d+)\.\s+(.+)$", line)
        if category and kind and mm:
            out.append({"section": category, "kind": kind, "lesson": mm.group(2).strip()})
        elif category and kind and re.match(r"^[a-z]\.\s+", line) and out:
            out[-1]["lesson"] += " " + line
    return out


def parse_numbered(text):
    items, cur = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or re.match(r"^(Page \d|Dated|.*Lessons Learned\s*$)", line) or "Page " in line and " of " in line:
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", line)
        if m:
            cur = {"section": None, "lesson": m.group(2)}
            items.append(cur)
        elif cur:
            cur["lesson"] += " " + line
    for it in items:
        it["lesson"] = re.sub(r"\s+", " ", it["lesson"]).replace("o7", "off").strip()
    return items


def parse_date(s):
    s = (s or "").strip().replace(".", "/")
    for fmt in ("%m/%d/%y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def parse_done_done(text):
    def grab(label):
        m = re.search(label + r":?[ \t]*([^\t\n]*)", text)
        return m.group(1).strip() if m else None
    num = re.search(r"Project Number:\s*(\d{6})", text)
    ext = re.search(r"Owner Approved Extension:\s*\t*(\d+)", text)
    pm = re.search(r"Project Manager Final Sign-Off\s+_*([A-Za-z .]+?)_+\s+(\d{1,2}/\d{1,2}/\d{2,4})", text)
    pm_items = len(re.findall(r"^\t\t[A-Z]{2,3}\t\d+\t", text, re.M))
    ant, act, bill = grab("Anticipated Completion Date"), grab("Actual Completion Date"), grab("Date of Final Billing")
    return {
        "job_number": num.group(1) if num else None,
        "anticipated_completion_raw": ant or None, "anticipated_completion": parse_date(ant),
        "actual_completion_raw": act or None, "actual_completion": parse_date(act),
        "owner_approved_extension_days": int(ext.group(1)) if ext else None,
        "final_billing_raw": bill or None, "final_billing": parse_date(bill),
        "pm_items_initialed": pm_items, "pm_signed_date": parse_date(pm.group(2)) if pm else None,
    }
