"""HTTP API + static frontend server. Stdlib only."""
import json, os, re, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .db import get_conn, init_db, now_iso, new_uuid, next_readable_id, audit, row_to_dict
from .crypto import hash_password, verify_password, encrypt_text, decrypt_text, mask_secret
from . import auth as authmod
from .providers import REGISTRY
from . import agent as agentmod
from . import cv as cvmod

FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
PROVIDERS_META = [
    ("adzuna", "Adzuna", "App ID + App Key"), ("jooble", "Jooble", "API Key"),
    ("jsearch", "JSearch (RapidAPI)", "API Key (RapidAPI)"), ("careerjet", "Careerjet", "API Key (optional)"),
    ("remotive", "Remotive", "Public (no key)"), ("greenhouse", "Greenhouse", "Public (board token)"),
    ("lever", "Lever", "Public (company slug)"), ("skillzdunya", "SkillzDunya", "API Key + Base URL (configurable)"),
]

def seed_admin():
    conn = get_conn()
    try:
        # Bootstrap an administrator whenever the system has no admin account yet
        # (seeded candidate logins must not block admin creation).
        n = conn.execute("SELECT COUNT(*) c FROM users WHERE role='admin'").fetchone()["c"]
        if n == 0:
            email = os.environ.get("ADMIN_EMAIL", "admin@example.com").strip().lower()
            pw = os.environ.get("ADMIN_PASSWORD", "Admin123!")
            existing = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
            if existing:
                # promote the existing account to admin rather than creating a duplicate
                conn.execute("UPDATE users SET role='admin', password_hash=?, is_active=1 WHERE id=?",
                             (hash_password(pw), existing["id"]))
            else:
                conn.execute("INSERT INTO users(id,email,password_hash,full_name,role,candidate_id,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                             (new_uuid(), email, hash_password(pw), "Administrator", "admin", None, 1, now_iso(), now_iso()))
            conn.commit()
            print(f"Bootstrap administrator ready: {email}")
        # ensure provider rows
        for prov, disp, atype in PROVIDERS_META:
            conn.execute("INSERT OR IGNORE INTO provider_configs(id,provider,display_name,auth_type,enabled,credentials_enc,config_json,status,updated_at) VALUES(?,?,?,?,0,'','{}','disconnected',?)",
                         (new_uuid(), prov, disp, atype, now_iso()))
        conn.commit()
    finally:
        conn.close()

def sanitize_candidate_payload(data):
    allowed = ["full_name", "professional_title", "phone", "email", "city", "country", "linkedin", "github",
               "portfolio", "dob", "nationality", "summary", "years_experience", "main_expertise", "career_objective", "strengths"]
    out = {}
    for k in allowed:
        if k in data and data[k] is not None:
            out[k] = str(data[k])[:5000]
    if "email" in out and out["email"] and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", out["email"]):
        raise ValueError("Invalid email format")
    return out

def upsert_child(conn, table, candidate_id, items, fields):
    conn.execute(f"DELETE FROM {table} WHERE candidate_id=?", (candidate_id,))
    for i, it in enumerate(items or []):
        vals = [new_uuid(), candidate_id] + [str(it.get(f, "") or "")[:5000] for f in fields] + [i]
        cols = ",".join(["id", "candidate_id"] + fields + ["sort"])
        ph = ",".join(["?"] * len(vals))
        conn.execute(f"INSERT INTO {table}({cols}) VALUES({ph})", vals)

def dedupe_presented(rows):
    """Presentation guard: never show the same vacancy twice.

    Storage already merges duplicates, but rows created before the dedupe fix (or
    by concurrent searches) could still repeat. Collapse on title+company (both
    non-empty) and on normalized application URL, keeping the entry with the
    strongest verification status.
    """
    rank = {"VERIFIED": 0, "UNCERTAIN": 1, "EXPIRED": 2}
    seen = {}
    order = []
    for r in rows:
        title = (r.get("title") or "").strip().lower()
        company = (r.get("company") or "").strip().lower()
        url = (r.get("application_url") or r.get("listing_url") or "").strip().lower()
        key = (title, company) if title and company else ("url", url) if url else ("id", r.get("id"))
        if key not in seen:
            seen[key] = r
            order.append(key)
        else:
            keep, other = seen[key], r
            if rank.get(other.get("verification_status"), 9) < rank.get(keep.get("verification_status"), 9):
                seen[key] = other
    return [seen[k] for k in order]


def candidate_detail(conn, cid):
    c = conn.execute("SELECT * FROM candidates WHERE id=? OR readable_id=?", (cid, cid)).fetchone()
    if not c:
        return None
    c = dict(c)
    def q(sql):
        return [dict(r) for r in conn.execute(sql, (c["id"],))]
    return {"candidate": c,
            "education": q("SELECT * FROM education WHERE candidate_id=? ORDER BY sort"),
            "work": q("SELECT * FROM work_experience WHERE candidate_id=? ORDER BY sort"),
            "additional_experience": q("SELECT * FROM additional_experience WHERE candidate_id=? ORDER BY sort"),
            "skills": q("SELECT * FROM skills WHERE candidate_id=? ORDER BY sort"),
            "projects": q("SELECT * FROM projects WHERE candidate_id=? ORDER BY sort"),
            "certifications": q("SELECT * FROM certifications WHERE candidate_id=? ORDER BY sort"),
            "languages": q("SELECT * FROM languages WHERE candidate_id=? ORDER BY sort"),
            "additional_info": q("SELECT * FROM additional_info WHERE candidate_id=? ORDER BY sort"),
            "preferences": (dict(conn.execute("SELECT * FROM preferences WHERE candidate_id=?", (c["id"],)).fetchone())
                            if conn.execute("SELECT * FROM preferences WHERE candidate_id=?", (c["id"],)).fetchone() else None),
            "cvs": [dict(r) for r in conn.execute("SELECT id,version,template,sections,file_path,created_at FROM cv_records WHERE candidate_id=? ORDER BY version DESC", (c["id"],))],
            "searches": [dict(r) for r in conn.execute("SELECT * FROM job_searches WHERE candidate_id=? ORDER BY search_date DESC", (c["id"],))]}

class Handler(BaseHTTPRequestHandler):
    # Allow the app to be embedded in the preview iframe / served behind a proxy.
    def end_headers(self):
        self.send_header("X-Frame-Options", "ALLOWALL")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        # structured-ish minimal logging; never log request bodies or credentials
        print(f"{self.command} {self.path} -> {getattr(self, '_status', '')}")

    def _send(self, code, body, ctype="application/json"):
        self._status = code
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._status = code
        self._send(code, obj)

    def _body(self):
        ln = int(self.headers.get("Content-Length") or 0)
        if not ln:
            return {}
        try:
            return json.loads(self.rfile.read(ln).decode() or "{}")
        except Exception:
            return {}

    def _token(self):
        cookie = self.headers.get("Cookie") or ""
        m = re.search(r"session=([^;]+)", cookie)
        if m:
            return m.group(1)
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer "):
            return auth[7:]
        return None

    def _user(self):
        return authmod.user_from_token(self._token())

    def _require(self, *roles):
        u = self._user()
        if not u:
            self._json(401, {"error": "Unauthorized"})
            return None
        if roles and u["role"] not in roles:
            self._json(403, {"error": "Forbidden"})
            return None
        return u

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")

    def _route(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            self._dispatch(method, path, qs)
        except Exception as e:
            import traceback; traceback.print_exc()
            self._json(500, {"error": f"Internal error: {e}"})

    def _dispatch(self, method, path, qs):
        # Static frontend
        if path == "/" or path == "/index.html":
            return self._serve_file("index.html")
        if path.startswith("/static/"):
            return self._serve_file(path[len("/static/"):])
        if not path.startswith("/api/"):
            return self._serve_file("index.html")

        # Auth
        if path == "/api/auth/login" and method == "POST":
            b = self._body()
            res = authmod.login(b.get("email", ""), b.get("password", ""))
            if not res:
                return self._json(401, {"error": "Invalid credentials"})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", f"session={res['token']}; HttpOnly; Path=/; SameSite=Lax")
            body = json.dumps(res).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/auth/logout" and method == "POST":
            authmod.logout(self._token() or "")
            return self._json(200, {"ok": True})
        if path == "/api/auth/me" and method == "GET":
            u = self._user()
            if not u:
                return self._json(401, {"error": "Unauthorized"})
            return self._json(200, {"user": u})

        # Dashboard
        if path == "/api/dashboard" and method == "GET":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                def cnt(sql):
                    return conn.execute(sql).fetchone()[0]
                stats = {
                    "candidates": cnt("SELECT COUNT(*) FROM candidates"),
                    "cvs": cnt("SELECT COUNT(*) FROM cv_records"),
                    "searches": cnt("SELECT COUNT(*) FROM job_searches"),
                    "jobs": cnt("SELECT COUNT(*) FROM jobs"),
                    "verified": cnt("SELECT COUNT(*) FROM jobs WHERE verification_status='VERIFIED'"),
                    "uncertain": cnt("SELECT COUNT(*) FROM jobs WHERE verification_status='UNCERTAIN'"),
                    "expired": cnt("SELECT COUNT(*) FROM jobs WHERE verification_status='EXPIRED'"),
                    "active_providers": cnt("SELECT COUNT(*) FROM provider_configs WHERE enabled=1 AND status='connected'"),
                    "error_providers": cnt("SELECT COUNT(*) FROM provider_configs WHERE status='error'"),
                }
                return self._json(200, {"stats": stats})
            finally:
                conn.close()

        # Candidates
        if path == "/api/candidates" and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                q = (qs.get("q", [""])[0] or "").strip()
                if u["role"] == "candidate":
                    rows = conn.execute("SELECT * FROM candidates WHERE id=?", (u["candidate_id"],)).fetchall()
                elif q:
                    rows = conn.execute("SELECT * FROM candidates WHERE full_name LIKE ? OR email LIKE ? OR readable_id LIKE ? ORDER BY created_at DESC",
                                        (f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM candidates ORDER BY created_at DESC").fetchall()
                return self._json(200, {"candidates": [dict(r) for r in rows]})
            finally:
                conn.close()
        if path == "/api/candidates" and method == "POST":
            u = self._require("admin")
            if not u:
                return
            b = self._body()
            try:
                data = sanitize_candidate_payload(b)
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            if not data.get("full_name"):
                return self._json(400, {"error": "full_name is required"})
            # duplicate check by email
            conn = get_conn()
            try:
                if data.get("email"):
                    dup = conn.execute("SELECT readable_id FROM candidates WHERE lower(email)=lower(?)", (data["email"],)).fetchone()
                    if dup:
                        return self._json(409, {"error": f"Duplicate candidate: email already belongs to {dup['readable_id']}"})
                cid = new_uuid()
                readable = next_readable_id(conn, "USR", "candidate")
                cols = ["id", "readable_id"] + list(data.keys()) + ["created_at", "updated_at"]
                vals = [cid, readable] + list(data.values()) + [now_iso(), now_iso()]
                conn.execute(f"INSERT INTO candidates({','.join(cols)}) VALUES({','.join(['?']*len(vals))})", vals)
                self._save_children(conn, cid, b)
                audit(conn, u["id"], "candidate_create", readable)
                conn.commit()
                return self._json(201, {"candidate": candidate_detail(conn, cid)})
            finally:
                conn.close()
        m = re.match(r"^/api/candidates/([^/]+)$", path)
        if m and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                d = candidate_detail(conn, m.group(1))
                if not d:
                    return self._json(404, {"error": "Candidate not found"})
                if not authmod.can_access_candidate(u, d["candidate"]["id"]):
                    return self._json(403, {"error": "Forbidden"})
                return self._json(200, d)
            finally:
                conn.close()
        if m and method in ("PUT", "PATCH"):
            u = self._require("admin", "candidate")
            if not u:
                return
            b = self._body()
            conn = get_conn()
            try:
                d = candidate_detail(conn, m.group(1))
                if not d:
                    return self._json(404, {"error": "Candidate not found"})
                if not authmod.can_access_candidate(u, d["candidate"]["id"]):
                    return self._json(403, {"error": "Forbidden"})
                try:
                    data = sanitize_candidate_payload(b)
                except ValueError as e:
                    return self._json(400, {"error": str(e)})
                if data:
                    sets = ", ".join([f"{k}=?" for k in data.keys()])
                    conn.execute(f"UPDATE candidates SET {sets}, updated_at=? WHERE id=?", list(data.values()) + [now_iso(), d["candidate"]["id"]])
                if any(k in b for k in ["education", "work", "skills", "projects", "certifications", "languages", "additional_experience", "additional_info", "preferences"]):
                    self._save_children(conn, d["candidate"]["id"], b)
                audit(conn, u["id"], "candidate_update", d["candidate"]["readable_id"])
                conn.commit()
                return self._json(200, {"candidate": candidate_detail(conn, d["candidate"]["id"])})
            finally:
                conn.close()
        if m and method == "DELETE":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                d = candidate_detail(conn, m.group(1))
                if not d:
                    return self._json(404, {"error": "Candidate not found"})
                conn.execute("DELETE FROM candidates WHERE id=?", (d["candidate"]["id"],))
                audit(conn, u["id"], "candidate_delete", d["candidate"]["readable_id"])
                conn.commit()
                return self._json(200, {"ok": True})
            finally:
                conn.close()

        # CV
        if path == "/api/cv/generate" and method == "POST":
            u = self._require("admin", "candidate")
            if not u:
                return
            b = self._body()
            cid = b.get("candidate_id") or b.get("candidate_readable_id") or ""
            if not cid:
                return self._json(400, {"error": "candidate_id required"})
            conn = get_conn()
            try:
                d = candidate_detail(conn, cid)
                if not d:
                    return self._json(404, {"error": "Candidate not found"})
                if not authmod.can_access_candidate(u, d["candidate"]["id"]):
                    return self._json(403, {"error": "Forbidden"})
            finally:
                conn.close()
            res = cvmod.save_cv(d["candidate"]["id"], b.get("template", "classic"), b.get("sections") or [])
            if not res:
                return self._json(404, {"error": "Candidate not found"})
            return self._json(200, res)
        if path == "/api/cv/ai-improve" and method == "POST":
            u = self._require("admin", "candidate")
            if not u:
                return
            b = self._body()
            text, mode = cvmod.ai_improve(b.get("text", ""), b.get("kind", "summary"))
            return self._json(200, {"text": text, "mode": mode})
        m = re.match(r"^/api/cv/download/([^/]+)$", path)
        if m and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                r = conn.execute("SELECT * FROM cv_records WHERE id=?", (m.group(1),)).fetchone()
                if not r:
                    return self._json(404, {"error": "CV not found"})
                if not authmod.can_access_candidate(u, r["candidate_id"]):
                    return self._json(403, {"error": "Forbidden"})
                fpath = r["file_path"]
                if not os.path.exists(fpath):
                    return self._json(404, {"error": "File missing"})
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Disposition", f'attachment; filename="cv.pdf"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            finally:
                conn.close()

        # Providers / Settings
        if path == "/api/providers" and method == "GET":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                rows = conn.execute("SELECT * FROM provider_configs ORDER BY display_name").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    try:
                        creds = json.loads(decrypt_text(d["credentials_enc"]) or "{}")
                    except Exception:
                        creds = {}
                    d["credentials_masked"] = {k: mask_secret(str(v)) for k, v in creds.items()}
                    d.pop("credentials_enc", None)
                    out.append(d)
                return self._json(200, {"providers": out})
            finally:
                conn.close()
        m = re.match(r"^/api/providers/([^/]+)$", path)
        if m and method == "PUT":
            u = self._require("admin")
            if not u:
                return
            b = self._body()
            conn = get_conn()
            try:
                r = conn.execute("SELECT * FROM provider_configs WHERE provider=?", (m.group(1),)).fetchone()
                if not r:
                    return self._json(404, {"error": "Provider not found"})
                if "enabled" in b:
                    conn.execute("UPDATE provider_configs SET enabled=?, updated_at=? WHERE provider=?",
                                 (1 if b["enabled"] else 0, now_iso(), m.group(1)))
                if "credentials" in b and isinstance(b["credentials"], dict):
                    # merge: keep existing for empty values
                    try:
                        existing = json.loads(decrypt_text(r["credentials_enc"]) or "{}")
                    except Exception:
                        existing = {}
                    for k, v in b["credentials"].items():
                        if v not in (None, ""):
                            existing[k] = str(v)
                    conn.execute("UPDATE provider_configs SET credentials_enc=?, updated_at=? WHERE provider=?",
                                 (encrypt_text(json.dumps(existing)), now_iso(), m.group(1)))
                if "config" in b and isinstance(b["config"], dict):
                    try:
                        cfg = json.loads(r["config_json"] or "{}")
                    except Exception:
                        cfg = {}
                    cfg.update(b["config"])
                    conn.execute("UPDATE provider_configs SET config_json=?, updated_at=? WHERE provider=?",
                                 (json.dumps(cfg), now_iso(), m.group(1)))
                audit(conn, u["id"], "provider_update", m.group(1))
                conn.commit()
                return self._json(200, {"ok": True})
            finally:
                conn.close()
        if m and method == "DELETE":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                conn.execute("UPDATE provider_configs SET credentials_enc='', enabled=0, status='disconnected', updated_at=? WHERE provider=?",
                             (now_iso(), m.group(1)))
                audit(conn, u["id"], "provider_remove_creds", m.group(1))
                conn.commit()
                return self._json(200, {"ok": True})
            finally:
                conn.close()
        m = re.match(r"^/api/providers/([^/]+)/test$", path)
        if m and method == "POST":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                r = conn.execute("SELECT * FROM provider_configs WHERE provider=?", (m.group(1),)).fetchone()
                if not r:
                    return self._json(404, {"error": "Provider not found"})
                try:
                    creds = json.loads(decrypt_text(r["credentials_enc"]) or "{}")
                except Exception:
                    creds = {}
                try:
                    config = json.loads(r["config_json"] or "{}")
                except Exception:
                    config = {}
                cls = REGISTRY.get(m.group(1))
                if not cls:
                    return self._json(404, {"error": "Provider adapter missing"})
                res = cls(creds, config).test_connection()
                if res.ok:
                    conn.execute("UPDATE provider_configs SET status='connected', last_success_at=?, last_error=NULL, usage_json=? WHERE provider=?",
                                 (now_iso(), json.dumps(res.usage), m.group(1)))
                else:
                    conn.execute("UPDATE provider_configs SET status='error', last_error=?, last_error_at=? WHERE provider=?",
                                 (res.error[:1000], now_iso(), m.group(1)))
                conn.commit()
                return self._json(200, {"ok": res.ok, "error": res.error, "usage": res.usage})
            finally:
                conn.close()

        # Agent search
        if path == "/api/agent/search" and method == "POST":
            u = self._require("admin", "candidate")
            if not u:
                return
            b = self._body()
            cid = (b.get("candidate_id") or "").strip()
            if not cid:
                return self._json(400, {"error": "Candidate ID required (e.g. USR-000001)"})
            # candidate role can only search self
            if u["role"] == "candidate":
                conn = get_conn()
                try:
                    d = candidate_detail(conn, u["candidate_id"])
                    if d and cid not in (d["candidate"]["readable_id"], d["candidate"]["id"]):
                        return self._json(403, {"error": "Forbidden"})
                finally:
                    conn.close()
            verified_only = bool(b.get("verified_only", False))
            res = agentmod.run_search(cid, u, limit_per_provider=int(b.get("limit", 10)), force=bool(b.get("force", False)))
            if not res.get("ok"):
                return self._json(404, res)
            if verified_only:
                # Opt-in filter for users who only want confirmed-live vacancies.
                # Nothing is hidden silently: the API always reports both totals.
                jobs = res.get("jobs") or []
                kept = [j for j in jobs if j.get("verification_status") == "VERIFIED"]
                res["jobs"] = kept
                res["filtered"] = {"verified_only": True,
                                   "shown": len(kept),
                                   "hidden": len(jobs) - len(kept)}
            return self._json(200, res)

        # Jobs
        if path == "/api/jobs" and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                status = (qs.get("status", [""])[0] or "").strip().upper()
                verified_only = (qs.get("verified_only", ["0"])[0] or "0") in ("1", "true", "yes")
                uniq = (qs.get("unique", ["1"])[0] or "1") not in ("0", "false", "no")
                sql = "SELECT * FROM jobs WHERE 1=1"
                args = []
                if status:
                    sql += " AND verification_status=?"
                    args.append(status)
                if verified_only:
                    sql += " AND verification_status='VERIFIED'"
                sql += " ORDER BY last_retrieved DESC LIMIT 500"
                rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
                if uniq:
                    rows = dedupe_presented(rows)
                return self._json(200, {"jobs": rows, "count": len(rows)})
            finally:
                conn.close()
        m = re.match(r"^/api/jobs/([^/]+)$", path)
        if m and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                r = conn.execute("SELECT * FROM jobs WHERE id=? OR readable_id=?", (m.group(1), m.group(1))).fetchone()
                if not r:
                    return self._json(404, {"error": "Job not found"})
                return self._json(200, {"job": dict(r)})
            finally:
                conn.close()
        m = re.match(r"^/api/jobs/([^/]+)/verify$", path)
        if m and method == "POST":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                r = conn.execute("SELECT * FROM jobs WHERE id=? OR readable_id=?", (m.group(1), m.group(1))).fetchone()
                if not r:
                    return self._json(404, {"error": "Job not found"})
                from .verification import verify_job
                status, evidence = verify_job(dict(r))
                conn.execute("UPDATE jobs SET verification_status=?, verification_evidence=?, last_verified=? WHERE id=?",
                             (status, evidence[:2000], now_iso(), r["id"]))
                conn.execute("INSERT INTO verification_records(id,job_id,checked_at,status,evidence) VALUES(?,?,?,?,?)",
                             (new_uuid(), r["id"], now_iso(), status, evidence[:2000]))
                conn.commit()
                return self._json(200, {"status": status, "evidence": evidence})
            finally:
                conn.close()

        # Searches
        if path == "/api/searches" and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                if u["role"] == "candidate":
                    rows = conn.execute("SELECT s.*, c.readable_id FROM job_searches s JOIN candidates c ON c.id=s.candidate_id WHERE s.candidate_id=? ORDER BY s.search_date DESC", (u["candidate_id"],)).fetchall()
                else:
                    rows = conn.execute("SELECT s.*, c.readable_id FROM job_searches s JOIN candidates c ON c.id=s.candidate_id ORDER BY s.search_date DESC LIMIT 200").fetchall()
                return self._json(200, {"searches": [dict(r) for r in rows]})
            finally:
                conn.close()
        m = re.match(r"^/api/searches/([^/]+)$", path)
        if m and method == "GET":
            u = self._require("admin", "candidate")
            if not u:
                return
            conn = get_conn()
            try:
                s = conn.execute("SELECT * FROM job_searches WHERE id=?", (m.group(1),)).fetchone()
                if not s:
                    return self._json(404, {"error": "Search not found"})
                if u["role"] == "candidate" and s["candidate_id"] != u["candidate_id"]:
                    return self._json(403, {"error": "Forbidden"})
                jobs = [dict(r) for r in conn.execute("SELECT j.* FROM jobs j JOIN search_results sr ON sr.job_id=j.id WHERE sr.search_id=?", (s["id"],))]
                return self._json(200, {"search": dict(s), "jobs": jobs})
            finally:
                conn.close()

        # Users (admin)
        if path == "/api/users" and method == "GET":
            u = self._require("admin")
            if not u:
                return
            conn = get_conn()
            try:
                rows = conn.execute("SELECT id,email,full_name,role,candidate_id,is_active,created_at FROM users ORDER BY created_at DESC").fetchall()
                return self._json(200, {"users": [dict(r) for r in rows]})
            finally:
                conn.close()
        if path == "/api/users" and method == "POST":
            u = self._require("admin")
            if not u:
                return
            b = self._body()
            email = (b.get("email") or "").strip().lower()
            pw = b.get("password") or ""
            role = b.get("role") or "candidate"
            if not email or not pw or role not in ("admin", "candidate"):
                return self._json(400, {"error": "email, password and valid role required"})
            conn = get_conn()
            try:
                if conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                    return self._json(409, {"error": "Email already exists"})
                cid = b.get("candidate_id")
                if role == "candidate" and cid:
                    d = candidate_detail(conn, cid)
                    if not d:
                        return self._json(404, {"error": "Candidate not found"})
                    cid = d["candidate"]["id"]
                conn.execute("INSERT INTO users(id,email,password_hash,full_name,role,candidate_id,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                             (new_uuid(), email, hash_password(pw), b.get("full_name") or email, role, cid, 1, now_iso(), now_iso()))
                conn.commit()
                return self._json(201, {"ok": True})
            finally:
                conn.close()

        return self._json(404, {"error": "Not found"})

    def _save_children(self, conn, cid, b):
        if "education" in b:
            upsert_child(conn, "education", cid, b["education"], ["degree", "institution", "field", "start_date", "grad_date", "expected_grad", "grade", "achievements"])
        if "work" in b:
            items = b["work"]
            conn.execute("DELETE FROM work_experience WHERE candidate_id=?", (cid,))
            for i, it in enumerate(items or []):
                conn.execute("INSERT INTO work_experience(id,candidate_id,job_title,company,employment_type,start_date,end_date,currently_working,responsibilities,achievements,technologies,sort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                             (new_uuid(), cid, str(it.get("job_title", "")), str(it.get("company", "")), str(it.get("employment_type", "")),
                              str(it.get("start_date", "")), str(it.get("end_date", "")), 1 if it.get("currently_working") else 0,
                              str(it.get("responsibilities", "")), str(it.get("achievements", "")), str(it.get("technologies", "")), i))
        if "skills" in b:
            upsert_child(conn, "skills", cid, b["skills"], ["category", "name"])
        if "projects" in b:
            upsert_child(conn, "projects", cid, b["projects"], ["name", "description", "role", "technologies", "outcomes", "url"])
        if "certifications" in b:
            upsert_child(conn, "certifications", cid, b["certifications"], ["name", "issuer", "issue_date", "credential_id", "credential_url"])
        if "languages" in b:
            upsert_child(conn, "languages", cid, b["languages"], ["name", "proficiency"])
        if "additional_experience" in b:
            upsert_child(conn, "additional_experience", cid, b["additional_experience"], ["kind", "title", "organization", "start_date", "end_date", "description"])
        if "additional_info" in b:
            upsert_child(conn, "additional_info", cid, b["additional_info"], ["kind", "title", "description"])
        if "preferences" in b and isinstance(b["preferences"], dict):
            p = b["preferences"]
            fields = ["job_titles", "industries", "locations", "work_arrangement", "employment_type", "experience_level", "expected_salary", "availability_date", "notice_period", "work_authorization"]
            conn.execute("DELETE FROM preferences WHERE candidate_id=?", (cid,))
            conn.execute(f"INSERT INTO preferences(id,candidate_id,{','.join(fields)}) VALUES({','.join(['?']*(len(fields)+2))})",
                         [new_uuid(), cid] + [str(p.get(f, "") or "") for f in fields])

    def _serve_file(self, name):
        name = name.lstrip("/")
        fpath = os.path.join(FRONTEND_DIR, name)
        if not os.path.exists(fpath) or os.path.isdir(fpath):
            fpath = os.path.join(FRONTEND_DIR, "index.html")
        ext = os.path.splitext(fpath)[1]
        ctype = {"html": "text/html", "js": "application/javascript", "css": "text/css"}.get(ext[1:], "text/plain")
        with open(fpath, "rb") as f:
            data = f.read()
        self._send(200, data, ctype)

def run(host="0.0.0.0", port=8000):
    init_db()
    seed_admin()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Serving on http://{host}:{port}")
    server.serve_forever()
