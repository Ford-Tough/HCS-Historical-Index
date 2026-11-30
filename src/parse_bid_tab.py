"""Parse an HCS bid tab workbook (BuildingConnected "HCS TAB SHEETS" export) from Box text.

Input is the tab-separated text the Box connector returns for the .xlsx (cached as
cache/box/files/{file_id}.txt). Output is a dict with one entry per trade section:
cost code, trade, HCS budget, bidders with submitted totals, the HCS recommendation,
budget/bid/delta, and line items per bidder (unit, qty, unit cost, total).

Column positions come from each section's header row, so blank cells are handled
without guessing. Values that do not parse as money stay None.

Usage: python src/parse_bid_tab.py <file_id> [--json]
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "cache" / "box" / "files"
SECTION_RE = re.compile(r"^(\d{5}):?\s+(.+?)\s*$")
BASELINES = ("HCS Budget", "Quantity Takeoff", "HCS Estimate")
MONEY_RE = re.compile(r"^-?\$?-?[\d,]+(\.\d+)?$")


def money(s):
    if s is None:
        return None
    s = str(s).strip()
    if not s or not MONEY_RE.match(s.replace(" ", "")):
        return None
    neg = s.startswith("-") or "-$" in s
    v = float(re.sub(r"[^\d.]", "", s) or 0)
    return -v if neg else v


def num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse(text):
    lines = [ln.split("\t") for ln in text.splitlines()]
    meta = {}
    for cells in lines[:12]:
        c = [x.strip() for x in cells if x.strip()]
        if len(c) == 2 and c[0] in ("Project Name", "Project Lead", "Location", "Date"):
            meta[c[0]] = c[1]

    sections, cur = [], None
    for i, cells in enumerate(lines):
        stripped = [x.strip() for x in cells]
        hit = next((j for j, x in enumerate(stripped) if SECTION_RE.match(x)), None)
        base = next((b for b in BASELINES if b in stripped), None)
        if hit is not None and base:
            code, trade = SECTION_RE.match(stripped[hit]).groups()
            bcol = stripped.index(base)
            cols = [(bcol, base)] + [(j, x) for j, x in enumerate(stripped) if j > bcol and x]
            cur = {"cost_code": code, "trade": trade, "baseline": base, "format": "combined" if base == "HCS Budget" else "per-trade", "line_no": i + 1, "columns": cols, "name_col": hit,
                   "bidders": [x for _, x in cols[1:]], "submitted": {}, "items": [], "groups": [],
                   "recommendation": None, "budget_amount": None, "bid_amount": None, "delta": None,
                   "alternates": [], "scope_info": []}
            sections.append(cur)
            mode = "items"
            continue
        if cur is None:
            continue
        label = stripped[cur["name_col"]] if len(stripped) > cur["name_col"] else ""
        nonblank = [x for x in stripped if x]
        if not nonblank:
            continue
        first = nonblank[0]
        if first == "Submitted Total":
            for j, name in cur["columns"]:
                # Totals sit at the bidder column (combined format) or up to 4 cells right of it.
                vals = [money(stripped[k]) for k in range(j, min(j + 5, len(stripped)))]
                cur["submitted"][name] = next((v for v in vals if v is not None), None)
            continue
        if first == "ALTERNATES":
            mode = "alternates"
            continue
        if first == "SCOPE-SPECIFIC INFORMATION":
            mode = "scope"
            continue
        if first == "Budget Amount" and len(nonblank) > 1:
            cur["budget_amount"] = money(nonblank[1]); continue
        if first == "Bid Amount" and len(nonblank) > 1:
            cur["bid_amount"] = money(nonblank[1]); continue
        if first == "Delta" and len(nonblank) > 1:
            cur["delta"] = money(nonblank[1]); continue
        if first == "HCS Recommendation":
            rec = nonblank[1] if len(nonblank) > 1 else None
            cur["recommendation"] = None if rec in (None, "0", "COMPARISON                                  TO LOW BID") else rec
            continue
        if first in ("Subtotal", "BREAKOUTS AND UNIT COSTS", "GENERAL ACKNOWLEDGEMENTS",
                     "BREAKOUTS (Included in Subtotal Above)", "ALTERNATES (Not Included in Subtotal Above)", "HCS SIGN OFF", "HIP SIGN OFF", "DATE",
                     "% Difference") or first.startswith(("Prepared by", "Bid Package Lead", "Project Location",
                                                           "Generated Date")):
            continue
        if mode == "scope":
            cur["scope_info"].append(nonblank)
            continue
        if mode == "alternates":
            if label:
                cur["alternates"].append(nonblank)
            continue
        if not label or label == meta.get("Project Name"):
            continue
        # A line item: per bidder block, cells at offsets 0..3 from the bidder column are
        # unit, qty, unit cost, total. Group headers have only a total at offset 3.
        per = {}
        for j, name in cur["columns"]:
            blk = [stripped[k] if k < len(stripped) else "" for k in range(j, j + 4)]
            unit, qty, uc, tot = blk
            note = " ".join(x for x in blk if x and money(x) is None and num(x) is None and x != unit) or None
            if note and unit and not num(qty):
                note, unit = " ".join(x for x in blk if x and money(x) is None), None
            per[name] = {"unit": unit or None, "qty": num(qty), "unit_cost": money(uc),
                         "total": next((money(x) for x in (tot, uc, qty) if money(x) is not None and x), None),
                         "note": note}
        is_group = label.isupper() and all(v["unit"] is None and v["qty"] is None and not v["note"]
                                           for v in per.values())
        if label.startswith(("Bid Tabs are provided", "Green = ")):
            cur["disclaimer"] = label
            continue
        (cur["groups"] if is_group else cur["items"]).append({"name": label, "values": per})
    return {"meta": meta, "sections": sections}


if __name__ == "__main__":
    fid = sys.argv[1]
    data = parse((FILES / f"{fid}.txt").read_text())
    if "--json" in sys.argv:
        print(json.dumps(data, indent=1))
    else:
        print(data["meta"])
        for s in data["sections"]:
            print(f"{s['cost_code']} {s['trade']}: rec={s['recommendation']} budget={s['budget_amount']} "
                  f"bid={s['bid_amount']} delta={s['delta']} bidders={len([b for b in s['bidders']])} "
                  f"items={len(s['items'])} groups={len(s['groups'])} submitted={s['submitted']}")
