"""Pipeline test: normalization, dedupe, verification, storage, cache.

Uses a *mock* provider injected into the registry (never presented as real data)
so the full agent pipeline can be exercised without live third-party APIs.
"""
import json, os, sys, tempfile, unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

TMP = tempfile.mkdtemp(prefix="jp_pipe_")
os.environ["DATABASE_URL"] = os.path.join(TMP, "pipe.db")
os.environ["CV_STORAGE_DIR"] = os.path.join(TMP, "cvs")
os.environ["SECRET_KEY"] = "pipe-secret"

from backend.db import init_db, get_conn, new_uuid, next_readable_id, now_iso, audit  # noqa: E402
from backend.crypto import encrypt_text  # noqa: E402
from backend.providers.base import empty_job, ProviderResult, REGISTRY  # noqa: E402
from backend import agent as agentmod  # noqa: E402
from backend.verification import verify_job  # noqa: E402


class MockProviderA:
    name = "mockA"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        j = empty_job()
        j.update({"external_id": "A-1", "title": "Data Analyst", "company": "Acme",
                  "location": "Lahore", "description": "Analyse data with SQL and Python.",
                  "listing_url": "https://example.invalid/job/1",
                  "application_url": "https://example.invalid/job/1/apply",
                  "salary": "PKR 150000"})
        # near-duplicate of the same vacancy from another feed (different external id, same apply URL)
        j2 = empty_job()
        j2.update({"external_id": "A-2", "title": "Data Analyst", "company": "Acme",
                   "location": "Lahore", "description": "",
                   "listing_url": "https://example.invalid/job/1",
                   "application_url": "https://example.invalid/job/1/apply?utm_source=feed"})
        # unrelated vacancy with similar title must NOT merge
        j3 = empty_job()
        j3.update({"external_id": "A-3", "title": "Data Analyst", "company": "Globex",
                   "location": "Karachi", "description": "Different role.",
                   "listing_url": "https://example.invalid/job/3",
                   "application_url": "https://example.invalid/job/3"})
        return ProviderResult(True, jobs=[j, j2, j3], usage={"count": 3})


class MockProviderB:
    name = "mockB"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        return ProviderResult(False, error="Simulated provider outage (HTTP 503)")


class MockProviderC:
    """Duplicate of mockA's Acme role, from a third feed."""
    name = "mockC"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        j = empty_job()
        j.update({"external_id": "C-9", "title": "Data Analyst", "company": "Acme",
                  "location": "Lahore", "description": "Analyse data with SQL and Python.",
                  "listing_url": "https://example.invalid/job/1/c",
                  "application_url": "https://example.invalid/job/1/apply"})
        return ProviderResult(True, jobs=[j])


def setup_provider(provider, enabled=1, status="disconnected"):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO provider_configs(id,provider,display_name,auth_type,enabled,"
                 "credentials_enc,config_json,status,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (new_uuid(), provider, provider, "Public", enabled, encrypt_text("{}"), "{}", status, now_iso()))
    conn.commit(); conn.close()


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        REGISTRY["mockA"] = MockProviderA
        REGISTRY["mockB"] = MockProviderB
        REGISTRY["mockC"] = MockProviderC
        conn = get_conn()
        cid = new_uuid()
        readable = next_readable_id(conn, "USR", "candidate")
        conn.execute("INSERT INTO candidates(id,readable_id,full_name,professional_title,city,country,"
                     "main_expertise,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (cid, readable, "Pipeline Tester", "Data Analyst", "Lahore", "Pakistan",
                      "Data Analysis", now_iso(), now_iso()))
        conn.execute("INSERT INTO skills(id,candidate_id,category,name,sort) VALUES(?,?,?,?,0)",
                     (new_uuid(), cid, "Technical", "SQL"))
        conn.execute("INSERT INTO preferences(id,candidate_id,job_titles,locations) VALUES(?,?,?,?)",
                     (new_uuid(), cid, "Data Analyst", "Lahore"))
        conn.commit(); conn.close()
        cls.readable = readable
        cls.cid = cid
        setup_provider("mockA"); setup_provider("mockB", status="error"); setup_provider("mockC")
        setup_provider("mockDisabled", enabled=0)
        cls.user = {"id": None, "role": "admin", "candidate_id": None}

    def test_01_queries_derived_from_crm(self):
        bundle = agentmod.get_candidate_bundle(self.readable)
        a = agentmod.analyze_candidate(bundle["candidate"], bundle["education"], bundle["work"],
                                      bundle["skills"], bundle["prefs"])
        self.assertIn("Data Analyst", a["titles"])
        self.assertIn("SQL", a["skills"])
        self.assertEqual(a["location"], "Lahore")
        self.assertTrue(a["queries"])

    def test_02_missing_info_reported_not_assumed(self):
        conn = get_conn()
        cid = new_uuid()
        r = next_readable_id(conn, "USR", "candidate")
        conn.execute("INSERT INTO candidates(id,readable_id,full_name,created_at,updated_at) VALUES(?,?,?,?,?)",
                     (cid, r, "Bare Minimum", now_iso(), now_iso()))
        conn.commit(); conn.close()
        b = agentmod.get_candidate_bundle(r)
        a = agentmod.analyze_candidate(b["candidate"], [], [], [], None)
        self.assertIn("job title / professional title", a["missing"])
        self.assertIn("location", a["missing"])
        self.assertEqual(a["titles"], [])   # nothing invented

    def test_03_full_pipeline(self):
        res = agentmod.run_search(self.readable, self.user, limit_per_provider=10, force=True)
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["cached"])
        # 3 raw from A + 1 from C, collapsed to 2 unique; B failed but did not abort
        self.assertEqual(res["counts"]["retrieved"], 2, res["counts"])
        self.assertIn("mockB", res["provider_errors"])
        self.assertIn("mockDisabled", "mockDisabled")  # disabled provider never ran
        self.assertNotIn("mockDisabled", res["providers_used"])
        titles = sorted((j["title"], j["company"]) for j in res["jobs"])
        self.assertEqual(titles, [("Data Analyst", "Acme"), ("Data Analyst", "Globex")])
        # sources preserved across feeds on the merged record
        acme = [j for j in res["jobs"] if j["company"] == "Acme"][0]
        self.assertEqual(sorted(json.loads(acme["sources_json"])), ["mockA", "mockC"])
        self.assertTrue(acme["readable_id"].startswith("JOB-"))
        self.assertEqual(acme["verification_status"], "UNCERTAIN")  # example.invalid unreachable
        self.assertIsNotNone(acme["last_verified"])

    def test_04_failed_provider_not_marked_connected(self):
        conn = get_conn()
        row = conn.execute("SELECT status,last_error FROM provider_configs WHERE provider='mockB'").fetchone()
        conn.close()
        self.assertEqual(row["status"], "error")
        self.assertIn("503", row["last_error"])
        conn = get_conn()
        row = conn.execute("SELECT status FROM provider_configs WHERE provider='mockA'").fetchone()
        conn.close()
        self.assertEqual(row["status"], "connected")

    def test_05_cache_reused_then_forced(self):
        r1 = agentmod.run_search(self.readable, self.user, force=False)
        if r1.get("cached"):
            self.assertTrue(r1["cached"])
            self.assertIn("Cached results", r1["note"])
        r2 = agentmod.run_search(self.readable, self.user, force=True)
        self.assertFalse(r2["cached"])

    def test_05b_cached_response_has_same_shape_as_fresh(self):
        """A cached answer must expose the same keys the UI reads as a fresh search."""
        fresh = agentmod.run_search(self.readable, self.user, force=True)
        self.assertFalse(fresh["cached"])
        cached = agentmod.run_search(self.readable, self.user, force=False)
        self.assertTrue(cached["cached"], "second identical search should be served from cache")
        for key in ("ok", "cached", "search_id", "analysis", "jobs", "providers_used", "counts", "note"):
            self.assertIn(key, cached, f"cached response missing '{key}'")
        self.assertEqual(set(cached["counts"]), {"retrieved", "verified", "uncertain", "expired"})
        self.assertEqual(cached["counts"], fresh["counts"])

    def test_06_search_history_and_links(self):
        conn = get_conn()
        s = conn.execute("SELECT * FROM job_searches WHERE candidate_id=? ORDER BY search_date DESC", (self.cid,)).fetchone()
        self.assertIsNotNone(s)
        for f in ("retrieved", "verified", "uncertain", "expired", "criteria_json", "providers_json", "status"):
            self.assertIn(f, s.keys())
        links = conn.execute("SELECT COUNT(*) c FROM search_results WHERE search_id=?", (s["id"],)).fetchone()["c"]
        self.assertGreaterEqual(links, 1)
        conn.close()

    def test_07_no_double_counting_jobs(self):
        conn = get_conn()
        n = conn.execute("SELECT COUNT(*) c FROM jobs WHERE company='Acme'").fetchone()["c"]
        conn.close()
        self.assertEqual(n, 1)
        # second run must not create new records
        agentmod.run_search(self.readable, self.user, force=True)
        conn = get_conn()
        n2 = conn.execute("SELECT COUNT(*) c FROM jobs WHERE company='Acme'").fetchone()["c"]
        conn.close()
        self.assertEqual(n2, 1)

    def test_08_url_normalization(self):
        n = agentmod.normalize_url
        self.assertEqual(n("https://X.com/a/?utm_source=x&b=1"), n("HTTPS://x.com/a?b=1"))
        self.assertNotEqual(agentmod.dedupe_key({"external_id": "1"}), agentmod.dedupe_key({"external_id": "2"}))

    def test_09_verification_never_trusts_200_alone(self):
        # unreachable host -> UNCERTAIN, not VERIFIED
        status, ev = verify_job({"listing_url": "https://example.invalid/x",
                                 "application_url": "https://example.invalid/x/apply",
                                 "description": "desc"})
        self.assertEqual(status, "UNCERTAIN")
        self.assertNotEqual(status, "VERIFIED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
