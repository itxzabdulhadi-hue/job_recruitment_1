#!/usr/bin/env python3
"""Diagnose why a job search returns no results.

Checks, in the order that actually matters:
  1. Is the database initialised and are there candidates?
  2. Is at least one provider ENABLED?
  3. Do enabled providers have credentials where required?
  4. Can this machine reach the provider hosts at all (network/firewall/DNS)?
  5. Run a real search and explain the outcome.

    python3 doctor.py
    python3 doctor.py USR-000001
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from run import load_env  # noqa: E402

load_env()

from backend.db import get_conn, init_db  # noqa: E402
from backend.crypto import decrypt_text  # noqa: E402
from backend.providers import REGISTRY  # noqa: E402
from backend.providers.base import http_get  # noqa: E402

REQUIRED_FIELDS = {
    "adzuna": ["app_id", "app_key"],
    "jooble": ["api_key"],
    "jsearch": ["api_key"],
    "careerjet": [],
    "remotive": [],
    "greenhouse": [],
    "lever": [],
    "skillzdunya": ["api_key"],
}
PUBLIC = {"careerjet", "remotive", "greenhouse", "lever"}

TICK, CROSS, WARN = "  [ok]  ", "  [!!]  ", "  [??]  "


def main():
    init_db()
    candidate_id = sys.argv[1] if len(sys.argv) > 1 else None
    problems = []

    print("\n=== 1. Database ===")
    conn = get_conn()
    try:
        n_cand = conn.execute("SELECT COUNT(*) c FROM candidates").fetchone()["c"]
        print(f"{TICK}{n_cand} candidate(s) in {os.environ.get('DATABASE_URL', 'data/app.db')}")
        if n_cand == 0:
            problems.append("No candidates exist. Create one in the CRM (or run: python3 seed.py).")
            print(f"{CROSS}no candidates — run 'python3 seed.py' or create one in the CRM")

        print("\n=== 2. Providers enabled ===")
        rows = [dict(r) for r in conn.execute("SELECT * FROM provider_configs ORDER BY provider")]
        enabled = [r for r in rows if r["enabled"]]
        if not rows:
            problems.append("Provider table is empty — database not initialised properly.")
        for r in rows:
            state = "ENABLED " if r["enabled"] else "disabled"
            print(f"  {r['provider']:13} {state}  status={r['status']:13}"
                  f" last_error={(r['last_error'] or '-')[:60]}")
        if not enabled:
            problems.append(
                "No providers are ENABLED, so any search must return zero jobs. "
                "Go to Settings -> API Integrations, click Configure, then Enable.")
            print(f"{CROSS}NOTHING IS ENABLED — this alone guarantees zero results")
        else:
            print(f"{TICK}{len(enabled)} provider(s) enabled: {', '.join(r['provider'] for r in enabled)}")

        print("\n=== 3. Credentials for enabled providers ===")
        for r in enabled:
            try:
                creds = json.loads(decrypt_text(r["credentials_enc"]) or "{}")
            except Exception:
                creds = {}
            need = REQUIRED_FIELDS.get(r["provider"], [])
            missing = [f for f in need if not creds.get(f)]
            if r["provider"] == "skillzdunya":
                try:
                    cfg = json.loads(r["config_json"] or "{}")
                except Exception:
                    cfg = {}
                if not cfg.get("base_url"):
                    missing.append("config.base_url")
            if missing:
                if r["provider"] in PUBLIC:
                    print(f"{WARN}{r['provider']}: optional fields not set ({', '.join(missing)}) — public API may still work")
                else:
                    print(f"{CROSS}{r['provider']}: missing {', '.join(missing)}")
                    problems.append(f"{r['provider']} is enabled but has no credentials ({', '.join(missing)}).")
            else:
                print(f"{TICK}{r['provider']}: credentials present")
    finally:
        conn.close()

    print("\n=== 4. Network reachability of provider hosts ===")
    hosts = {
        "adzuna": "https://api.adzuna.com/v1/api/jobs",
        "jooble": "https://jooble.org",
        "jsearch": "https://jsearch.p.rapidapi.com/search",
        "careerjet": "https://public.api.careerjet.com/search",
        "remotive": "https://remotive.com/api/remote-jobs",
        "greenhouse": "https://boards-api.greenhouse.io/v1/boards/stripe/jobs",
        "lever": "https://api.lever.co/v0/postings/netflix?mode=json",
    }
    unreachable = []
    for name, url in hosts.items():
        status, body = http_get(url)
        if status == 0:
            print(f"{CROSS}{name:11} UNREACHABLE — {body[:80]}")
            unreachable.append(name)
        elif status in (200, 401, 403, 404, 422):
            print(f"{TICK}{name:11} reachable (HTTP {status})")
        else:
            print(f"{WARN}{name:11} HTTP {status} — {body[:60]}")
    if unreachable and len(unreachable) == len(hosts):
        problems.append(
            "This machine cannot reach ANY job provider host (no outbound internet, or a "
            "firewall/proxy blocks it). Searches will always return zero jobs here. "
            "Run the app on a machine with normal internet access.")
        print(f"{CROSS}no provider host is reachable from this machine")

    print("\n=== 5. Live search ===")
    if candidate_id:
        from backend import agent
        res = agent.run_search(candidate_id, {"id": None, "role": "admin"}, force=True)
        if not res.get("ok"):
            print(f"{CROSS}{res.get('error')}")
            problems.append(res.get("error", ""))
        else:
            c = res["counts"]
            print(f"  queried: {res.get('providers_used')}")
            print(f"  retrieved={c['retrieved']} verified={c['verified']} "
                  f"uncertain={c['uncertain']} expired={c['expired']}")
            for k, v in (res.get("provider_errors") or {}).items():
                print(f"  {CROSS}{k}: {v[:100]}")
            if c["retrieved"] == 0:
                problems.append("Search ran but returned 0 listings — see the provider errors above.")
    else:
        print("  (skipped — pass a candidate ID: python3 doctor.py USR-000001)")

    print("\n=== Summary ===")
    if problems:
        for i, p in enumerate(dict.fromkeys(problems), 1):
            print(f"  {i}. {p}")
        sys.exit(1)
    print("  No blocking problems found.")


import json  # noqa: E402  (imported late so the script stays readable)

if __name__ == "__main__":
    main()
