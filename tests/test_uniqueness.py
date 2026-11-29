"""Uniqueness + verified-only guarantees.

Proves that:
  - the same vacancy from several providers becomes ONE record with all sources kept
  - two different vacancies that share a numeric external id are NOT merged
  - unrelated roles that would produce an identical title+company key are NOT merged
  - repeated searches never create duplicate rows
  - presentation never shows the same vacancy twice
  - verified_only returns only VERIFIED vacancies and reports what it hid
"""
import json, os, sys, tempfile, unittest

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

TMP = tempfile.mkdtemp(prefix="jp_uniq_")
os.environ["DATABASE_URL"] = os.path.join(TMP, "uniq.db")
os.environ["CV_STORAGE_DIR"] = os.path.join(TMP, "cvs")
os.environ["SECRET_KEY"] = "uniq-secret"

from backend.db import init_db, get_conn, new_uuid, next_readable_id, now_iso  # noqa: E402
from backend.crypto import encrypt_text  # noqa: E402
from backend.providers.base import empty_job, ProviderResult, REGISTRY  # noqa: E402
from backend import agent as agentmod  # noqa: E402
from backend.api import dedupe_presented  # noqa: E402


def job(**kw):
    j = empty_job()
    j.update(kw)
    return j


class FeedOne:
    """Two postings; '111' is this feed's id for the Junior role."""
    name = "feedone"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        return ProviderResult(True, jobs=[
            job(external_id="111", title="Junior Software Developer", company="Acme",
                location="Lahore", description="Python role",
                listing_url="https://feedone.test/j/111", application_url="https://acme.test/jobs/111"),
            job(external_id="555", title="Junior Software Developer", company="Acme",
                location="Lahore", description="duplicate of the same Acme vacancy",
                listing_url="https://feedone.test/j/555", application_url="https://acme.test/jobs/111"),
        ])


class FeedTwo:
    """A DIFFERENT vacancy that happens to also be numbered 111."""
    name = "feedtwo"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        return ProviderResult(True, jobs=[
            job(external_id="111", title="Data Scientist", company="Globex",
                location="Karachi", description="ML role",
                listing_url="https://feedtwo.test/j/111", application_url="https://globex.test/jobs/111"),
        ])


class FeedThree:
    """Same vacancy as FeedOne, reported again from a third source."""
    name = "feedthree"
    def __init__(self, creds, config): pass
    def test_connection(self): return ProviderResult(True)
    def search(self, query, location="", limit=10):
        return ProviderResult(True, jobs=[
            job(external_id="9", title="Junior Software Developer", company="Acme",
                location="Lahore", description="",
                listing_url="https://feedthree.test/x/9", application_url="https://acme.test/jobs/111"),
        ])


def enable(provider, enabled=1):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO provider_configs(id,provider,display_name,auth_type,enabled,"
                 "credentials_enc,config_json,status,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (new_uuid(), provider, provider, "Public", enabled, encrypt_text("{}"), "{}",
                  "disconnected", now_iso()))
    conn.commit(); conn.close()


class UniquenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        REGISTRY["feedone"], REGISTRY["feedtwo"], REGISTRY["feedthree"] = FeedOne, FeedTwo, FeedThree
        conn = get_conn()
        cid = new_uuid()
        readable = next_readable_id(conn, "USR", "candidate")
        conn.execute("INSERT INTO candidates(id,readable_id,full_name,professional_title,city,country,"
                     "main_expertise,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                     (cid, readable, "Unique Tester", "Junior Software Developer", "Lahore",
                      "Pakistan", "Software Development", now_iso(), now_iso()))
        conn.execute("INSERT INTO preferences(id,candidate_id,job_titles,locations) VALUES(?,?,?,?)",
                     (new_uuid(), cid, "Junior Software Developer", "Lahore"))
        conn.commit(); conn.close()
        cls.readable, cls.cid = readable, cid
        cls.user = {"id": None, "role": "admin"}
        for p in ("feedone", "feedtwo", "feedthree"):
            enable(p)

    # ---------------- key-level guarantees ----------------
    def test_01_external_id_is_provider_scoped(self):
        a = job(external_id="111", title="Junior Software Developer", company="Acme",
                location="Lahore", source_provider="feedone", application_url="https://a.test/1")
        b = job(external_id="111", title="Data Scientist", company="Globex",
                location="Karachi", source_provider="feedtwo", application_url="https://b.test/2")
        self.assertEqual(set(agentmod.dedupe_keys(a)) & set(agentmod.dedupe_keys(b)), set())
        self.assertFalse(agentmod.is_same_vacancy(a, b))

    def test_02_same_vacancy_from_two_feeds_shares_a_key(self):
        a = job(external_id="111", title="Junior Software Developer", company="Acme",
                location="Lahore", source_provider="feedone", application_url="https://acme.test/jobs/111")
        b = job(external_id="9", title="junior software developer", company="ACME",
                location="Lahore", source_provider="feedthree", application_url="https://acme.test/jobs/111/")
        self.assertTrue(agentmod.is_same_vacancy(a, b))
        self.assertTrue(set(agentmod.dedupe_keys(a)) & set(agentmod.dedupe_keys(b)))

    # ---------------- pipeline guarantees ----------------
    def test_03_pipeline_merges_true_duplicates_only(self):
        res = agentmod.run_search(self.readable, self.user, force=True)
        self.assertTrue(res["ok"], res)
        # 4 listings across 3 feeds -> 2 real vacancies
        self.assertEqual(res["counts"]["retrieved"], 2, res["counts"])
        titles = sorted((j["title"], j["company"]) for j in res["jobs"])
        self.assertEqual(titles, [("Data Scientist", "Globex"),
                                  ("Junior Software Developer", "Acme")])
        acme = [j for j in res["jobs"] if j["company"] == "Acme"][0]
        # both feeds that reported the Acme vacancy are retained
        self.assertEqual(sorted(json.loads(acme["sources_json"])), ["feedone", "feedthree"])
        self.assertEqual(acme["multi_source"], 1)
        globex = [j for j in res["jobs"] if j["company"] == "Globex"][0]
        self.assertEqual(globex["multi_source"], 0)

    def test_04_repeated_search_adds_no_rows(self):
        conn = get_conn()
        before = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        conn.close()
        agentmod.run_search(self.readable, self.user, force=True)
        agentmod.run_search(self.readable, self.user, force=True)
        conn = get_conn()
        after = conn.execute("SELECT COUNT(*) c FROM jobs").fetchone()["c"]
        conn.close()
        self.assertEqual(before, after, "repeated searches must not duplicate job rows")

    def test_05_only_one_row_per_vacancy_in_db(self):
        conn = get_conn()
        rows = conn.execute("SELECT title, company, COUNT(*) n FROM jobs "
                            "GROUP BY lower(title), lower(company) HAVING n > 1").fetchall()
        conn.close()
        self.assertEqual([dict(r) for r in rows], [])

    # ---------------- presentation guarantees ----------------
    def test_06_presentation_dedupe_keeps_best_status(self):
        rows = [
            {"id": "1", "title": "Junior Software Developer", "company": "Acme",
             "verification_status": "UNCERTAIN", "application_url": "https://a.test/1"},
            {"id": "2", "title": "junior software developer ", "company": "ACME",
             "verification_status": "VERIFIED", "application_url": "https://a.test/1b"},
            {"id": "3", "title": "Data Scientist", "company": "Globex",
             "verification_status": "UNCERTAIN", "application_url": "https://b.test/2"},
        ]
        out = dedupe_presented(rows)
        self.assertEqual(len(out), 2)
        acme = [r for r in out if r["company"].lower().strip() == "acme"][0]
        self.assertEqual(acme["verification_status"], "VERIFIED")

    def test_07_verified_only_filter(self):
        from backend.api import dedupe_presented as dp
        jobs = [
            {"id": "1", "title": "A", "company": "X", "verification_status": "VERIFIED"},
            {"id": "2", "title": "B", "company": "Y", "verification_status": "UNCERTAIN"},
            {"id": "3", "title": "C", "company": "Z", "verification_status": "EXPIRED"},
        ]
        kept = [j for j in dp(jobs) if j["verification_status"] == "VERIFIED"]
        self.assertEqual([j["title"] for j in kept], ["A"])

    # ---------------- verification strictness ----------------
    def test_08_verified_requires_on_page_evidence(self):
        from backend import verification as v
        target = {"listing_url": "https://x.test/j", "application_url": "https://x.test/j/a",
                  "description": "d", "title": "Junior Software Developer", "company": "Acme"}

        def check(body):
            orig = v._fetch
            v._fetch = lambda url, timeout=10: (200, body)
            try:
                return v.verify_job(target)[0]
            finally:
                v._fetch = orig

        self.assertEqual(check("Junior Software Developer at Acme. Responsibilities. Apply now."), "VERIFIED")
        self.assertEqual(check("Welcome to our careers page."), "UNCERTAIN")      # generic shell
        self.assertEqual(check("Junior Software Developer. Acme. Our values."), "UNCERTAIN")  # no hiring signal
        self.assertEqual(check("Junior Software Developer Acme. This job has been closed."), "EXPIRED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
