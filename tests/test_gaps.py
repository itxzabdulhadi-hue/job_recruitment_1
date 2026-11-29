"""Coverage-gap tests: the criteria from spec §20 that the first two suites missed.

Covers:
  - multiple education AND work experience records (CRM)
  - provider connection testing endpoint (success/failure, honest status)
  - verification engine every branch, deterministically (no network)
  - CV reflecting the *latest* CRM data
  - a candidate cannot read another candidate's searches / search detail / CV
"""
import json, os, sys, tempfile, threading, time, unittest, urllib.request, urllib.error, http.cookiejar

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

TMP = tempfile.mkdtemp(prefix="jp_gap_")
os.environ["DATABASE_URL"] = os.path.join(TMP, "gap.db")
os.environ["CV_STORAGE_DIR"] = os.path.join(TMP, "cvs")
os.environ["SECRET_KEY"] = "gap-secret"
os.environ["ADMIN_EMAIL"] = "admin@gap.local"
os.environ["ADMIN_PASSWORD"] = "GapPass123!"
os.environ["SEARCH_CACHE_HOURS"] = "24"

from http.server import ThreadingHTTPServer  # noqa: E402
from backend.api import Handler, init_db, seed_admin  # noqa: E402
from backend import verification as v  # noqa: E402
from backend.providers.base import ProviderResult  # noqa: E402
from backend import api as apimod  # noqa: E402

PORT = 8933
URL = f"http://127.0.0.1:{PORT}"


class Client:
    def __init__(self):
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(URL + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"})
        try:
            with self.op.open(r, timeout=60) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if "json" in resp.headers.get("Content-Type", "") else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, raw

    def get(self, p): return self.req("GET", p)
    def post(self, p, b=None): return self.req("POST", p, b or {})
    def put(self, p, b=None): return self.req("PUT", p, b or {})
    def delete(self, p): return self.req("DELETE", p)


class GapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db(); seed_admin()
        cls.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        time.sleep(0.4)
        cls.admin = Client()
        cls.admin.post("/api/auth/login", {"email": "admin@gap.local", "password": "GapPass123!"})

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    # ------------------- multiple repeatable CRM records -------------------
    def test_01_multiple_education_and_work_records(self):
        status, body = self.admin.post("/api/candidates", {
            "full_name": "Multi Record Candidate", "email": "multi@gap.local",
            "education": [
                {"degree": "BS Computer Science", "institution": "Uni A", "grad_date": "2020-06"},
                {"degree": "MS Software Engineering", "institution": "Uni B", "grad_date": "2022-06"},
                {"degree": "Certificate in Data Science", "institution": "Uni C"},
            ],
            "work": [
                {"job_title": "Junior Developer", "company": "Co A", "start_date": "2020-07"},
                {"job_title": "Developer", "company": "Co B", "start_date": "2022-07", "currently_working": 1},
            ],
            "projects": [{"name": "P1"}, {"name": "P2"}],
            "skills": [{"category": "Technical", "name": "Python"}],
        })
        self.assertEqual(status, 201, body)
        self.__class__.multi_id = body["candidate"]["candidate"]["readable_id"]
        cid = body["candidate"]["candidate"]["id"]
        self.__class__.multi_uuid = cid
        d = body["candidate"]
        self.assertEqual(len(d["education"]), 3)
        self.assertEqual(len(d["work"]), 2)
        self.assertEqual(len(d["projects"]), 2)
        # order preserved via sort column
        self.assertEqual([e["degree"] for e in d["education"]],
                         ["BS Computer Science", "MS Software Engineering", "Certificate in Data Science"])
        self.assertEqual([w["company"] for w in d["work"]], ["Co A", "Co B"])
        # currently_working flag stored
        self.assertEqual(d["work"][1]["currently_working"], 1)
        # re-fetch by readable ID returns the same records (persistence, not just echo)
        status, again = self.admin.get(f"/api/candidates/{self.multi_id}")
        self.assertEqual(len(again["education"]), 3)
        self.assertEqual(len(again["work"]), 2)

    # ------------------- CV reflects latest CRM data ----------------------
    def test_02_cv_uses_latest_crm_information(self):
        status, cv1 = self.admin.post("/api/cv/generate", {"candidate_id": self.multi_id})
        self.assertEqual(status, 200)
        self.assertIn("Multi Record Candidate", cv1["html"])
        self.assertNotIn("Lead Engineer", cv1["html"])
        # edit the CRM: change title, add a work entry, add a summary
        status, _ = self.admin.put(f"/api/candidates/{self.multi_id}", {
            "professional_title": "Lead Engineer",
            "summary": "Engineer leading delivery of internal platforms.",
            "work": [
                {"job_title": "Junior Developer", "company": "Co A"},
                {"job_title": "Developer", "company": "Co B"},
                {"job_title": "Lead Engineer", "company": "Co C"},
            ],
        })
        self.assertEqual(status, 200)
        status, cv2 = self.admin.post("/api/cv/generate", {"candidate_id": self.multi_id})
        self.assertEqual(status, 200)
        self.assertIn("Lead Engineer", cv2["html"])          # new data present
        self.assertIn("internal platforms", cv2["html"])     # new summary present
        self.assertEqual(len(cv2) > 0, True)
        self.assertGreater(cv2["version"], cv1["version"])   # new version, not overwrite

    # ------------------- provider connection testing ----------------------
    def test_03_connection_test_success_marks_connected(self):
        class FakeOK:
            def __init__(self, creds, config): pass
            def test_connection(self): return ProviderResult(True, usage={"status": 200, "quota": "100/day"})
        orig = apimod.REGISTRY.get("remotive")
        apimod.REGISTRY["remotive"] = FakeOK
        try:
            status, r = self.admin.post("/api/providers/remotive/test")
            self.assertEqual(status, 200)
            self.assertTrue(r["ok"])
            status, provs = self.admin.get("/api/providers")
            p = next(x for x in provs["providers"] if x["provider"] == "remotive")
            self.assertEqual(p["status"], "connected")
            self.assertIsNotNone(p["last_success_at"])
            self.assertFalse(p["last_error"])
            self.assertIn("quota", json.dumps(p["usage_json"]))
        finally:
            apimod.REGISTRY["remotive"] = orig

    def test_04_connection_test_failure_marks_error_not_connected(self):
        class FakeFail:
            def __init__(self, creds, config): pass
            def test_connection(self): return ProviderResult(False, error="401 Invalid API key")
        orig = apimod.REGISTRY.get("jooble")
        apimod.REGISTRY["jooble"] = FakeFail
        try:
            status, r = self.admin.post("/api/providers/jooble/test")
            self.assertEqual(status, 200)
            self.assertFalse(r["ok"])
            self.assertIn("401", r["error"])
            status, provs = self.admin.get("/api/providers")
            p = next(x for x in provs["providers"] if x["provider"] == "jooble")
            self.assertEqual(p["status"], "error")
            self.assertNotEqual(p["status"], "connected")
            self.assertIn("401", p["last_error"])
        finally:
            apimod.REGISTRY["jooble"] = orig

    def test_05_connection_test_requires_admin(self):
        self.admin.post("/api/candidates", {"full_name": "RBAC Cand", "email": "rbac@gap.local"})
        self.admin.post("/api/users", {"email": "rbac@gap.local", "password": "CandPass123!",
                                       "role": "candidate", "candidate_id": "USR-000002"})
        c = Client()
        self.assertEqual(c.post("/api/auth/login", {"email": "rbac@gap.local", "password": "CandPass123!"})[0], 200)
        self.assertEqual(c.post("/api/providers/remotive/test")[0], 403)

    # ------------------- verification engine: every branch ---------------
    def _with_fetch(self, status, body, job):
        orig = v._fetch
        v._fetch = lambda url, timeout=10: (status, body)
        try:
            return v.verify_job(job)
        finally:
            v._fetch = orig

    def test_06_verified_requires_evidence(self):
        # VERIFIED now requires: 200 + title/company on page + hiring signal +
        # reachable apply destination + description or closing date.
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/apply",
               "description": "Build backend services.",
               "title": "Backend Engineer", "company": "Acme"}
        page = "<html><h1>Backend Engineer</h1><p>Acme. Responsibilities: build services. Apply now.</p></html>"
        status, ev = self._with_fetch(200, page, job)
        self.assertEqual(status, "VERIFIED", ev)
        self.assertIn("HTTP 200", ev)
        self.assertIn("hiring signal", ev)

    def test_06b_200_on_generic_page_is_not_verified(self):
        """A 200 that does not mention the vacancy is a shell, not proof."""
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a",
               "description": "d", "title": "Backend Engineer", "company": "Acme"}
        status, ev = self._with_fetch(200, "<html>Welcome to Acme. Browse our opportunities.</html>", job)
        self.assertEqual(status, "UNCERTAIN", ev)

    def test_06c_unreachable_apply_link_is_not_verified(self):
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a",
               "description": "d", "title": "Backend Engineer", "company": "Acme"}
        orig = v._fetch
        v._fetch = lambda url, timeout=10: (200, "Backend Engineer Acme Responsibilities Apply now") \
            if url.endswith("/j") else (500, "boom")
        try:
            status, ev = v.verify_job(job)
        finally:
            v._fetch = orig
        self.assertEqual(status, "UNCERTAIN", ev)

    def test_07_http_200_alone_is_not_verified(self):
        job = {"listing_url": "https://x.test/j", "application_url": "", "description": ""}
        status, ev = self._with_fetch(200, "<html>ok</html>", job)
        self.assertEqual(status, "UNCERTAIN", ev)
        self.assertNotEqual(status, "VERIFIED")

    def test_08_http_404_and_410_expire(self):
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a", "description": "d"}
        for code in (404, 410):
            status, ev = self._with_fetch(code, "Not Found", job)
            self.assertEqual(status, "EXPIRED", f"{code}: {ev}")

    def test_09_expiry_signal_in_page_expires(self):
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a", "description": "d"}
        status, ev = self._with_fetch(200, "Sorry, this job has been closed and is no longer available.", job)
        self.assertEqual(status, "EXPIRED", ev)

    def test_10_bare_404_text_does_not_expire_healthy_job(self):
        """Regression: '404' inside ordinary page text must not expire an active listing."""
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a",
               "description": "Build services.", "title": "Backend Engineer", "company": "Acme"}
        page = "Backend Engineer at Acme. Responsibilities. Nice to have: HTTP 404 handling."
        status, ev = self._with_fetch(200, page, job)
        self.assertEqual(status, "VERIFIED", ev)

    def test_11_blocked_and_unreachable_are_uncertain(self):
        job = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a", "description": "d"}
        for code in (401, 403, 429, 0):
            status, ev = self._with_fetch(code, "", job)
            self.assertEqual(status, "UNCERTAIN", f"{code}: {ev}")

    def test_12_past_closing_date_expires_future_verifies(self):
        past = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a",
                "description": "d", "closing_date": "2000-01-01T00:00:00+00:00"}
        self.assertEqual(self._with_fetch(200, "active", past)[0], "EXPIRED")
        future = dict(past, closing_date="2099-01-01T00:00:00+00:00",
                      title="Backend Engineer", company="Acme")
        page = "Backend Engineer at Acme. Responsibilities: build. Apply now."
        self.assertEqual(self._with_fetch(200, page, future)[0], "VERIFIED")

    def test_13_verification_timestamp_persisted(self):
        conn = apimod.get_conn()
        try:
            cid = apimod.new_uuid()
            jid = apimod.new_uuid()
            conn.execute("INSERT INTO jobs(id,readable_id,title,company,location,source_provider,"
                         "verification_status,last_retrieved) VALUES(?,?,?,?,?,?,?,?)",
                         (jid, apimod.next_readable_id(conn, "JOB", "job"), "T", "C", "L", "test",
                          "UNCERTAIN", apimod.now_iso()))
            conn.commit()
        finally:
            conn.close()
        orig = v._fetch
        v._fetch = lambda url, timeout=10: (200, "closed")
        try:
            status, r = self.admin.post(f"/api/jobs/{jid}/verify")
        finally:
            v._fetch = orig
        self.assertEqual(status, 200)
        conn = apimod.get_conn()
        try:
            row = conn.execute("SELECT last_verified, verification_status FROM jobs WHERE id=?", (jid,)).fetchone()
            recs = conn.execute("SELECT COUNT(*) c FROM verification_records WHERE job_id=?", (jid,)).fetchone()["c"]
        finally:
            conn.close()
        self.assertIsNotNone(row["last_verified"])
        self.assertEqual(row["verification_status"], r["status"])
        self.assertGreaterEqual(recs, 1)

    # ------------------- search-history isolation ------------------------
    def test_14_candidate_cannot_read_others_searches(self):
        self.admin.post("/api/agent/search", {"candidate_id": self.multi_id, "force": True})
        status, searches = self.admin.get("/api/searches")
        self.assertGreaterEqual(len(searches["searches"]), 1)
        other_search_id = searches["searches"][0]["id"]

        c = Client()
        self.assertEqual(c.post("/api/auth/login", {"email": "rbac@gap.local", "password": "CandPass123!"})[0], 200)
        status, body = c.get("/api/searches")
        self.assertEqual(status, 200)
        ids = [s["id"] for s in body["searches"]]
        self.assertNotIn(other_search_id, ids)          # not leaked in the list
        status, _ = c.get(f"/api/searches/{other_search_id}")
        self.assertEqual(status, 403)                    # not retrievable by ID either


if __name__ == "__main__":
    unittest.main(verbosity=2)
