#!/usr/bin/env python3
"""Seed the database with demo CRM records.

IMPORTANT: this only inserts *fictional demo candidates* so the UI can be
explored. It does NOT insert job listings and does NOT fabricate API
responses — job data only ever comes from live provider APIs you configure.

    python3 seed.py
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from backend.db import get_conn, init_db, now_iso, new_uuid, next_readable_id  # noqa: E402
from backend.crypto import hash_password  # noqa: E402


def insert_candidate(conn, data, children):
    cid = new_uuid()
    readable = next_readable_id(conn, "USR", "candidate")
    cols = ["id", "readable_id", "full_name", "professional_title", "email", "phone", "city", "country",
            "summary", "years_experience", "main_expertise", "career_objective", "strengths",
            "linkedin", "github", "portfolio", "created_at", "updated_at"]
    vals = [cid, readable] + [data.get(c, "") for c in cols[2:-2]] + [now_iso(), now_iso()]
    conn.execute(f"INSERT INTO candidates({','.join(cols)}) VALUES({','.join(['?'] * len(vals))})", vals)

    for i, e in enumerate(children.get("education", [])):
        conn.execute("INSERT INTO education(id,candidate_id,degree,institution,field,start_date,grad_date,expected_grad,grade,achievements,sort) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (new_uuid(), cid, e.get("degree", ""), e.get("institution", ""), e.get("field", ""),
                      e.get("start_date", ""), e.get("grad_date", ""), e.get("expected_grad", ""),
                      e.get("grade", ""), e.get("achievements", ""), i))
    for i, w in enumerate(children.get("work", [])):
        conn.execute("INSERT INTO work_experience(id,candidate_id,job_title,company,employment_type,start_date,end_date,currently_working,responsibilities,achievements,technologies,sort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (new_uuid(), cid, w.get("job_title", ""), w.get("company", ""), w.get("employment_type", ""),
                      w.get("start_date", ""), w.get("end_date", ""), 1 if w.get("currently_working") else 0,
                      w.get("responsibilities", ""), w.get("achievements", ""), w.get("technologies", ""), i))
    for i, s in enumerate(children.get("skills", [])):
        conn.execute("INSERT INTO skills(id,candidate_id,category,name,sort) VALUES(?,?,?,?,?)",
                     (new_uuid(), cid, s.get("category", "Technical"), s.get("name", ""), i))
    for i, pr in enumerate(children.get("projects", [])):
        conn.execute("INSERT INTO projects(id,candidate_id,name,description,role,technologies,outcomes,url,sort) VALUES(?,?,?,?,?,?,?,?,?)",
                     (new_uuid(), cid, pr.get("name", ""), pr.get("description", ""), pr.get("role", ""),
                      pr.get("technologies", ""), pr.get("outcomes", ""), pr.get("url", ""), i))
    for i, c in enumerate(children.get("certifications", [])):
        conn.execute("INSERT INTO certifications(id,candidate_id,name,issuer,issue_date,credential_id,credential_url,sort) VALUES(?,?,?,?,?,?,?,?)",
                     (new_uuid(), cid, c.get("name", ""), c.get("issuer", ""), c.get("issue_date", ""),
                      c.get("credential_id", ""), c.get("credential_url", ""), i))
    for i, l in enumerate(children.get("languages", [])):
        conn.execute("INSERT INTO languages(id,candidate_id,name,proficiency,sort) VALUES(?,?,?,?,?)",
                     (new_uuid(), cid, l.get("name", ""), l.get("proficiency", ""), i))
    p = children.get("preferences")
    if p:
        conn.execute("INSERT INTO preferences(id,candidate_id,job_titles,industries,locations,work_arrangement,"
                     "employment_type,experience_level,expected_salary,availability_date,notice_period,work_authorization) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                     (new_uuid(), cid, p.get("job_titles", ""), p.get("industries", ""), p.get("locations", ""),
                      p.get("work_arrangement", ""), p.get("employment_type", ""), p.get("experience_level", ""),
                      p.get("expected_salary", ""), p.get("availability_date", ""), p.get("notice_period", ""),
                      p.get("work_authorization", "")))
    conn.commit()
    return readable, cid


def main():
    init_db()
    conn = get_conn()
    existing = conn.execute("SELECT COUNT(*) c FROM candidates").fetchone()["c"]
    if existing:
        print(f"Database already has {existing} candidate(s); skipping seed to avoid duplicates.")
    else:
        r1, cid1 = insert_candidate(conn, {
            "full_name": "Demo Candidate (Experienced)",
            "professional_title": "Backend Software Engineer",
            "email": "demo.experienced@example.com",
            "phone": "+92-300-0000001",
            "city": "Lahore",
            "country": "Pakistan",
            "summary": "Backend engineer focused on Python services and relational data modelling.",
            "years_experience": "4",
            "main_expertise": "Backend Engineering",
            "career_objective": "Deepen distributed-systems experience in a product team.",
            "strengths": "Systems thinking, clear written communication",
            "linkedin": "https://www.linkedin.com/in/example",
            "github": "https://github.com/example",
        }, {
            "education": [{"degree": "BS Computer Science", "institution": "Example University",
                           "field": "Computer Science", "start_date": "2016-09",
                           "grad_date": "2020-06", "grade": "3.7 CGPA"}],
            "work": [{"job_title": "Software Engineer", "company": "Example Systems",
                      "employment_type": "Full-time", "start_date": "2020-07", "end_date": "2024-01",
                      "responsibilities": "Built REST services and internal tooling.",
                      "achievements": "Cut reporting latency by 40%.",
                      "technologies": "Python, PostgreSQL, Docker"}],
            "skills": [{"category": "Technical", "name": "Python"}, {"category": "Technical", "name": "PostgreSQL"},
                       {"category": "Technical", "name": "REST APIs"}, {"category": "Tools", "name": "Docker"},
                       {"category": "Soft", "name": "Written communication"}],
            "projects": [{"name": "Inventory API", "description": "REST API for warehouse stock tracking.",
                          "role": "Backend developer", "technologies": "Python, SQLite",
                          "outcomes": "Used by 3 internal teams"}],
            "certifications": [{"name": "Example Cloud Practitioner", "issuer": "Example Cloud",
                                "issue_date": "2023-05"}],
            "languages": [{"name": "English", "proficiency": "Professional"},
                          {"name": "Urdu", "proficiency": "Native"}],
            "preferences": {"job_titles": "Backend Engineer, Software Engineer",
                            "industries": "SaaS, Fintech", "locations": "Lahore",
                            "work_arrangement": "Hybrid", "employment_type": "Full-time",
                            "experience_level": "Mid-level", "expected_salary": "Negotiable",
                            "notice_period": "30 days", "work_authorization": "Pakistani citizen"},
        })

        r2, cid2 = insert_candidate(conn, {
            "full_name": "Demo Candidate (Fresh Graduate)",
            "professional_title": "Junior Data Analyst",
            "email": "demo.fresh@example.com",
            "phone": "+92-300-0000002",
            "city": "Islamabad",
            "country": "Pakistan",
            "summary": "CS graduate focused on data analysis and dashboarding. No professional work experience yet.",
            "years_experience": "0",
            "main_expertise": "Data Analysis",
            "career_objective": "Start a junior analytics role.",
            "strengths": "Fast learner",
        }, {
            "education": [{"degree": "BS Computer Science", "institution": "Example Institute",
                           "field": "Computer Science", "start_date": "2020-09",
                           "grad_date": "2024-06", "grade": "3.6 CGPA",
                           "achievements": "Dean's list (2 semesters)"}],
            "work": [],   # fresh graduate: no work experience required
            "skills": [{"category": "Technical", "name": "Python"}, {"category": "Technical", "name": "SQL"},
                       {"category": "Tools", "name": "Power BI"}, {"category": "Tools", "name": "Excel"}],
            "projects": [{"name": "Retail Sales Dashboard",
                          "description": "Interactive dashboard over a 50k-row public dataset.",
                          "role": "Solo project", "technologies": "Power BI, SQL",
                          "outcomes": "Identified 3 seasonal sales patterns"}],
            "certifications": [{"name": "Data Analytics Fundamentals", "issuer": "Example Academy"}],
            "languages": [{"name": "English", "proficiency": "Fluent"}],
            "preferences": {"job_titles": "Data Analyst, Business Analyst",
                            "locations": "Islamabad, Lahore", "work_arrangement": "Hybrid",
                            "employment_type": "Full-time", "experience_level": "Entry level"},
        })
        print(f"Created candidate {r1} (experienced) and {r2} (fresh graduate).")
        # optional candidate login accounts (only if not already present)
        for email, readable, pw in [("demo.experienced@example.com", r1, "Candidate123!"),
                                    ("demo.fresh@example.com", r2, "Candidate123!")]:
            if not conn.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                cid = conn.execute("SELECT id FROM candidates WHERE readable_id=?", (readable,)).fetchone()["id"]
                conn.execute("INSERT INTO users(id,email,password_hash,full_name,role,candidate_id,is_active,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                             (new_uuid(), email, hash_password(pw), readable, "candidate", cid, 1, now_iso(), now_iso()))
        conn.commit()
        print("Demo candidate logins: demo.experienced@example.com / demo.fresh@example.com — password Candidate123!")

    print("\nProviders: all start disabled. Enable + configure them under Settings → API Integrations,")
    print("then test the connection before running a job search.")
    conn.close()


if __name__ == "__main__":
    main()
