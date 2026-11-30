"""Tier 2 folder signals per job: template version, closeout signal, and key closeout files.

Works only from cached Box listings and folder details (cache/box/listings, cache/box/folder_details),
so it never calls Box itself. For each job folder whose top-level listing is cached:
  top_layout        "HCS 3-folder" (1. PRECONSTRUCTION / 2. CONSTRUCTION / 3. CLOSE OUT),
                    "NE 2024 numbered" (01. / 02. / 03.), or "other"
  closeout_layout   which closeout structure the 3. CLOSE OUT folder uses
  closeout_bytes    total size of 3. CLOSE OUT from Box folder details
  closeout_signal   template_only (< 25 MB), light (25 to 100 MB), substantive (> 100 MB)
  done_done_files   files whose names contain "done done" (Process Manual section 29 sign-off)
  lessons_files     files whose names contain "lesson"
The thresholds come from the 2026-11-30 pilot: untouched template closeouts measured 5.8 to 10 MB.

Writes cache/box/tier2_closeout.json and appends to ledger/tier2_progress.csv.
"""
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LIST = ROOT / "cache" / "box" / "listings"
DET = ROOT / "cache" / "box" / "folder_details"
OUT = ROOT / "cache" / "box" / "tier2_closeout.json"
LEDGER = ROOT / "ledger" / "tier2_progress.csv"
TEMPLATE_MAX, LIGHT_MAX = 25_000_000, 100_000_000


def entries(fid):
    out = []
    for f in sorted(LIST.glob(f"{fid}_o*.json")):
        out.extend(json.loads(f.read_text())["result"]["entries"])
    return out


def size_of(fid):
    f = DET / f"{fid}.json"
    return json.loads(f.read_text())["result"].get("size") if f.exists() else None


def closeout_layout(names):
    n = " | ".join(names).lower()
    if "04 done done" in n:
        return "HCS 01-07 standard"
    if "00. project directory" in n:
        return "NE 2024 numbered"
    if "hip closeout folders" in n or "hcs closeout folders" in n:
        return "HIP/HCS split folders"
    if "02 - hcs gc warranty" in n:
        return "CA 01-07 variant"
    if "00 - project directory" in n:
        return "numbered 00-09 variant"
    return "legacy freeform"


def main():
    pilot = yaml.safe_load((ROOT / "config" / "pilot.yaml").read_text())["jobs"]
    results = []
    for p in pilot:
        top = entries(p["folder_id"])
        if not top:
            continue
        names = [e["name"] for e in top if e["type"] == "folder"]
        if any(re.match(r"^0\d\.\s", n) for n in names):
            top_layout = "NE 2024 numbered"
        elif any(re.match(r"^1\.\s*PRECON", n, re.I) for n in names):
            top_layout = "HCS 3-folder"
        else:
            top_layout = "other"
        co = next((e for e in top if e["type"] == "folder" and re.search(r"CLOSE\s*OUT", e["name"], re.I)), None)
        co_entries = entries(co["id"]) if co else []
        co_bytes = size_of(co["id"]) if co else None
        signal = None
        if co_bytes is not None:
            signal = "template_only" if co_bytes < TEMPLATE_MAX else ("light" if co_bytes < LIGHT_MAX else "substantive")
        files = [e for e in top + co_entries if e["type"] == "file"]
        done = [{"file_id": e["id"], "name": e["name"]} for e in files if re.search(r"done[\s-]*done", e["name"], re.I)]
        # Sign-offs found by a cached '"done done"' search scoped to this job folder.
        for sf in (ROOT / "cache" / "box" / "searches").glob(f"{p['folder_id']}_*.json"):
            sd = json.loads(sf.read_text())
            if "done done" not in sd["input"].get("query", "").lower():
                continue
            for e in sd["result"].get("entries", []):
                if e.get("type") == "file" and re.search(r"done[\s-]*done.*sign", e["name"], re.I) and \
                        not any(x["file_id"] == e["id"] for x in done):
                    done.append({"file_id": e["id"], "name": e["name"], "found_by": "search"})
        lessons = [{"file_id": e["id"], "name": e["name"]} for e in files if re.search(r"lesson", e["name"], re.I)]
        lesson_folders = [{"folder_id": e["id"], "name": e["name"]} for e in co_entries
                          if e["type"] == "folder" and re.search(r"lesson", e["name"], re.I)]
        results.append({
            "job_number": p["job"], "job_folder_id": p["folder_id"], "top_layout": top_layout,
            "closeout_folder_id": co["id"] if co else None,
            "closeout_layout": closeout_layout([e["name"] for e in co_entries]) if co_entries else None,
            "closeout_bytes": co_bytes, "closeout_signal": signal,
            "done_done_files": done, "lessons_files": lessons, "lessons_folders": lesson_folders,
        })
    # Drop template copies and sign-offs that name a different job number.
    for r in results:
        keep = []
        for d in r["done_done_files"]:
            nums = set(re.findall(r"\b(\d{6})\b", d["name"]))
            if re.search(r"master|template|revised 092016", d["name"], re.I):
                continue
            if nums and r["job_number"] not in nums:
                r.setdefault("related_job_done_done", []).append(d)
                continue
            keep.append(d)
        r["done_done_files"] = keep
    OUT.write_text(json.dumps(results, indent=1))
    new = not LEDGER.exists()
    with open(LEDGER, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["timestamp", "job_number", "step", "status", "note"])
        ts = datetime.now(timezone.utc).isoformat()
        for r in results:
            w.writerow([ts, r["job_number"], "closeout_signals", "done" if r["closeout_signal"] else "partial",
                        f"{r['closeout_layout']}; {r['closeout_signal']}"])
    for r in results:
        print(r["job_number"], r["top_layout"], "|", r["closeout_layout"], "|", r["closeout_signal"],
              f"{(r['closeout_bytes'] or 0) / 1e6:,.0f} MB", "| done:", len(r["done_done_files"]),
              "| lessons:", len(r["lessons_files"]) + len(r["lessons_folders"]))


if __name__ == "__main__":
    main()
