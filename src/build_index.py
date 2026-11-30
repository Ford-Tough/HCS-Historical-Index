"""Merge the Box census and cached Procore pulls into SQLite and an Excel view.

Inputs:  cache/box/census_jobs.json, cache/procore/**.json
Outputs: index/hcs_project_index.sqlite, index/HCS_Project_Index.xlsx

Rules (CLAUDE.md section 8): every value carries a source_ref; nothing is guessed. Values
that only come from folder-name keywords are marked as hints with confidence "low".
Procore placeholder values of 1.0 (used on overhead and unpriced projects) are dropped.
"""
import json
import re
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
BOX = ROOT / "cache" / "box"
PC = ROOT / "cache" / "procore"
OUT = ROOT / "index"
NAVY, GOLD = "16264A", "C9A24B"

SCHEMA = """
CREATE TABLE projects (
  job_number TEXT PRIMARY KEY, job_name TEXT, name_aliases TEXT, region_code TEXT,
  location_city_state TEXT, location_source TEXT, park_code TEXT, building TEXT,
  client_entity TEXT, client_entity_source TEXT, procore_owner_type TEXT, contract_type TEXT, owner_or_tenant TEXT, project_type TEXT, project_type_confidence TEXT,
  type_keywords TEXT, delivery_role TEXT, delivery_role_confidence TEXT,
  building_sf REAL, site_acres REAL, contract_value_original REAL, contract_value_final REAL,
  contract_value_source TEXT, start_date TEXT, substantial_completion_date TEXT, duration_days INTEGER,
  date_source TEXT, architect TEXT, civil_engineer TEXT,
  procore_project_id INTEGER, procore_name TEXT, procore_active INTEGER, procore_stage TEXT,
  procore_delivery_method TEXT, procore_work_scope TEXT,
  box_folder_ids TEXT, box_root_bucket TEXT, box_folder_count INTEGER,
  template_version TEXT, closeout_layout TEXT, closeout_signal TEXT, closeout_bytes INTEGER,
  done_done_found INTEGER,
  in_box INTEGER, in_procore INTEGER, completeness_score REAL, tiers_done TEXT, flags TEXT, notes TEXT
);
CREATE TABLE trade_buyouts (
  id INTEGER PRIMARY KEY, job_number TEXT, cost_code TEXT, trade TEXT, vendor TEXT,
  commitment_type TEXT, commitment_number TEXT, status TEXT, original_value REAL, final_value REAL,
  value_per_sf REAL, scope_inclusions TEXT, scope_exclusions TEXT, source_ref TEXT
);
CREATE TABLE budget_lines (
  id INTEGER PRIMARY KEY, job_number TEXT, cost_code TEXT, cost_code_name TEXT, division TEXT,
  line_item_type TEXT, original_budget REAL, approved_changes REAL, revised_budget REAL,
  committed_costs REAL, direct_costs REAL, source_ref TEXT
);
CREATE TABLE change_orders (
  id INTEGER PRIMARY KEY, job_number TEXT, level TEXT, number TEXT, title TEXT, status TEXT,
  scope TEXT, cost_code TEXT, trade TEXT, vendor TEXT, amount REAL, procore_reason TEXT,
  cause_category TEXT, confidence TEXT, ce_series TEXT, exclude_from_change_stats INTEGER, description TEXT,
  date TEXT, source_ref TEXT
);
CREATE TABLE bid_tab_trades (
  id INTEGER PRIMARY KEY, job_number TEXT, cost_code TEXT, trade TEXT, tab_format TEXT, baseline_label TEXT,
  baseline_amount REAL, recommended_bidder TEXT, recommendation_source TEXT, recommended_bid REAL,
  low_bidder TEXT, low_bid REAL, recommended_is_low INTEGER, bidder_count INTEGER, bid_date TEXT,
  value_basis TEXT, source_ref TEXT
);
CREATE TABLE bid_tab_bids (
  id INTEGER PRIMARY KEY, job_number TEXT, cost_code TEXT, trade TEXT, bidder TEXT, submitted_total REAL,
  is_recommended INTEGER, source_ref TEXT
);
CREATE TABLE bid_tab_items (
  id INTEGER PRIMARY KEY, job_number TEXT, cost_code TEXT, trade TEXT, item TEXT, bidder TEXT, unit TEXT,
  qty REAL, unit_cost REAL, total REAL, note TEXT, source_ref TEXT
);
CREATE TABLE lessons_learned (
  id INTEGER PRIMARY KEY, job_number TEXT, trade TEXT, trade_hint TEXT, phase TEXT, category TEXT, kind TEXT,
  lesson TEXT, recommended_action TEXT, buyout_related INTEGER, author TEXT, confidence TEXT, source_ref TEXT
);
CREATE TABLE exhibit_a (
  id INTEGER PRIMARY KEY, job_number TEXT, subcontract_number TEXT, subcontractor TEXT, description TEXT,
  scope_summary TEXT, item_count INTEGER, source_ref TEXT
);
CREATE TABLE exhibit_a_items (
  id INTEGER PRIMARY KEY, job_number TEXT, subcontract_number TEXT, trade_description TEXT, section TEXT,
  kind TEXT, text TEXT, source_ref TEXT
);
CREATE TABLE sub_evaluations (
  id INTEGER PRIMARY KEY, job_number TEXT, subcontractor TEXT, pros TEXT, cons TEXT, source_ref TEXT
);
CREATE TABLE done_done (
  job_number TEXT, anticipated_completion TEXT, anticipated_completion_raw TEXT, actual_completion TEXT,
  actual_completion_raw TEXT, owner_approved_extension_days INTEGER, days_late_vs_anticipated INTEGER,
  final_billing TEXT, final_billing_raw TEXT, pm_items_initialed INTEGER, pm_signed_date TEXT, source_ref TEXT
);
CREATE TABLE sources (
  source_ref TEXT PRIMARY KEY, system TEXT, id TEXT, path_or_endpoint TEXT, retrieved_at TEXT
);
"""

# Conservative cause mapping from the Procore change reason text. Unmapped reasons stay
# "other" with low confidence; the original reason text is always kept.
CAUSE_MAP = [
    # Exact Procore reason names first, so broad patterns below do not capture them.
    (re.compile(r"^design development$", re.I), "design development (scope evolution)"),
    (re.compile(r"^backcharge$", re.I), "backcharge"),
    (re.compile(r"owner|client|tenant|landlord|scope (add|change)|enhancement", re.I), "owner change"),
    (re.compile(r"design|error|omission|drawing|architect|engineer|coordination", re.I), "design error or omission"),
    (re.compile(r"unforeseen|unknown|concealed|existing condition|site condition|soil|rock|weather", re.I),
     "unforeseen condition"),
    (re.compile(r"buyout|missed|scope gap|exclu", re.I), "missed scope or buyout gap"),
    (re.compile(r"code|ahj|city|inspector|permit|jurisdiction|fire marshal", re.I), "code or AHJ"),
    (re.compile(r"schedule|acceler|overtime|delay", re.I), "schedule or acceleration"),
    (re.compile(r"allowance", re.I), "allowance reconciliation"),
    (re.compile(r"contingency", re.I), "contingency use"),
]


def money(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f in (0.0, 1.0) and v is not None and f == 1.0 else f


def real_money(v):
    """Drop Procore's 1.0 placeholder but keep genuine zeros."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f == 1.0 else f


def load_pc(pid, name):
    f = PC / str(pid) / f"{name}.json"
    if not f.exists():
        return None, None
    d = json.loads(f.read_text())
    return d, f"procore:{pid}:{name}"


def name_of(x, *keys):
    for k in keys:
        if isinstance(x, dict) and x.get(k) not in (None, ""):
            return x[k]
    return None


RELEASE_RE = re.compile(r"scope release|full release|early release|release package|\bGMP\b|"
                        r"contract reconciliation|final reconciliation|buyout savings", re.I)


def cause_of(reason_text, title=None):
    # Contract releases and GMP reconciliations set the contract; they are not changes.
    if title and RELEASE_RE.search(title):
        return "contract release or GMP reconciliation", "medium (title)"
    if not reason_text:
        return None, None
    for rx, cat in CAUSE_MAP:
        if rx.search(reason_text):
            return cat, "medium"
    return "other", "low"


def ce_series(num):
    try:
        n = int(re.sub(r"\D", "", str(num))[:4] or -1)
    except ValueError:
        return None
    if n < 0:
        return None
    # Process Manual section 26: CE 1-499 PCOs, 500-899 sub-only SCOs, 900+ internal.
    return "1-499 owner PCO" if n < 500 else ("500-899 sub only" if n < 900 else "900+ internal")


def main():
    OUT.mkdir(exist_ok=True)
    db_path = OUT / "hcs_project_index.sqlite"
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA)
    now = datetime.now(timezone.utc).isoformat()
    sources = {}

    def src(ref, system, ident, path, retrieved):
        sources.setdefault(ref, (ref, system, str(ident), path, retrieved))
        return ref

    census = json.loads((BOX / "census_jobs.json").read_text())
    jobs = {j["job_number"]: j for j in census}

    pc_list_doc = json.loads((PC / "_company" / "projects_v1_all.json").read_text())
    pc_projects = pc_list_doc["data"] if isinstance(pc_list_doc, dict) else pc_list_doc
    pc_by_num = {}
    for p in pc_projects:
        num = str(p.get("project_number") or "").strip()
        if num:
            pc_by_num.setdefault(num, []).append(p)

    all_nums = sorted(set(jobs) | set(pc_by_num))
    rows = []
    for num in all_nums:
        j = jobs.get(num)
        pcs = pc_by_num.get(num, [])
        pc = pcs[0] if pcs else None
        flags = list(j["flags"]) if j else []
        if len(pcs) > 1:
            flags.append("multiple Procore projects share this number: " + ", ".join(str(p["id"]) for p in pcs))
        r = {k: None for k in ["job_name", "name_aliases", "region_code", "location_city_state", "location_source",
                               "park_code", "building", "client_entity", "client_entity_source",
                               "procore_owner_type", "contract_type", "owner_or_tenant", "project_type",
                               "project_type_confidence", "type_keywords", "delivery_role",
                               "delivery_role_confidence", "building_sf", "site_acres", "contract_value_original",
                               "contract_value_final", "contract_value_source", "start_date",
                               "substantial_completion_date", "duration_days", "date_source", "architect",
                               "civil_engineer", "procore_project_id", "procore_name", "procore_active",
                               "procore_stage", "procore_delivery_method", "procore_work_scope", "box_folder_ids",
                               "box_root_bucket", "box_folder_count", "template_version", "closeout_signal",
                               "completeness_score", "tiers_done", "notes"]}
        r["job_number"] = num
        r["client_entity"] = "unknown"
        tiers = []
        if j:
            tiers.append("T3")
            r.update(job_name=j["job_name"], name_aliases=" | ".join(j["name_aliases"]) or None,
                     region_code=j["region_code"], park_code=j["park_code"], building=j["building_hint"],
                     type_keywords=", ".join(j["type_keywords"]) or None,
                     box_folder_ids=", ".join(f["folder_id"] for f in j["box_folders"]),
                     box_root_bucket=" | ".join(sorted({f"{f['root']}/{f['region_label']}/{f['bucket']}"
                                                         for f in j["box_folders"]})),
                     box_folder_count=len(j["box_folders"]))
            if j["location_in_name"]:
                r["location_city_state"], r["location_source"] = j["location_in_name"], "box folder name"
            kws = [k for k in j["type_keywords"] if k not in ("expansion", "repairs")]
            if kws:
                r["project_type"] = kws[0] if len(kws) == 1 else " / ".join(kws)
                r["project_type_confidence"] = "low (folder name keyword)"
            if j["delivery_role_hint"]:
                r["delivery_role"], r["delivery_role_confidence"] = j["delivery_role_hint"], "low (folder name)"
            for f in j["box_folders"]:
                src(f"box:{f['folder_id']}", "box", f["folder_id"], f"{f['root']}/{f['region_label']}/{f['bucket']}/"
                    f"{f['raw_name']}", now)
        else:
            r["region_code"] = num[:3]
            flags.append("in Procore but no Box folder found in the census containers")

        if pc:
            pid = pc["id"]
            tiers.append("T1")
            det, ref = load_pc(pid, "project")
            d = det["data"] if det and det.get("status") == 200 else pc
            if ref:
                src(ref, "procore", pid, det["path"], det["retrieved_at"])
            else:
                ref = "procore:_company:projects_v1_all"
                src(ref, "procore", "projects", "/rest/v1.0/projects", pc_list_doc.get("retrieved_at"))
            stage = d.get("project_stage") or d.get("stage")
            r.update(procore_project_id=pid, procore_name=d.get("name"), procore_active=int(bool(d.get("active"))),
                     procore_stage=name_of(stage, "name") if isinstance(stage, dict) else stage,
                     procore_delivery_method=d.get("delivery_method"), procore_work_scope=d.get("work_scope"))
            if not r["job_name"]:
                r["job_name"] = d.get("name")
            elif j:
                words = lambda t: {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) > 2}
                box_words = set().union(*[words(n) for n in j["name_aliases"]]) if j["name_aliases"] else set()
                if box_words and not (box_words & words(d.get("name"))):
                    flags.append(f"name mismatch: Box '{j['job_name']}' vs Procore '{d.get('name')}' "
                                 "(possible reused job number)")
            # Client entity from Procore's owner type field. Mapped only on explicit name prefixes;
            # anything else keeps the raw value and stays "unknown" for the mapped field.
            ot = name_of(d.get("project_owner_type") or {}, "name") if isinstance(d.get("project_owner_type"), dict) else None
            r["procore_owner_type"] = ot
            if ot:
                if re.match(r"hillwood investment properties|\bHIP\b", ot, re.I):
                    r["client_entity"] = "HIP"
                elif re.match(r"hillwood properties", ot, re.I):
                    r["client_entity"] = "HP"
                elif re.match(r"alliance\s*texas", ot, re.I):
                    r["client_entity"] = "AllianceTexas"
                elif re.match(r"third|3rd|private|other", ot, re.I):
                    r["client_entity"] = "third party"
                r["client_entity_source"] = f"{ref} (project_owner_type)"
            bt = d.get("project_bid_type")
            r["contract_type"] = name_of(bt, "name") if isinstance(bt, dict) else None
            city, st = d.get("city"), d.get("state_code")
            if city or st:
                r["location_city_state"] = ", ".join(x for x in [city, st] if x)
                r["location_source"] = ref
            sd = d.get("actual_start_date") or d.get("start_date")
            cd = d.get("completion_date") or d.get("projected_finish_date")
            r["start_date"], r["substantial_completion_date"] = sd, cd
            if sd or cd:
                r["date_source"] = ref + " (project start/completion fields; not verified against SC letter)"
            try:
                r["duration_days"] = (date.fromisoformat(cd[:10]) - date.fromisoformat(sd[:10])).days
            except (TypeError, ValueError):
                pass
            sqft = name_of(d, "square_feet", "square_footage")
            if sqft not in (None, 0, 1):
                r["building_sf"] = float(sqft)

            pcs_doc, pref = load_pc(pid, "prime_contracts")
            if pcs_doc and pcs_doc.get("status") == 200 and isinstance(pcs_doc["data"], list) and pcs_doc["data"]:
                src(pref, "procore", pid, pcs_doc["path"], pcs_doc["retrieved_at"])
                # grand_total is the original contract value; revised includes approved PCCOs.
                orig = sum(real_money(x.get("grand_total")) or 0
                           for x in pcs_doc["data"] if (x.get("status") or "").lower() not in ("void",))
                rev = sum(real_money(x.get("revised_contract_amount")) or 0 for x in pcs_doc["data"])
                r["contract_value_original"] = orig or None
                r["contract_value_final"] = rev or None
                r["contract_value_source"] = pref
                arch = name_of(pcs_doc["data"][0].get("architect") or {}, "name")
                r["architect"] = arch
                own = name_of(pcs_doc["data"][0].get("vendor") or pcs_doc["data"][0].get("owner") or {}, "name")
                r["owner_or_tenant"] = own
            else:
                flags.append("no prime contract returned by Procore")

            # Budget lines
            bl, bref = load_pc(pid, "budget_line_items")
            if bl and bl.get("status") == 200 and isinstance(bl["data"], list):
                src(bref, "procore", pid, bl["path"], bl["retrieved_at"])
                for x in bl["data"]:
                    cc = x.get("cost_code") or {}
                    db.execute("INSERT INTO budget_lines (job_number,cost_code,cost_code_name,division,line_item_type,"
                               "original_budget,approved_changes,revised_budget,committed_costs,direct_costs,source_ref)"
                               " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                               (num, cc.get("full_code") or cc.get("code"), cc.get("name"),
                                name_of(x.get("division") or {}, "name") if isinstance(x.get("division"), dict)
                                else x.get("division"),
                                name_of(x.get("line_item_type") or {}, "name") if isinstance(x.get("line_item_type"),
                                                                                         dict) else x.get("line_item_type"),
                                real_money(x.get("original_budget_amount")), real_money(x.get("approved_budget_changes")),
                                real_money(x.get("revised_budget") or x.get("projected_budget")),
                                real_money(x.get("committed_costs")), real_money(x.get("direct_costs")),
                                f"{bref}#id={x.get('id')}"))

            # Commitments
            ncommit = 0
            for name, ctype in (("work_order_contracts", "subcontract"), ("purchase_order_contracts", "PO")):
                cdoc, cref = load_pc(pid, name)
                if cdoc and cdoc.get("status") == 200 and isinstance(cdoc["data"], list):
                    src(cref, "procore", pid, cdoc["path"], cdoc["retrieved_at"])
                    for x in cdoc["data"]:
                        ncommit += 1
                        db.execute("INSERT INTO trade_buyouts (job_number,cost_code,trade,vendor,commitment_type,"
                                   "commitment_number,status,original_value,final_value,value_per_sf,scope_inclusions,"
                                   "scope_exclusions,source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (num, None, x.get("title"), name_of(x.get("vendor") or {}, "name"), ctype,
                                    x.get("number"), x.get("status"), real_money(x.get("grand_total")),
                                    real_money(x.get("revised_contract_amount") or x.get("grand_total")), None,
                                    x.get("inclusions"), x.get("exclusions"), f"{cref}#id={x.get('id')}"))
            if ncommit == 0:
                flags.append("Procore returned no commitments (private contracts hidden from the service account)")

            # Change events and line items
            ce, ceref = load_pc(pid, "change_events")
            if ce and ce.get("status") == 200 and isinstance(ce["data"], list):
                src(ceref, "procore", pid, ce["path"], ce["retrieved_at"])
                for x in ce["data"]:
                    reason = name_of(x.get("change_order_change_reason") or {}, "change_reason", "name") \
                        if isinstance(x.get("change_order_change_reason"), dict) else x.get("change_order_change_reason")
                    cat, conf = cause_of(reason, x.get("title"))
                    lis = x.get("change_event_line_items") or []
                    amt = None
                    # Owner-side value per Procore line item; falls back to latest cost when no revenue.
                    vals = [real_money(li.get("latest_revenue_amount") or li.get("revenue_rom_amount")
                                       or li.get("latest_cost_amount")) for li in lis if not li.get("is_markup_summary")]
                    if any(v is not None for v in vals):
                        amt = sum(v for v in vals if v is not None)
                    codes = sorted({(li.get("cost_code") or {}).get("full_code") or "" for li in lis} - {""})
                    vendors = sorted({name_of(li.get("vendor") or {}, "name") or "" for li in lis} - {""})
                    db.execute("INSERT INTO change_orders (job_number,level,number,title,status,scope,cost_code,trade,"
                               "vendor,amount,procore_reason,cause_category,confidence,ce_series,description,date,"
                               "source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (num, "change event", x.get("alphanumeric_number") or x.get("number"), x.get("title"),
                                name_of(x.get("change_event_status") or {}, "name") if isinstance(
                                    x.get("change_event_status"), dict) else x.get("status"),
                                x.get("event_scope"), "; ".join(codes) or None, None, "; ".join(vendors) or None, amt,
                                reason, cat, conf, ce_series(x.get("number")), x.get("description"),
                                (x.get("created_at") or "")[:10] or None, f"{ceref}#id={x.get('id')}"))

            for name, level in (("potential_change_orders", "PCO"), ("change_order_packages", "CCO"),
                                ("commitment_change_orders", "SCO")):
                doc, ref2 = load_pc(pid, name)
                if not (doc and doc.get("status") == 200 and isinstance(doc["data"], list)):
                    continue
                src(ref2, "procore", pid, doc["path"], doc["retrieved_at"])
                for x in doc["data"]:
                    reason = x.get("change_reason")
                    if isinstance(reason, dict):
                        reason = name_of(reason, "change_reason", "name")
                    cat, conf = cause_of(reason, x.get("title"))
                    db.execute("INSERT INTO change_orders (job_number,level,number,title,status,scope,cost_code,trade,"
                               "vendor,amount,procore_reason,cause_category,confidence,ce_series,description,date,"
                               "source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (num, level, x.get("number"), x.get("title"), x.get("status"), None, None, None,
                                name_of(x.get("vendor") or {}, "name") if isinstance(x.get("vendor"), dict) else None,
                                real_money(x.get("grand_total")), reason, cat, conf, None, x.get("description"),
                                (x.get("created_at") or "")[:10] or None, f"{ref2}#id={x.get('id')}"))
        r["procore_project_id"] = r["procore_project_id"]
        r["in_box"], r["in_procore"] = int(bool(j)), int(bool(pc))
        r["tiers_done"] = ", ".join(tiers)
        r["flags"] = "; ".join(flags) or None
        scored = ["job_name", "region_code", "project_type", "location_city_state", "contract_value_original",
                  "start_date", "substantial_completion_date", "building_sf", "client_entity", "procore_project_id"]
        r["completeness_score"] = round(sum(1 for k in scored if r.get(k) not in (None, "unknown")) / len(scored), 2)
        rows.append(r)

    load_bid_tabs(db, src, now)
    # Keep contract releases and GMP reconciliations, but mark them so change statistics can filter them out.
    db.execute("UPDATE change_orders SET exclude_from_change_stats = "
               "CASE WHEN cause_category = 'contract release or GMP reconciliation' THEN 1 ELSE 0 END")
    cols = [c[1] for c in db.execute("PRAGMA table_info(projects)")]
    db.executemany(f"INSERT INTO projects ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                   [[r.get(c) for c in cols] for r in rows])
    load_tier2_docs(db, src, now)
    db.executemany("INSERT INTO sources VALUES (?,?,?,?,?)", list(sources.values()))
    # House rule: no en or em dashes in output. Source text from Procore and Box keeps them
    # in the raw cache; the index normalizes them to hyphens.
    for t in ["projects", "trade_buyouts", "bid_tab_trades", "bid_tab_bids", "bid_tab_items", "budget_lines",
              "change_orders", "lessons_learned", "sub_evaluations", "done_done", "exhibit_a", "exhibit_a_items",
              "sources"]:
        for col, ctype in [(c[1], c[2]) for c in db.execute(f"PRAGMA table_info({t})")]:
            if ctype == "TEXT":
                db.execute(f"UPDATE {t} SET {col} = replace(replace({col}, char(8211), '-'), char(8212), '-') "
                           f"WHERE {col} LIKE '%' || char(8211) || '%' OR {col} LIKE '%' || char(8212) || '%'")
    db.commit()
    write_xlsx(db)
    for t in ["projects", "trade_buyouts", "bid_tab_trades", "bid_tab_bids", "bid_tab_items", "budget_lines",
              "change_orders", "lessons_learned", "sub_evaluations", "done_done", "exhibit_a", "exhibit_a_items",
              "sources"]:
        print(t, db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])


def load_bid_tabs(db, src, now):
    """Tier 2 bid tabs listed in config/tier2_docs.yaml. Values are bid-time, not contract values."""
    import yaml
    from parse_bid_tab import parse
    cfg = yaml.safe_load((ROOT / "config" / "tier2_docs.yaml").read_text())
    for d in cfg.get("docs", []):
        if d.get("type") != "bid_tab" or d.get("status") == "no_text":
            continue
        f = ROOT / "cache" / "box" / "files" / f"{d['file_id']}.txt"
        if not f.exists():
            continue
        ref = src(f"box:file:{d['file_id']}", "box", d["file_id"], d.get("path"), now)
        data = parse(f.read_text())
        bid_date = (data["meta"].get("Date") or "").replace("Generated Date:", "").strip() or None
        for sec in data["sections"]:
            base = sec["columns"][0][1]
            bids = {k: v for k, v in sec["submitted"].items() if k != base}
            valid = {k: v for k, v in bids.items() if v}
            low = min(valid, key=valid.get) if valid else None
            rec, rsrc = sec["recommendation"], "bid tab HCS Recommendation row" if sec["recommendation"] else None
            if not rec and d.get("award_hint") and d["award_hint"] in bids:
                rec, rsrc = d["award_hint"], "subcontractor folder name (low confidence)"
            rec_full = next((b for b in bids if rec and (b == rec or b.lower().startswith(rec.lower()))), rec)
            base_amt = sec["submitted"].get(base) or sec["budget_amount"] or None
            db.execute("INSERT INTO bid_tab_trades (job_number,cost_code,trade,tab_format,baseline_label,"
                       "baseline_amount,recommended_bidder,recommendation_source,recommended_bid,low_bidder,low_bid,"
                       "recommended_is_low,bidder_count,bid_date,value_basis,source_ref) VALUES "
                       "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (d["job"], sec["cost_code"], sec["trade"], sec["format"], base, base_amt or None, rec_full, rsrc,
                        (bids.get(rec_full) or None) if rec_full in bids else (sec["bid_amount"] or None), low,
                        valid.get(low), (int(rec_full == low) if rec_full and low else None), len(valid), bid_date,
                        "bid-time value from bid tab; not a contract value", f"{ref}#{sec['cost_code']}"))
            for b, v in bids.items():
                db.execute("INSERT INTO bid_tab_bids (job_number,cost_code,trade,bidder,submitted_total,is_recommended,"
                           "source_ref) VALUES (?,?,?,?,?,?,?)",
                           (d["job"], sec["cost_code"], sec["trade"], b, v or None, int(b == rec_full),
                            f"{ref}#{sec['cost_code']}"))
            for it in sec["items"]:
                for b, v in it["values"].items():
                    if v["total"] is None and v["qty"] is None and not v.get("note"):
                        continue
                    db.execute("INSERT INTO bid_tab_items (job_number,cost_code,trade,item,bidder,unit,qty,unit_cost,"
                               "total,note,source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                               (d["job"], sec["cost_code"], sec["trade"], it["name"], b, v["unit"], v["qty"],
                                v["unit_cost"], v["total"], v.get("note"), f"{ref}#{sec['cost_code']}"))


def load_tier2_docs(db, src, now):
    """Lessons, sub evaluations, Done Done sign-offs and closeout signals (Tier 2 pilot)."""
    import yaml
    from datetime import date as _date
    from parse_lessons import AAR_PHASE, SECTION_PHASE, parse_aar, parse_done_done, parse_hcs_log, parse_numbered, tag
    cfg = yaml.safe_load((ROOT / "config" / "tier2_docs.yaml").read_text())
    files = ROOT / "cache" / "box" / "files"

    def add_lesson(job, l, author, ref):
        trade_hint, buyout = tag(" ".join(x for x in [l.get("lesson"), l.get("recommended_action")] if x))
        sec = l.get("section")
        phase = SECTION_PHASE.get(sec) if sec in SECTION_PHASE else next(
            (ph for rx, ph in AAR_PHASE if sec and re.search(rx, sec, re.I)), None)
        db.execute("INSERT INTO lessons_learned (job_number,trade,trade_hint,phase,category,kind,lesson,"
                   "recommended_action,buyout_related,author,confidence,source_ref) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (job, l.get("trades_involved"), trade_hint, phase, sec, l.get("kind"), l["lesson"],
                    l.get("recommended_action"), buyout, author,
                    "phase from section heading; trade_hint and buyout_related are keyword hints (low)", ref))

    for d in cfg.get("docs", []):
        f = files / f"{d['file_id']}.txt"
        if not f.exists() or d.get("status") == "no_text" or d["type"] == "bid_tab":
            continue
        text = f.read_text()
        ref = src(f"box:file:{d['file_id']}", "box", d["file_id"], d.get("path"), now)
        if d["type"] == "lessons_hcs_log":
            lessons, evals = parse_hcs_log(text)
            for l in lessons:
                add_lesson(l.get("tab_job") or d["job"], l, d.get("author"), ref)
            for e in evals:
                db.execute("INSERT INTO sub_evaluations (job_number,subcontractor,pros,cons,source_ref) VALUES (?,?,?,?,?)",
                           (e.get("tab_job") or d["job"], e["subcontractor"], e.get("pros"), e.get("cons"), ref))
        elif d["type"] == "lessons_aar":
            for l in parse_aar(text):
                add_lesson(d["job"], l, d.get("author"), ref)
        elif d["type"] == "lessons_numbered":
            for l in parse_numbered(text):
                add_lesson(d["job"], l, d.get("author"), ref)
        elif d["type"] == "lessons_narrative":
            db.execute("INSERT INTO lessons_learned (job_number,category,lesson,author,confidence,source_ref) "
                       "VALUES (?,?,?,?,?,?)", (d["job"], "narrative summary", "Narrative document; not itemized. See source.",
                                                d.get("author"), "document-level pointer", ref))
        elif d["type"] == "exhibit_a":
            from parse_exhibit_a import parse as parse_exa
            x = parse_exa(text)
            job = x["job_number"] or d["job"]
            db.execute("INSERT INTO exhibit_a (job_number,subcontract_number,subcontractor,description,scope_summary,"
                       "item_count,source_ref) VALUES (?,?,?,?,?,?,?)",
                       (job, x["subcontract_number"], x["subcontractor"], x["description"], x["scope_summary"],
                        len(x["items"]), ref))
            for it in x["items"]:
                db.execute("INSERT INTO exhibit_a_items (job_number,subcontract_number,trade_description,section,kind,"
                           "text,source_ref) VALUES (?,?,?,?,?,?,?)",
                           (job, x["subcontract_number"], x["description"], it["section"], it["kind"], it["text"], ref))
        elif d["type"] == "done_done":
            r = parse_done_done(text)
            late = None
            if r["anticipated_completion"] and r["actual_completion"]:
                late = (_date.fromisoformat(r["actual_completion"]) - _date.fromisoformat(r["anticipated_completion"])).days
            job = r["job_number"] or d["job"]
            db.execute("INSERT INTO done_done VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (job, r["anticipated_completion"], r["anticipated_completion_raw"], r["actual_completion"],
                        r["actual_completion_raw"], r["owner_approved_extension_days"], late, r["final_billing"],
                        r["final_billing_raw"], r["pm_items_initialed"], r["pm_signed_date"], ref))
            if r["actual_completion"]:
                db.execute("UPDATE projects SET substantial_completion_date=?, date_source=? WHERE job_number=?",
                           (r["actual_completion"], f"{ref} (Done Done actual completion)", job))
            db.execute("UPDATE projects SET done_done_found=1 WHERE job_number=?", (job,))

    co = ROOT / "cache" / "box" / "tier2_closeout.json"
    if co.exists():
        for r in json.loads(co.read_text()):
            db.execute("UPDATE projects SET template_version=?, closeout_layout=?, closeout_signal=?, closeout_bytes=?, "
                       "done_done_found=COALESCE(done_done_found, ?), tiers_done=tiers_done || ', T2 pilot' "
                       "WHERE job_number=?",
                       (r["top_layout"], r["closeout_layout"], r["closeout_signal"], r["closeout_bytes"],
                        1 if r["done_done_files"] else None, r["job_number"]))
            if r["closeout_folder_id"]:
                src(f"box:{r['closeout_folder_id']}", "box", r["closeout_folder_id"], "3. CLOSE OUT folder", now)


README_ROWS = [
    ("What this is", "Phase A historical project index for HCS. One row per job number in the projects tab, "
                     "built from Box folder names (Tier 3) and Procore records (Tier 1)."),
    ("Built", None),
    ("Source of truth", "index/hcs_project_index.sqlite. This workbook is a generated view; edit the source, "
                        "not this file. Procore budget lines are in the companion file "
                        "HCS_Project_Index_Budget_Lines.xlsx."),
    ("source_ref format", "box:{folder_id} for a Box folder; procore:{project_id}:{endpoint}#id={record_id} for a "
                          "Procore record. The Sources tab maps each ref to its path or endpoint."),
    ("Confidence", "Values from folder-name keywords are marked low confidence. Cause categories are mapped "
                   "conservatively from the Procore change reason text; the original reason is kept."),
    ("Placeholders", "Procore uses 1.0 as a placeholder value on overhead and unpriced projects. Those are "
                     "dropped and left blank."),
    ("Known gaps", "Procore returns only non-private commitments to the service account (2 of all commitments, "
                   "both on 405013). Private subcontracts and POs are hidden until the account gets Admin on "
                   "Commitments or is added to each private list. "
                   "Only 72 Procore projects are visible, mostly current jobs. client_entity is unknown until "
                   "documents are read. Closeout signal and template version need per-job Box listings (Tier 2)."),
    ("Tier 2 pilot", "20 pilot jobs (config/pilot.yaml) carry folder template, closeout signal and Done Done flags. "
                     "Bid tab values are bid-time numbers, not contract values. Lessons-learned phase comes from the "
                     "document's section heading; trade_hint and buyout_related are keyword hints with low confidence."),
    ("Sensitive tabs", "sub_evaluations names subcontractors with pros and cons, and exhibit_a_items includes unit and "
                       "labor rates. Project Bonus Worksheets are deliberately not ingested."),
    ("Sensitivity", "Contains subcontractor and owner pricing. Keep in restricted locations only. Never share "
                    "with subcontractors."),
]


def write_xlsx(db):
    wb = Workbook()
    ws = wb.active
    ws.title = "README"
    ws["A1"] = "HCS Historical Project Index"
    ws["A1"].font = Font(name="Helvetica", size=18, bold=True, color=NAVY)
    ws.row_dimensions[2].height = 4
    for c in ("A2", "B2"):
        ws[c].fill = PatternFill("solid", fgColor=GOLD)
    for i, (k, v) in enumerate(README_ROWS, start=4):
        if v is None:
            v = datetime.now().strftime("%Y-%m-%d %H:%M")
        ws.cell(i, 1, k).font = Font(name="Helvetica", bold=True, color=NAVY)
        c = ws.cell(i, 2, v)
        c.font = Font(name="Helvetica")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 110
    for t in ["projects", "trade_buyouts", "bid_tab_trades", "bid_tab_bids", "change_orders", "lessons_learned",
              "sub_evaluations", "done_done", "exhibit_a", "sources"]:
        add_sheet(wb, db, t)
    wb.save(OUT / "HCS_Project_Index.xlsx")
    # Budget lines go in a companion workbook so each file stays under the 1 MB OneDrive
    # connector upload limit.
    wb2 = Workbook()
    wb2.remove(wb2.active)
    add_sheet(wb2, db, "budget_lines")
    wb2.save(OUT / "HCS_Project_Index_Budget_Lines.xlsx")
    wb3 = Workbook()
    wb3.remove(wb3.active)
    add_sheet(wb3, db, "bid_tab_items")
    add_sheet(wb3, db, "exhibit_a_items")
    wb3.save(OUT / "HCS_Project_Index_Bid_Tab_Items.xlsx")


def add_sheet(wb, db, t):
    cur = db.execute(f"SELECT * FROM {t}")
    names = [d[0] for d in cur.description]
    s = wb.create_sheet(t)
    s.append(names)
    for cell in s[1]:
        cell.font = Font(name="Helvetica", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
    for row in cur:
        s.append(list(row))
    s.freeze_panes = "A2"
    s.auto_filter.ref = s.dimensions
    for i, n in enumerate(names, 1):
        s.column_dimensions[get_column_letter(i)].width = min(45, max(10, len(n) + 2))


if __name__ == "__main__":
    main()
