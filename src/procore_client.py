"""Read-only Procore REST client: token handling, pagination, rate limits, raw caching.

Credentials: this cloud environment injects the client credentials at the network proxy
for login.procore.com, so the placeholders below are replaced in flight. On a laptop, set
PROCORE_CLIENT_ID and PROCORE_CLIENT_SECRET in .env (gitignored). The secret is never
printed or logged.

Only GET requests are issued against api.procore.com. This project is read-only.
"""
import json
import os
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "cache" / "procore"
LOGIN = "https://login.procore.com/oauth/token"
API = "https://api.procore.com"
COMPANY_ID = os.environ.get("PROCORE_COMPANY_ID", "9593")


def _load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


class Procore:
    def __init__(self):
        _load_env()
        self.s = requests.Session()
        self.token, self.expires = None, 0
        self.calls = 0

    def _auth(self):
        if self.token and time.time() < self.expires - 120:
            return
        r = requests.post(LOGIN, data={
            "grant_type": "client_credentials",
            "client_id": os.environ.get("PROCORE_CLIENT_ID", "proxy-injected"),
            "client_secret": os.environ.get("PROCORE_CLIENT_SECRET", "proxy-injected"),
        }, timeout=60)
        r.raise_for_status()
        d = r.json()
        self.token, self.expires = d["access_token"], time.time() + int(d.get("expires_in", 3600))
        self.s.headers.update({"Authorization": f"Bearer {self.token}", "Procore-Company-Id": COMPANY_ID})

    def get(self, path, params=None, tries=6):
        """Single GET. Returns (status, json_or_text, headers). Retries 429 and 5xx."""
        url = path if path.startswith("http") else API + path
        for attempt in range(tries):
            self._auth()
            try:
                r = self.s.get(url, params=params, timeout=120)
            except requests.RequestException:
                time.sleep(2 ** attempt)
                continue
            self.calls += 1
            if r.status_code == 401 and attempt == 0:
                self.token = None
                continue
            if r.status_code == 429 or r.status_code >= 500:
                wait = r.headers.get("Retry-After")
                reset = r.headers.get("X-Rate-Limit-Reset")
                if wait:
                    delay = float(wait)
                elif reset and r.status_code == 429:
                    delay = max(1.0, float(reset) - time.time())
                else:
                    delay = 2 ** attempt
                time.sleep(min(delay, 120))
                continue
            rem = r.headers.get("X-Rate-Limit-Remaining")
            if rem is not None and rem.isdigit() and int(rem) < 50:
                time.sleep(5)
            try:
                body = r.json()
            except ValueError:
                body = r.text
            return r.status_code, body, r.headers
        return 599, "retries exhausted", {}

    def get_all(self, path, params=None, per_page=100, max_pages=500):
        """Paginated GET for list endpoints. Returns (status, list)."""
        params = dict(params or {})
        out, page = [], 1
        while page <= max_pages:
            params.update({"page": page, "per_page": per_page})
            status, body, headers = self.get(path, params)
            if status != 200:
                return status, (out if out else body)
            if isinstance(body, dict):
                # Some endpoints wrap results.
                body = body.get("data", body)
            if not isinstance(body, list):
                return status, body
            out.extend(body)
            total = headers.get("Total")
            if len(body) < per_page or (total and total.isdigit() and len(out) >= int(total)):
                break
            page += 1
        return 200, out


def cache_write(project_id, name, payload):
    d = CACHE / str(project_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps(payload, indent=1, default=str))


def cache_read(project_id, name):
    f = CACHE / str(project_id) / f"{name}.json"
    return json.loads(f.read_text()) if f.exists() else None
