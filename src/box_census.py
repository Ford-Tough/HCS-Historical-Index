"""Tier 3 census: parse cached Box container listings into one row per job.

Reads cache/box/listings/*.json (written by harvest_box_listings.py) for the containers
in config/containers.yaml. Writes:
  cache/box/census_folders.json   every child folder with its parse result
  cache/box/census_jobs.json      one record per job number, deduped, all folder IDs kept
  cache/box/census_review.csv     folders that are not jobs or could not be parsed

Values come only from folder names. Nothing here is inferred from documents.
"""
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LIST_DIR = ROOT / "cache" / "box" / "listings"
OUT_DIR = ROOT / "cache" / "box"

JOB_RE = re.compile(r"^\s*(\d{6})(?:\.(\d+))?(?:-(\d{6}))?\s*[-_]?\s*(.*)$")
EMAIL_RE = re.compile(r"\s*\(([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)\)\s*")
DUP_COPY_RE = re.compile(r"\s*\(\d+\)\s*$")

# Delivery role patterns. Order matters: first match wins.
ROLE_PATTERNS = [
    ("owners rep", re.compile(r"owners?\s*'?\s*rep", re.I)),
    ("program mgmt", re.compile(r"program\s*mgmt|program\s*management", re.I)),
    ("precon only", re.compile(r"\bpre\s*-?\s*con(struction)?\b|\bprecon\b", re.I)),
    ("CM", re.compile(r"(^|[\s-])CM\b|construction\s+management", re.I)),
    ("ROM", re.compile(r"\bROM\b")),
    ("consulting", re.compile(r"\bconsulting\b", re.I)),
]

# Type keywords from CLAUDE.md section 5, mapped to schema project_type values.
TYPE_PATTERNS = [
    ("make ready", re.compile(r"make\s*-?\s*ready|\bMR\b", re.I)),
    ("mass grading", re.compile(r"mass\s+grading|earthwork|clearing", re.I)),
    ("demo", re.compile(r"\bdemo(lition)?\b", re.I)),
    ("traffic signal", re.compile(r"traffic\s+signal", re.I)),
    ("infrastructure", re.compile(r"infrastructure|offsite|off-site|\bHOP\b|road\s+(ext|improvements)|"
                                  r"utility\s+extensions?|storm\s+drain|drainage|streets|service\s+road|ramp\b", re.I)),
    ("sitework", re.compile(r"sitework|site\s+work|site\s+development|pad\s+prep|drop\s+lots|"
                            r"common(\s+area)?\b|shared\s+access|paving", re.I)),
    ("parking", re.compile(r"parking", re.I)),
    ("hangar", re.compile(r"hang[ae]r|\bMRO\b|\bFBO\b", re.I)),
    ("BTS", re.compile(r"\bBTS\b|build[\s-]to[\s-]suit", re.I)),
    ("spec TI", re.compile(r"spec\s+(office\s+)?T\.?I\b|spec\s+office", re.I)),
    ("TI", re.compile(r"\bT\.?\s?I\.?\b|tenant\s+improvements?|finish\s+out|build-?back|buildout", re.I)),
    ("shell", re.compile(r"\bshell\b|\bspec\b(?!\s+T\.?I)", re.I)),
    ("remodel", re.compile(r"remodel|renovation|refurb|retrofit|\bmods?\b|relo(cation|cal)?\b", re.I)),
    ("expansion", re.compile(r"expansion|\bexp\b", re.I)),
    ("repairs", re.compile(r"repairs?\b", re.I)),
]

# Park and building codes (CLAUDE.md section 5). Longest first so AGW wins over AG.
PARK_CODES = ["SCCII", "NSBBP", "WHBC", "HWC", "AGW", "ACN", "ACE", "ACC", "CTC", "DTC", "LTC",
              "GSW", "GWS", "ABP", "ATC", "HCX", "TC83N", "TC83", "TC44", "TP", "WP", "AG", "HC", "LC", "LP",
              "NP", "SG", "TC"]
PARK_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(PARK_CODES) + r")\s*-?\s*(\d{1,3}[A-Z]?)?(?![A-Za-z])")

# Explicit physical locations written into folder names. Only exact matches are recorded.
LOCATION_RE = re.compile(
    r"\b(Jacksonville,?\s*FL|Phoenix,?\s*AZ|New Haven,?\s*CT|Northlake,?\s*TX|Raleigh|Milwaukee|"
    r"Charleston|West Deptford|Detroit|DET\s?6)\b", re.I)

NON_JOB_HINTS = re.compile(
    r"new project|recordings|sandbox|waivers|community service|regional call|monthly meetings|"
    r"subcontractor license|tools|resources|material release|hcs dallas|outside dallas|archive alliance|"
    r"mbci|alliance office|executed owner|safety week|st8s|template|master folders|training project|"
    r"lp final|operations", re.I)


def load_containers():
    cfg = yaml.safe_load((ROOT / "config" / "containers.yaml").read_text())
    return cfg


def load_listing(folder_id):
    entries = []
    for f in sorted(LIST_DIR.glob(f"{folder_id}_o*.json")):
        entries.extend(json.loads(f.read_text())["result"]["entries"])
    seen, out = set(), []
    for e in entries:
        if e["id"] not in seen:
            seen.add(e["id"])
            out.append(e)
    return out


def classify(name):
    """Return parse dict for one folder name."""
    raw = name
    flags = []
    m_email = EMAIL_RE.search(name)
    if m_email:
        flags.append(f"personal copy ({m_email.group(1)})")
        name = EMAIL_RE.sub(" ", name).strip()
    if DUP_COPY_RE.search(name):
        flags.append("duplicate copy suffix")
        name = DUP_COPY_RE.sub("", name).strip()

    m = JOB_RE.match(name)
    if not m:
        kind = "non_job" if NON_JOB_HINTS.search(name) else "unparsed"
        return {"raw_name": raw, "kind": kind, "flags": flags}

    num, sub, combined_with, rest = m.groups()
    rest = rest.strip(" -_")
    rec = {"raw_name": raw, "job_number": num, "job_name": rest or None, "flags": flags}
    if combined_with:
        rec["flags"].append(f"combined folder with {combined_with}")
        rec["combined_with"] = combined_with
    if num.startswith("40999"):
        rec["kind"] = "misc_bucket"
        rec["misc_sub"] = sub
        return rec
    if sub:
        rec["flags"].append(f"sub-number .{sub}")
    if not rest:
        rec["kind"] = "bare_number"
    elif re.search(r"project\s*mates", rest, re.I):
        rec["kind"] = "projectmates_archive"
    elif re.search(r"do not use", rest, re.I):
        rec["kind"] = "do_not_use"
    else:
        rec["kind"] = "job"
    rec["region_code"] = num[:3] if num[:3] in {"401", "403", "404", "405", "562"} else (
        "562" if num.startswith("560") else num[:3])
    if num.startswith("560"):
        rec["flags"].append("pre-562 CA numbering (5608xx/5609xx)")

    text = rest or ""
    roles = [r for r, rx in ROLE_PATTERNS if rx.search(text)]
    rec["delivery_role_hint"] = roles[0] if roles else None
    rec["type_keywords"] = [t for t, rx in TYPE_PATTERNS if rx.search(text)]
    pm = PARK_RE.search(text)
    rec["park_code"] = pm.group(1).upper() if pm else None
    rec["building_hint"] = pm.group(2) if pm and pm.group(2) else None
    lm = LOCATION_RE.search(text)
    rec["location_in_name"] = lm.group(1) if lm else None
    return rec


def main():
    cfg = load_containers()
    nested = set(cfg["nested_container_ids"])
    deny = [re.compile(p, re.I) for p in cfg["deny_name_patterns"]]
    folders = []
    for c in cfg["containers"]:
        entries = load_listing(c["folder_id"])
        if not entries and not list(LIST_DIR.glob(f"{c['folder_id']}_o*.json")):
            print(f"WARNING: no cached listing for container {c['folder_id']}")
        for e in entries:
            if any(d.search(e["name"]) for d in deny):
                continue
            base = {"folder_id": e["id"], "item_type": e["type"], "container_id": c["folder_id"],
                    "root": c["root"], "region_label": c["region_label"], "bucket": c["bucket"]}
            if e["type"] != "folder":
                folders.append({**base, "raw_name": e["name"], "kind": "loose_file", "flags": []})
                continue
            if e["id"] in nested:
                continue
            folders.append({**base, **classify(e["name"])})

    # Region mismatch flag: job prefix vs container region label.
    for f in folders:
        if f.get("region_code") and not f["region_label"].startswith(f["region_code"]):
            f["flags"].append(f"filed under {f['region_label']} but numbered {f['region_code']}")

    jobs = defaultdict(lambda: {"folders": []})
    for f in folders:
        if f["kind"] in {"job", "bare_number", "projectmates_archive", "do_not_use"}:
            jobs[f["job_number"]]["folders"].append(f)

    job_records = []
    for num, j in sorted(jobs.items()):
        fl = j["folders"]
        named = [f for f in fl if f["kind"] == "job"]
        primary = None
        if named:
            # Prefer PROJECTS over ARCHIVED (newer copy), then nested buckets, then longest name.
            primary = sorted(named, key=lambda f: (f["root"] != "PROJECTS", f["bucket"] == "top",
                                                   -len(f["job_name"] or "")))[0]
        names = sorted({f["job_name"] for f in named if f["job_name"]})
        kw = sorted({k for f in named for k in f.get("type_keywords", [])})
        roles = sorted({f["delivery_role_hint"] for f in named if f.get("delivery_role_hint")})
        parks = sorted({f["park_code"] for f in named if f.get("park_code")})
        locs = sorted({f["location_in_name"] for f in named if f.get("location_in_name")})
        flags = sorted({x for f in fl for x in f["flags"]})
        if len(names) > 1:
            flags.append("multiple names for one job number: " + " | ".join(names))
        if not named:
            flags.append("no fully named folder; only " + ", ".join(sorted({f["kind"] for f in fl})))
        job_records.append({
            "job_number": num,
            "job_name": primary["job_name"] if primary else None,
            "name_aliases": names,
            "region_code": fl[0]["region_code"],
            "location_in_name": locs[0] if len(locs) == 1 else (" | ".join(locs) or None),
            "park_code": parks[0] if len(parks) == 1 else (" | ".join(parks) or None),
            "building_hint": primary.get("building_hint") if primary else None,
            "type_keywords": kw,
            "delivery_role_hint": roles[0] if len(roles) == 1 else (" | ".join(roles) or None),
            "box_folders": [{"folder_id": f["folder_id"], "root": f["root"], "region_label": f["region_label"],
                             "bucket": f["bucket"], "kind": f["kind"], "raw_name": f["raw_name"]} for f in fl],
            "flags": flags,
        })

    (OUT_DIR / "census_folders.json").write_text(json.dumps(folders, indent=1))
    (OUT_DIR / "census_jobs.json").write_text(json.dumps(job_records, indent=1))
    with open(OUT_DIR / "census_review.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["kind", "raw_name", "folder_id", "root", "region_label", "bucket", "flags"])
        for f in folders:
            if f["kind"] in {"non_job", "unparsed", "misc_bucket", "loose_file", "do_not_use"} or (
                    f["kind"] == "job" and any("filed under" in x or "personal copy" in x for x in f["flags"])):
                w.writerow([f["kind"], f["raw_name"], f["folder_id"], f["root"], f["region_label"],
                            f["bucket"], "; ".join(f["flags"])])

    kinds = Counter(f["kind"] for f in folders)
    print("folders by kind:", dict(kinds))
    print("unique jobs:", len(job_records))
    print("jobs by region:", dict(Counter(j["region_code"] for j in job_records)))
    print("jobs with >1 folder:", sum(1 for j in job_records if len(j["box_folders"]) > 1))


if __name__ == "__main__":
    main()
