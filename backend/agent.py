"""AI job-search agent: candidate analysis + search orchestration + dedupe + cache."""
import json, os, hashlib, re
from datetime import datetime, timedelta, timezone
from .db import get_conn, now_iso, new_uuid, next_readable_id, audit
from .providers import REGISTRY
from .crypto import decrypt_text
from .verification import verify_job
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

CACHE_HOURS = int(os.environ.get("SEARCH_CACHE_HOURS", "24"))

def normalize_url(u):
    if not u:
        return ""
    try:
        p = urlparse(u.strip())
        qs = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k not in ("fbclid", "gclid")]
        return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", urlencode(qs), ""))
    except Exception:
        return (u or "").strip().lower()

def dedupe_key(job):
    """Primary key used when a job only offers one signal (external id > URL > title/company/location)."""
    keys = dedupe_keys(job)
    return keys[0] if keys else "unknown"

# Hosts that only aggregate/redirect to somebody else's vacancy. Two URLs on
# different *real* employer hosts mean two different postings even if the title
# matches, so the host is part of the URL identity.
AGGREGATOR_HOSTS = {
    "jooble.org", "adzuna.com", "adzuna.co.uk", "careerjet.com", "indeed.com",
    "linkedin.com", "glassdoor.com", "rapidapi.com", "jsearch.p.rapidapi.com",
    "remotive.com", "skillzdunya.com",
}

def _host(url):
    try:
        h = urlparse(url or "").netloc.lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""

def _norm_text(v):
    return re.sub(r"\s+", " ", (v or "").lower().strip())

def dedupe_keys(job):
    """Identity signals for a listing.

    IMPORTANT: an external ID is only unique *within* its provider. Two different
    sites routinely hand out the same numeric id (Jooble "111" and Adzuna "111"
    are unrelated vacancies), so an external id is never a cross-provider match.
    URL matches are host-scoped for the same reason.
    """
    keys = []
    provider = (job.get("source_provider") or "").strip().lower()
    ext = (job.get("external_id") or "").strip()
    if ext:
        keys.append(f"ext:{provider}:{ext.lower()}")

    app = normalize_url(job.get("application_url") or job.get("listing_url") or "")
    if app:
        keys.append(f"url:{app}")
        host = _host(app)
        if host and host not in AGGREGATOR_HOSTS:
            # Same employer-hosted posting, possibly reached via another feed.
            keys.append(f"hosturl:{host}:{urlparse(app).path.rstrip('/').lower()}")

    title, company, loc = _norm_text(job.get("title")), _norm_text(job.get("company")), _norm_text(job.get("location"))
    if title and company and loc:
        keys.append(f"tcl:{title}|{company}|{loc}")
    if title and company:
        # USEFUL fallback for feeds that omit or format location differently.
        keys.append(f"tc:{title}|{company}")
    return keys

def is_same_vacancy(a, b):
    """Guard against merging unrelated roles that merely share a key.

    A merge is only allowed when the two listings do not contradict each other on
    the fields that identify a vacancy. Prevents 'Data Scientist' and 'Junior
    Software Developer' collapsing into one record just because both lack a
    location (which would otherwise produce an identical title+company key).
    """
    t1, t2 = _norm_text(a.get("title")), _norm_text(b.get("title"))
    if t1 and t2 and t1 != t2:
        return False
    c1, c2 = _norm_text(a.get("company")), _norm_text(b.get("company"))
    if c1 and c2 and c1 != c2:
        return False
    l1, l2 = _norm_text(a.get("location")), _norm_text(b.get("location"))
    if l1 and l2 and l1 != l2:
        return False
    return True

def analyze_candidate(candidate, education, work, skills, prefs):
    """Derive search queries from CRM data only. Never invents qualifications."""
    titles = []
    if prefs and prefs.get("job_titles"):
        titles += [t.strip() for t in prefs["job_titles"].split(",") if t.strip()]
    if candidate.get("professional_title"):
        titles.append(candidate["professional_title"])
    for w in work:
        if w.get("job_title"):
            titles.append(w["job_title"])
    titles = list(dict.fromkeys(titles))[:5]
    skill_names = [s["name"] for s in skills if s.get("name")][:10]
    location = ""
    if prefs and prefs.get("locations"):
        location = prefs["locations"].split(",")[0].strip()
    elif candidate.get("city"):
        location = candidate["city"]
    country = candidate.get("country") or ""
    arrangement = (prefs.get("work_arrangement") or "") if prefs else ""
    queries = []
    if titles:
        queries.append(titles[0])
    if skill_names:
        queries.append(", ".join(skill_names[:3]))
    if candidate.get("main_expertise"):
        queries.append(candidate["main_expertise"])
    if not queries:
        queries.append("general")
    missing = []
    if not titles:
        missing.append("job title / professional title")
    if not skill_names and not candidate.get("main_expertise"):
        missing.append("skills or main expertise")
    if not location and not country:
        missing.append("location")
    return {"titles": titles, "skills": skill_names, "location": location, "country": country,
            "arrangement": arrangement, "queries": queries, "missing": missing}

def get_candidate_bundle(candidate_id):
    conn = get_conn()
    try:
        c = conn.execute("SELECT * FROM candidates WHERE readable_id=? OR id=?", (candidate_id, candidate_id)).fetchone()
        if not c:
            return None
        c = dict(c)
        cid = c["id"]
        edu = [dict(r) for r in conn.execute("SELECT * FROM education WHERE candidate_id=? ORDER BY sort", (cid,))]
        work = [dict(r) for r in conn.execute("SELECT * FROM work_experience WHERE candidate_id=? ORDER BY sort", (cid,))]
        skills = [dict(r) for r in conn.execute("SELECT * FROM skills WHERE candidate_id=? ORDER BY sort", (cid,))]
        prefs_row = conn.execute("SELECT * FROM preferences WHERE candidate_id=?", (cid,)).fetchone()
        prefs = dict(prefs_row) if prefs_row else None
        return {"candidate": c, "education": edu, "work": work, "skills": skills, "prefs": prefs}
    finally:
        conn.close()

def enabled_providers():
    conn = get_conn()
    try:
        rows = conn.execute("SELECT * FROM provider_configs WHERE enabled=1").fetchall()
        out = []
        for r in rows:
            creds = {}
            try:
                creds = json.loads(decrypt_text(r["credentials_enc"]) or "{}")
            except Exception:
                creds = {}
            try:
                config = json.loads(r["config_json"] or "{}")
            except Exception:
                config = {}
            cls = REGISTRY.get(r["provider"])
            if cls:
                out.append({"provider": r["provider"], "instance": cls(creds, config), "config_id": r["id"]})
        return out
    finally:
        conn.close()

def run_search(candidate_readable_id, user, limit_per_provider=10, force=False):
    bundle = get_candidate_bundle(candidate_readable_id)
    if not bundle:
        return {"ok": False, "error": f"Candidate ID '{candidate_readable_id}' not found."}
    analysis = analyze_candidate(bundle["candidate"], bundle["education"], bundle["work"], bundle["skills"], bundle["prefs"])
    criteria = {"queries": analysis["queries"], "location": analysis["location"], "country": analysis["country"],
                "arrangement": analysis["arrangement"], "titles": analysis["titles"], "skills": analysis["skills"]}
    # Cache check
    conn = get_conn()
    try:
        if not force:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=CACHE_HOURS)).isoformat()
            recent = conn.execute(
                "SELECT * FROM job_searches WHERE candidate_id=? AND search_date>=? AND status='completed' ORDER BY search_date DESC LIMIT 1",
                (bundle["candidate"]["id"], cutoff)).fetchone()
            if recent:
                try:
                    rc = json.loads(recent["criteria_json"] or "{}")
                    if rc.get("queries") == criteria["queries"] and rc.get("location") == criteria["location"]:
                        job_ids = [r["job_id"] for r in conn.execute("SELECT job_id FROM search_results WHERE search_id=?", (recent["id"],))]
                        jobs = []
                        for jid in job_ids:
                            j = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
                            if j:
                                jobs.append(dict(j))
                        # Recompute status breakdown from the stored listings so the cached
                        # response has exactly the same shape as a fresh search.
                        statuses = [j.get("verification_status") for j in jobs]
                        counts = {
                            "retrieved": len(jobs),
                            "verified": statuses.count("VERIFIED"),
                            "uncertain": statuses.count("UNCERTAIN"),
                            "expired": statuses.count("EXPIRED"),
                        }
                        return {"ok": True, "cached": True, "search_id": recent["id"], "analysis": analysis,
                                "jobs": jobs, "providers_used": json.loads(recent["providers_json"] or "[]"),
                                "providers_ok": json.loads(recent["providers_json"] or "[]"),
                                "queries_used": rc.get("queries", []),
                                "provider_errors": {}, "counts": counts,
                                "note": f"Cached results from {recent['search_date']} (within {CACHE_HOURS}h). Use force=true to re-run."}
                except Exception:
                    pass
    finally:
        conn.close()

    providers = enabled_providers()
    providers_used = []
    providers_ok = []
    errors = {}
    raw_jobs = []
    # Search every provider with up to MAX_QUERIES of the candidate's real queries,
    # stopping per provider once it has returned enough listings. More queries means
    # better coverage of a candidate's actual titles/skills, not invented ones.
    MAX_QUERIES = max(1, int(os.environ.get("AGENT_MAX_QUERIES", "3")))
    queries = analysis["queries"][:MAX_QUERIES] or ["general"]

    for p in providers:
        got = 0
        provider_failed = None
        for q in queries:
            if got >= limit_per_provider:
                break
            try:
                res = p["instance"].search(q, location=analysis["location"], limit=limit_per_provider - got)
            except Exception as e:
                provider_failed = str(e)[:500]
                break
            if not res.ok:
                provider_failed = res.error
                break
            for j in (res.jobs or []):
                j["source_provider"] = p["provider"]
                raw_jobs.append(j)
            got += len(res.jobs or [])
            conn = get_conn()
            try:
                conn.execute("UPDATE provider_configs SET status='connected', last_success_at=?, "
                             "last_error=NULL, usage_json=? WHERE provider=?",
                             (now_iso(), json.dumps(res.usage), p["provider"]))
                conn.commit()
            finally:
                conn.close()

        providers_used.append(p["provider"])
        if got > 0 or provider_failed is None:
            providers_ok.append(p["provider"])
        if provider_failed is not None:
            errors[p["provider"]] = provider_failed
            conn = get_conn()
            try:
                conn.execute("UPDATE provider_configs SET status='error', last_error=?, last_error_at=? WHERE provider=?",
                             (str(provider_failed)[:1000], now_iso(), p["provider"]))
                conn.commit()
            finally:
                conn.close()

    # Best-effort detail retrieval for listings that arrived without a description
    # (bounded, and a detail failure never invalidates the listing).
    DETAIL_LIMIT = int(os.environ.get("DETAIL_ENRICH_LIMIT", "8"))
    enriched = 0
    for j in raw_jobs:
        if enriched >= DETAIL_LIMIT:
            break
        if j.get("description"):
            continue
        provider = j.get("source_provider")
        inst = next((p["instance"] for p in providers if p["provider"] == provider), None)
        if inst is not None and hasattr(inst, "fetch_detail"):
            try:
                j.update(inst.fetch_detail(j) or {})
                enriched += 1
            except Exception:
                pass

    # Dedupe: cluster listings that share ANY identity signal (external id, URL, title+company+location)
    clusters = []          # [{"keys": set(), "job": normalized_job}]
    key_index = {}         # key -> cluster index
    for j in raw_jobs:
        keys = dedupe_keys(j)
        matched = None
        for k in keys:
            if k in key_index:
                candidate_idx = key_index[k]
                # Only merge if the two listings agree they are the same vacancy.
                if is_same_vacancy(clusters[candidate_idx]["job"], j):
                    matched = candidate_idx
                break
        if matched is None:
            job = dict(j)
            job["_sources"] = sorted({job.get("source_provider")} - {None, ""})
            clusters.append({"keys": set(keys), "job": job})
            idx = len(clusters) - 1
            for k in keys:
                key_index[k] = idx
        else:
            cluster = clusters[matched]
            existing = cluster["job"]
            sources = set(existing.get("_sources") or [])
            if j.get("source_provider"):
                sources.add(j["source_provider"])
            existing["_sources"] = sorted(sources)
            # keep the most complete information available
            for field in ["description", "responsibilities", "qualifications", "skills", "experience_req",
                          "salary", "closing_date", "posting_date", "employment_type", "work_arrangement",
                          "company_website", "application_url", "listing_url"]:
                if not existing.get(field) and j.get(field):
                    existing[field] = j[field]
            for k in keys:
                if k not in cluster["keys"]:
                    cluster["keys"].add(k)
                    key_index[k] = matched
    deduped = [c["job"] for c in clusters]

    # Store jobs + verify (verify only new/changed or stale)
    conn = get_conn()
    stored = []
    try:
        for j in deduped:
            # find existing by external id or normalized url
            existing = None
            if j.get("external_id"):
                existing = conn.execute("SELECT * FROM jobs WHERE external_id=? AND source_provider=?", (j["external_id"], j["source_provider"])).fetchone()
            if not existing:
                # check by title+company+location
                existing = conn.execute("SELECT * FROM jobs WHERE lower(title)=lower(?) AND lower(company)=lower(?) AND lower(location)=lower(?)",
                                        (j.get("title", ""), j.get("company", ""), j.get("location", ""))).fetchone()
            if not existing and j.get("application_url"):
                # check by normalized application URL
                norm = normalize_url(j["application_url"])
                for cand in conn.execute("SELECT * FROM jobs WHERE application_url IS NOT NULL AND application_url<>''"):
                    if normalize_url(cand["application_url"]) == norm:
                        existing = cand
                        break
            sources = j.get("_sources") or [j.get("source_provider")]
            if existing:
                job_id = existing["id"]
                # update most complete fields
                conn.execute("""UPDATE jobs SET description=COALESCE(NULLIF(?,''),description),
                    qualifications=COALESCE(NULLIF(?,''),qualifications), skills=COALESCE(NULLIF(?,''),skills),
                    salary=COALESCE(NULLIF(?,''),salary), closing_date=COALESCE(NULLIF(?,''),closing_date),
                    application_url=COALESCE(NULLIF(?,''),application_url), listing_url=COALESCE(NULLIF(?,''),listing_url),
                    sources_json=?, multi_source=?, last_retrieved=? WHERE id=?""",
                    (j.get("description", ""), j.get("qualifications", ""), j.get("skills", ""), j.get("salary", ""),
                     j.get("closing_date", ""), j.get("application_url", ""), j.get("listing_url", ""),
                     json.dumps(sources), 1 if len(sources) > 1 else 0, now_iso(), job_id))
            else:
                job_id = new_uuid()
                readable = next_readable_id(conn, "JOB", "job")
                conn.execute("""INSERT INTO jobs(id,readable_id,external_id,title,company,company_website,description,
                    responsibilities,qualifications,skills,experience_req,location,country,employment_type,work_arrangement,
                    salary,posting_date,closing_date,source_provider,sources_json,listing_url,application_url,
                    last_retrieved,last_verified,verification_status,verification_evidence,multi_source)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (job_id, readable, j.get("external_id", ""), j.get("title", ""), j.get("company", ""), j.get("company_website", ""),
                     j.get("description", ""), j.get("responsibilities", ""), j.get("qualifications", ""), j.get("skills", ""),
                     j.get("experience_req", ""), j.get("location", ""), j.get("country", ""), j.get("employment_type", ""),
                     j.get("work_arrangement", ""), j.get("salary", ""), j.get("posting_date", ""), j.get("closing_date", ""),
                     j.get("source_provider", ""), json.dumps(sources), j.get("listing_url", ""), j.get("application_url", ""),
                     now_iso(), None, "UNCERTAIN", "", 1 if len(sources) > 1 else 0))
            conn.commit()
            stored.append(job_id)
        # Verify each stored job
        verified = uncertain = expired = 0
        for jid in stored:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            if not row:
                continue
            status, evidence = verify_job(dict(row))
            conn.execute("UPDATE jobs SET verification_status=?, verification_evidence=?, last_verified=? WHERE id=?",
                         (status, evidence[:2000], now_iso(), jid))
            conn.execute("INSERT INTO verification_records(id,job_id,checked_at,status,evidence) VALUES(?,?,?,?,?)",
                         (new_uuid(), jid, now_iso(), status, evidence[:2000]))
            if status == "VERIFIED":
                verified += 1
            elif status == "EXPIRED":
                expired += 1
            else:
                uncertain += 1
        conn.commit()
        search_id = new_uuid()
        conn.execute("""INSERT INTO job_searches(id,candidate_id,search_date,criteria_json,providers_json,
            retrieved,verified,uncertain,expired,status,cached) VALUES(?,?,?,?,?,?,?,?,?,?,0)""",
            (search_id, bundle["candidate"]["id"], now_iso(), json.dumps(criteria), json.dumps(providers_used),
             len(stored), verified, uncertain, expired, "completed"))
        for jid in stored:
            conn.execute("INSERT OR IGNORE INTO search_results(id,search_id,job_id) VALUES(?,?,?)", (new_uuid(), search_id, jid))
        audit(conn, user["id"] if user else None, "job_search", f"{candidate_readable_id} retrieved={len(stored)}")
        conn.commit()
        jobs_out = []
        for jid in stored:
            r = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
            if r:
                jobs_out.append(dict(r))
        return {"ok": True, "cached": False, "search_id": search_id, "analysis": analysis,
                "jobs": jobs_out, "providers_used": providers_used, "providers_ok": providers_ok,
                "queries_used": queries, "provider_errors": errors,
                "counts": {"retrieved": len(stored), "verified": verified, "uncertain": uncertain, "expired": expired}}
    finally:
        conn.close()
