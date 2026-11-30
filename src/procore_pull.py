"""Tier 1: pull raw Procore data for every visible company project into cache/procore/.

Endpoints below were verified one at a time on project 3433495 (401814 ACN4 - Celestica TI)
on 2026-11-30 before this bulk run. Each response is cached raw as
cache/procore/{project_id}/{endpoint}.json with request metadata, so re-parsing never
needs a re-pull. Progress is appended to ledger/procore_progress.csv; a rerun skips
endpoints already cached with status 200 unless --force is passed.

Usage: python src/procore_pull.py [--force] [--workers 4] [--only PROJECT_ID ...]
"""
import argparse
import csv
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from procore_client import COMPANY_ID, Procore, cache_read, cache_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "ledger" / "procore_progress.csv"
C = int(COMPANY_ID)

# name: (kind, path template, params template). kind "one" = single GET, "all" = paginated.
ENDPOINTS = {
    "project":                  ("one", "/rest/v1.0/projects/{P}", {"company_id": C}),
    "prime_contracts":          ("all", "/rest/v1.0/prime_contracts", {"project_id": "{P}"}),
    "prime_contract_legacy":    ("one", "/rest/v1.0/prime_contract", {"project_id": "{P}"}),
    "change_order_packages":    ("all", "/rest/v1.0/change_order_packages", {"project_id": "{P}"}),
    "potential_change_orders":  ("all", "/rest/v1.0/potential_change_orders", {"project_id": "{P}"}),
    "change_events":            ("all", "/rest/v1.0/change_events", {"project_id": "{P}"}),
    "work_order_contracts":     ("all", "/rest/v1.0/work_order_contracts", {"project_id": "{P}"}),
    "purchase_order_contracts": ("all", "/rest/v1.0/purchase_order_contracts", {"project_id": "{P}"}),
    "commitment_change_orders": ("all", "/rest/v1.0/projects/{P}/commitment_change_orders", {}),
    "budget_line_items":        ("all", "/rest/v1.0/budget_line_items", {"project_id": "{P}"}),
    "budget_views":             ("all", "/rest/v1.0/budget_views", {"project_id": "{P}"}),
    "cost_codes":               ("all", "/rest/v1.0/cost_codes", {"project_id": "{P}"}),
    "rfis":                     ("all", "/rest/v1.0/projects/{P}/rfis", {}),
}

lock = threading.Lock()


def fill(obj, pid):
    if isinstance(obj, str):
        return obj.replace("{P}", str(pid))
    if isinstance(obj, dict):
        return {k: fill(v, pid) for k, v in obj.items()}
    return obj


def ledger(row):
    with lock:
        new = not LEDGER.exists()
        with open(LEDGER, "a", newline="") as fh:
            w = csv.writer(fh)
            if new:
                w.writerow(["timestamp", "project_id", "project_number", "endpoint", "status", "records", "note"])
            w.writerow(row)


def pull_project(client, proj, force):
    pid, num = proj["id"], proj.get("project_number")
    done = 0
    for name, (kind, path, params) in ENDPOINTS.items():
        cached = cache_read(pid, name)
        if cached and cached.get("status") == 200 and not force:
            continue
        path_f, params_f = fill(path, pid), fill(params, pid)
        if kind == "one":
            status, body, _ = client.get(path_f, params_f)
        else:
            status, body = client.get_all(path_f, params_f)
        if isinstance(body, str) and body.lstrip().startswith("<"):
            body = "html error page omitted"
        n = len(body) if isinstance(body, list) else (1 if isinstance(body, dict) else 0)
        cache_write(pid, name, {
            "system": "procore", "project_id": pid, "project_number": num, "endpoint": name,
            "path": path_f, "params": params_f, "status": status,
            "retrieved_at": datetime.now(timezone.utc).isoformat(), "data": body,
        })
        ledger([datetime.now(timezone.utc).isoformat(), pid, num, name, status, n, ""])
        done += 1
    return pid, num, done


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", nargs="*", type=int)
    a = ap.parse_args()

    client = Procore()
    status, projects = client.get_all("/rest/v1.0/projects", {"company_id": C, "filters[by_status]": "All"})
    if status != 200:
        sys.exit(f"project list failed: {status}")
    cache_write("_company", "projects_v1_all", {
        "status": status, "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "path": "/rest/v1.0/projects", "params": {"company_id": C, "filters[by_status]": "All"}, "data": projects})
    cached_vendors = cache_read("_company", "vendors")
    if cached_vendors and cached_vendors.get("status") == 200 and not a.force:
        vendors = cached_vendors["data"]
    else:
        st, vendors = client.get_all("/rest/v1.0/vendors", {"company_id": C})
        cache_write("_company", "vendors", {
            "status": st, "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "path": "/rest/v1.0/vendors", "params": {"company_id": C}, "data": vendors})
    if a.only:
        projects = [p for p in projects if p["id"] in a.only]
    print(f"{len(projects)} projects, {len(vendors) if isinstance(vendors, list) else vendors} vendors", flush=True)

    # One client per worker keeps sessions independent.
    clients = [Procore() for _ in range(a.workers)]
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(pull_project, clients[i % a.workers], p, a.force) for i, p in enumerate(projects)]
        for i, f in enumerate(as_completed(futs), 1):
            try:
                pid, num, done = f.result()
                print(f"[{i}/{len(projects)}] {num} ({pid}) endpoints pulled: {done}", flush=True)
            except Exception as e:  # keep going; ledger records what finished
                print(f"[{i}/{len(projects)}] ERROR {e!r}", flush=True)
    print("api calls:", sum(c.calls for c in clients) + client.calls)


if __name__ == "__main__":
    main()
