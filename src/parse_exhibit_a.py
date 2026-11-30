"""Parse HCS subcontract Exhibit A (Scope of Work) documents from cached Box text.

Built on the "Exhibit A 2025" layout seen on 405013 and 401814 (pilot 2026-11-30):
header fields, "Scope Clarifications:" with headed, numbered sections, "Scope Exclusions:",
"Add/Alternates", optional rate tables, then a sheet list that is skipped.

Each item is kept verbatim with its section heading and a kind:
  inclusion   numbered item under a trade-specific heading
  general     numbered item under GENERAL or Change Orders & Pay Applications (boilerplate)
  exclusion   numbered item under Scope Exclusions
  alternate   line under Add/Alternates
  rate        line under Mobilization Costs, Labor Rates or Equipment Rates
Older .doc and scanned PDF Exhibit A files have no text in Box and are not handled here.
"""
import re

HEADER_FIELDS = {"HCS Project Number": "job_number", "Project Name": "project_name",
                 "Subcontract Number": "subcontract_number", "Subcontractor": "subcontractor"}
GENERAL_RE = re.compile(r"^(general|change orders? & pay applications?)\b", re.I)
RATE_RE = re.compile(r"(mobilization costs|labor rates|equipment rates)", re.I)
NOISE_RE = re.compile(r"^(Exhibit A \d{4}\s+Initials|Page \d+ of \d+|EXHIBIT A$|Scope of Work$)", re.I)


def parse(text):
    lines = [ln.strip() for ln in text.splitlines()]
    doc = {"job_number": None, "project_name": None, "subcontract_number": None, "subcontractor": None,
           "description": None, "scope_summary": None, "items": []}
    for i, ln in enumerate(lines):
        for label, key in HEADER_FIELDS.items():
            m = re.match(rf"^{label}:\s*(.*)$", ln)
            if m and not doc[key]:
                doc[key] = m.group(1).strip() or None
        if ln.startswith("Subcontract Description") and not doc["description"]:
            nxt = next((x for x in lines[i + 1:i + 4] if x), None)
            doc["description"] = nxt
        if ln.startswith("Scope of Work:") and not doc["scope_summary"]:
            buf = []
            for x in lines[i + 1:i + 8]:
                if x.startswith("Scope Clarifications"):
                    break
                if x:
                    buf.append(x)
            doc["scope_summary"] = " ".join(buf) or None

    mode, section, cur = None, None, None
    for ln in lines:
        if not ln or NOISE_RE.match(ln):
            continue
        if ln.startswith("Scope Clarifications"):
            mode, section = "clar", None
            continue
        if ln.startswith("Scope Exclusions"):
            mode, section = "excl", "Scope Exclusions"
            continue
        if ln.startswith("Add/Alternates"):
            mode, section = "alt", "Add/Alternates"
            continue
        if ln.startswith(("Drawings and Specifications", "Schedule", "Encroachment Agreements")):
            mode = None if ln.startswith("Drawings") else "clar"
            if ln.startswith(("Schedule", "Encroachment")):
                section = ln.rstrip(":")
            continue
        if mode is None:
            continue
        m = re.match(r"^(\d+)\.?\s+(.+)$", ln)
        if mode in ("clar", "excl") and m:
            if mode == "excl":
                kind = "exclusion"
            elif section and RATE_RE.search(section):
                kind = "rate"
            elif section is None or GENERAL_RE.match(section):
                kind = "general"
            else:
                kind = "inclusion"
            cur = {"section": section, "kind": kind, "text": m.group(2).strip()}
            doc["items"].append(cur)
            continue
        if mode == "alt":
            cur = {"section": section, "kind": "alternate", "text": ln}
            doc["items"].append(cur)
            continue
        is_heading = (len(ln) < 80 and ln[0].isupper() and not ln.endswith(".") and
                      (ln.isupper() or ln.endswith(":") or ln.endswith(";")) and not re.match(r"^[a-z]\)", ln))
        if mode == "clar" and is_heading:
            section, cur = ln.rstrip(":;").strip(), None
            continue
        if cur is not None:
            cur["text"] += " " + ln
    for it in doc["items"]:
        it["text"] = re.sub(r"\s+", " ", it["text"]).strip()
    return doc


if __name__ == "__main__":
    import sys
    from collections import Counter
    from pathlib import Path
    d = parse((Path(__file__).resolve().parents[1] / "cache/box/files" / f"{sys.argv[1]}.txt").read_text())
    print({k: v for k, v in d.items() if k != "items"})
    print(Counter((i["kind"], i["section"]) for i in d["items"]))
