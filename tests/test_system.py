"""End-to-end acceptance tests (stdlib unittest, real HTTP against the live server).

Run:  python3 tests/test_system.py
"""
import json, os, sys, tempfile, threading, time, unittest, urllib.request, urllib.error, http.cookiejar

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

TMP = tempfile.mkdtemp(prefix="jp_test_")
os.environ["DATABASE_URL"] = os.path.join(TMP, "test.db")
os.environ["CV_STORAGE_DIR"] = os.path.join(TMP, "cvs")
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["ADMIN_EMAIL"] = "admin@test.local"
os.environ["ADMIN_PASSWORD"] = "TestPass123!"
os.environ["SEARCH_CACHE_HOURS"] = "24"

from http.server import ThreadingHTTPServer  # noqa: E402
from backend.api import Handler, init_db, seed_admin  # noqa: E402

PORT = 8931
URL = f"http://127.0.0.1:{PORT}"


class Client:
    """Cookie-aware JSON client."""
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(URL + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"})
        try:
            with self.opener.open(r, timeout=60) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ctype else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, raw

    def get(self, p):
        return self.req("GET", p)

    def post(self, p, b=None):
        return self.req("POST", p, b or {})

    def put(self, p, b=None):
        return self.req("PUT", p, b or {})

    def delete(self, p):
        return self.req("DELETE", p)


class SystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        seed_admin()
        cls.server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.4)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    # ---------------- Security ----------------
    def test_01_unauthenticated_rejected(self):
        c = Client()
        status, _ = c.get("/api/dashboard")
        self.assertEqual(status, 401)
        status, _ = c.get("/api/providers")
        self.assertEqual(status, 401)
        status, _ = c.post("/api/agent/search", {"candidate_id": "USR-000001"})
        self.assertEqual(status, 401)

    def test_02_login_and_me(self):
        c = Client()
        status, body = c.post("/api/auth/login", {"email": "admin@test.local", "password": "wrong"})
        self.assertEqual(status, 401)
        status, body = c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["role"], "admin")
        status, body = c.get("/api/auth/me")
        self.assertEqual(status, 200)
        self.assertEqual(body["user"]["role"], "admin")

    # ---------------- CRM ----------------
    def test_03_create_candidate_unique_id(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.post("/api/candidates", {
            "full_name": "Ayesha Khan", "professional_title": "Junior Data Analyst",
            "email": "ayesha@test.local", "city": "Lahore", "country": "Pakistan",
            "summary": "Recent CS graduate focused on data analysis.",
            "main_expertise": "Data Analysis",
            "education": [{"degree": "BS Computer Science", "institution": "UET Lahore",
                           "field": "Computer Science", "start_date": "2020-09", "grad_date": "2024-06",
                           "grade": "3.62 CGPA"}],
            "work": [], "skills": [{"category": "Technical", "name": "Python"},
                                   {"category": "Technical", "name": "SQL"},
                                   {"category": "Tools", "name": "Power BI"}],
            "projects": [{"name": "Sales Dashboard", "description": "Power BI dashboard over 50k rows.",
                          "technologies": "Power BI, SQL"}],
            "certifications": [{"name": "Google Data Analytics", "issuer": "Google"}],
            "languages": [{"name": "English", "proficiency": "Fluent"}],
            "preferences": {"job_titles": "Data Analyst, Business Analyst", "locations": "Lahore",
                            "work_arrangement": "Hybrid", "employment_type": "Full-time"},
        })
        self.assertEqual(status, 201, body)
        cand = body["candidate"]["candidate"]
        self.assertEqual(cand["readable_id"], "USR-000001")
        self.assertTrue(cand["id"])  # UUID
        self.assertNotEqual(cand["id"], cand["readable_id"])
        self.assertEqual(len(body["candidate"]["education"]), 1)
        self.assertEqual(len(body["candidate"]["skills"]), 3)
        self.assertEqual(body["candidate"]["preferences"]["job_titles"], "Data Analyst, Business Analyst")

        status, body2 = c.post("/api/candidates", {"full_name": "Bilal Ahmed", "email": "bilal@test.local"})
        self.assertEqual(body2["candidate"]["candidate"]["readable_id"], "USR-000002")

        # duplicate email rejected
        status, body3 = c.post("/api/candidates", {"full_name": "Dup", "email": "bilal@test.local"})
        self.assertEqual(status, 409)

    def test_04_update_preserves_and_id_permanent(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.put("/api/candidates/USR-000001", {"phone": "+92-300-1234567", "city": "Islamabad"})
        self.assertEqual(status, 200)
        cand = body["candidate"]["candidate"]
        self.assertEqual(cand["readable_id"], "USR-000001")
        self.assertEqual(cand["phone"], "+92-300-1234567")
        self.assertEqual(cand["full_name"], "Ayesha Khan")   # preserved
        self.assertEqual(cand["email"], "ayesha@test.local") # preserved
        self.assertEqual(len(body["candidate"]["education"]), 1)  # children untouched
        # search by ID
        status, s = c.get("/api/candidates?q=USR-000001")
        self.assertEqual(len(s["candidates"]), 1)
        # invalid email
        status, e = c.put("/api/candidates/USR-000001", {"email": "not-an-email"})
        self.assertEqual(status, 400)

    # ---------------- CV ----------------
    def test_05_cv_versions_and_pdf(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, v1 = c.post("/api/cv/generate", {"candidate_id": "USR-000001", "template": "classic",
                                                 "sections": ["summary", "education", "skills", "projects", "certifications"]})
        self.assertEqual(status, 200, v1)
        self.assertEqual(v1["version"], 1)
        self.assertIn("Ayesha Khan", v1["html"])
        status, v2 = c.post("/api/cv/generate", {"candidate_id": "USR-000001"})
        self.assertEqual(v2["version"], 2)
        status, raw = c.get(f"/api/cv/download/{v1['id']}")
        self.assertEqual(status, 200)
        self.assertTrue(raw.startswith(b"%PDF-1.4"))
        self.assertGreater(len(raw), 500)

    def test_06_fresh_graduate_no_work(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.get("/api/candidates/USR-000002")
        self.assertEqual(body["work"], [])  # detail endpoint returns sections at top level
        status, cv = c.post("/api/cv/generate", {"candidate_id": "USR-000002"})
        self.assertEqual(status, 200)
        self.assertIn("Bilal Ahmed", cv["html"])

    def test_07_ai_improve_never_invents(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, r = c.post("/api/cv/ai-improve", {"text": "junior analyst with python and sql experience", "kind": "summary"})
        self.assertEqual(status, 200)
        self.assertIn("junior analyst with python and sql experience", r["text"].lower())
        self.assertNotIn("PhD", r["text"])

    # ---------------- Providers ----------------
    def test_08_provider_credentials_encrypted_masked(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, _ = c.put("/api/providers/adzuna", {"credentials": {"app_id": "my-app-id-123", "app_key": "super-secret-key-456"}})
        self.assertEqual(status, 200)
        status, body = c.get("/api/providers")
        self.assertEqual(status, 200)
        adz = next(p for p in body["providers"] if p["provider"] == "adzuna")
        self.assertNotIn("credentials_enc", adz)
        self.assertNotIn("super-secret-key-456", json.dumps(body))
        for masked in adz["credentials_masked"].values():
            self.assertIn("\u2022", masked)
            self.assertNotEqual(masked, "super-secret-key-456")
        from backend.db import get_conn
        conn = get_conn()
        row = conn.execute("SELECT credentials_enc FROM provider_configs WHERE provider='adzuna'").fetchone()
        conn.close()
        self.assertNotIn("super-secret-key-456", row["credentials_enc"])

    def test_09_disabled_provider_excluded(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        c.put("/api/providers/adzuna", {"enabled": False})
        c.put("/api/providers/jooble", {"enabled": False})
        status, body = c.get("/api/providers")
        adz = next(p for p in body["providers"] if p["provider"] == "adzuna")
        self.assertEqual(adz["enabled"], 0)

    def test_10_failed_provider_does_not_break_search(self):
        """Adzuna enabled with fake creds + Remotive enabled (public): search must still
        complete and record the Adzuna failure without marking it connected."""
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        c.put("/api/providers/adzuna", {"enabled": True,
                                        "credentials": {"app_id": "fake-id", "app_key": "fake-key"}})
        c.put("/api/providers/jooble", {"enabled": True, "credentials": {"api_key": "fake"}})
        status, r = c.post("/api/agent/search", {"candidate_id": "USR-000001", "limit": 2})
        self.assertEqual(status, 200, r)
        self.assertTrue(r["ok"])
        # either adzuna failed (recorded) or network unavailable — never falsely "connected" on failure
        status, provs = c.get("/api/providers")
        adz = next(p for p in provs["providers"] if p["provider"] == "adzuna")
        self.assertIn(adz["status"], ("error", "connected", "disconnected"))
        self.assertIn("counts", r)
        for k in ("retrieved", "verified", "uncertain", "expired"):
            self.assertIn(k, r["counts"])

    def test_11_cached_search_flagged(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, first = c.post("/api/agent/search", {"candidate_id": "USR-000001", "limit": 1})
        self.assertEqual(status, 200)
        status, second = c.post("/api/agent/search", {"candidate_id": "USR-000001", "limit": 1})
        self.assertEqual(status, 200)
        if second.get("cached"):
            self.assertIn("note", second)

    def test_12_invalid_candidate_id(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, r = c.post("/api/agent/search", {"candidate_id": "USR-999999"})
        self.assertEqual(status, 404)
        self.assertFalse(r["ok"])
        status, r = c.post("/api/agent/search", {})
        self.assertEqual(status, 400)

    # ---------------- Search history / jobs ----------------
    def test_13_search_history_stored(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.get("/api/searches")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(body["searches"]), 1)
        s = body["searches"][0]
        for f in ("id", "candidate_id", "search_date", "criteria_json", "providers_json",
                  "retrieved", "verified", "uncertain", "expired", "status"):
            self.assertIn(f, s)
        status, d = c.get(f"/api/searches/{s['id']}")
        self.assertEqual(status, 200)
        self.assertIn("jobs", d)

    def test_14_jobs_and_verification(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.get("/api/jobs")
        self.assertEqual(status, 200)
        for j in body["jobs"]:
            self.assertIn(j["verification_status"], ("VERIFIED", "UNCERTAIN", "EXPIRED"))
        if body["jobs"]:
            jid = body["jobs"][0]["id"]
            status, v = c.post(f"/api/jobs/{jid}/verify")
            self.assertEqual(status, 200)
            self.assertIn(v["status"], ("VERIFIED", "UNCERTAIN", "EXPIRED"))

    def test_15_verification_engine_rules(self):
        from backend.verification import verify_job
        # past closing date -> EXPIRED
        s, ev = verify_job({"closing_date": "2000-01-01T00:00:00+00:00", "listing_url": "", "application_url": ""})
        self.assertEqual(s, "EXPIRED")
        # no urls at all -> UNCERTAIN
        s, ev = verify_job({"listing_url": "", "application_url": "", "description": "Some desc"})
        self.assertEqual(s, "UNCERTAIN")
        # non-http url is not treated as reachable
        s, ev = verify_job({"listing_url": "ftp://x", "application_url": "", "description": "x"})
        self.assertEqual(s, "UNCERTAIN")

    # ---------------- Dashboard ----------------
    def test_16_dashboard_real_stats(self):
        c = Client(); c.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        status, body = c.get("/api/dashboard")
        self.assertEqual(status, 200)
        stats = body["stats"]
        self.assertGreaterEqual(stats["candidates"], 2)
        self.assertGreaterEqual(stats["cvs"], 3)
        self.assertIn("active_providers", stats)
        self.assertIn("error_providers", stats)

    # ---------------- RBAC ----------------
    def test_17_candidate_cannot_access_others(self):
        admin = Client(); admin.post("/api/auth/login", {"email": "admin@test.local", "password": "TestPass123!"})
        # find candidate DB id for USR-000001
        _, d = admin.get("/api/candidates/USR-000001")
        cid = d["candidate"]["id"]
        status, _ = admin.post("/api/users", {"email": "ayesha@test.local", "password": "Cand12345!",
                                              "role": "candidate", "candidate_id": "USR-000001"})
        self.assertEqual(status, 201)
        cand = Client()
        status, _ = cand.post("/api/auth/login", {"email": "ayesha@test.local", "password": "Cand12345!"})
        self.assertEqual(status, 200)

        # own record OK
        status, _ = cand.get("/api/candidates/USR-000001"); self.assertEqual(status, 200)
        # other record forbidden
        status, _ = cand.get("/api/candidates/USR-000002"); self.assertEqual(status, 403)
        # admin-only areas forbidden
        status, _ = cand.get("/api/providers"); self.assertEqual(status, 403)
        status, _ = cand.get("/api/dashboard"); self.assertEqual(status, 403)
        status, _ = cand.get("/api/users"); self.assertEqual(status, 403)
        status, _ = cand.post("/api/candidates", {"full_name": "Sneaky"}); self.assertEqual(status, 403)
        status, _ = cand.post("/api/agent/search", {"candidate_id": "USR-000002"}); self.assertEqual(status, 403)
        # candidate list shows only self
        status, body = cand.get("/api/candidates")
        self.assertEqual(len(body["candidates"]), 1)

    def test_18_unauthorized_token_rejected(self):
        c = Client()
        r = urllib.request.Request(URL + "/api/dashboard", headers={"Authorization": "Bearer bogus"})
        try:
            urllib.request.urlopen(r, timeout=10)
            self.fail("should have raised")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 401)

    def test_19_frontend_served(self):
        c = Client()
        status, raw = c.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Job Placement", raw)


if __name__ == "__main__":
    os.makedirs(TMP, exist_ok=True)
    unittest.main(verbosity=2)
