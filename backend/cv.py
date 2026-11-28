"""CV generation: HTML preview + minimal PDF writer (stdlib only)."""
import os, textwrap
from .db import get_conn, now_iso, new_uuid

CV_DIR = os.environ.get("CV_STORAGE_DIR", "data/cvs")

def build_cv_content(candidate, education, work, skills, projects, certs, langs, add_exp, add_info, prefs=None):
    return {
        "candidate": candidate, "education": education, "work": work, "skills": skills,
        "projects": projects, "certifications": certs, "languages": langs,
        "additional_experience": add_exp, "additional_info": add_info,
    }

def get_full_profile(candidate_id):
    conn = get_conn()
    try:
        c = conn.execute("SELECT * FROM candidates WHERE id=? OR readable_id=?", (candidate_id, candidate_id)).fetchone()
        if not c:
            return None
        c = dict(c)
        cid = c["id"]
        def q(sql):
            return [dict(r) for r in conn.execute(sql, (cid,))]
        return build_cv_content(c,
            q("SELECT * FROM education WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM work_experience WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM skills WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM projects WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM certifications WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM languages WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM additional_experience WHERE candidate_id=? ORDER BY sort"),
            q("SELECT * FROM additional_info WHERE candidate_id=? ORDER BY sort"))
    finally:
        conn.close()

def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def render_html(content, sections, template="classic"):
    c = content["candidate"]
    order = sections or ["summary", "education", "work", "skills", "projects", "certifications", "languages", "additional"]
    parts = []
    parts.append(f"<h1>{_esc(c.get('full_name',''))}</h1>")
    parts.append(f"<p class='title'>{_esc(c.get('professional_title',''))}</p>")
    contact = " | ".join([x for x in [c.get("email"), c.get("phone"), c.get("city"), c.get("country"), c.get("linkedin"), c.get("github"), c.get("portfolio")] if x])
    parts.append(f"<p class='contact'>{_esc(contact)}</p>")
    for sec in order:
        if sec == "summary" and c.get("summary"):
            parts.append(f"<h2>Professional Summary</h2><p>{_esc(c['summary'])}</p>")
        elif sec == "education" and content["education"]:
            parts.append("<h2>Education</h2>")
            for e in content["education"]:
                parts.append(f"<p><strong>{_esc(e.get('degree',''))}</strong>, {_esc(e.get('institution',''))} — {_esc(e.get('field',''))} ({_esc(e.get('start_date',''))} – {_esc(e.get('grad_date') or e.get('expected_grad',''))}) {_esc(e.get('grade',''))}</p>")
        elif sec == "work" and content["work"]:
            parts.append("<h2>Work Experience</h2>")
            for w in content["work"]:
                parts.append(f"<p><strong>{_esc(w.get('job_title',''))}</strong>, {_esc(w.get('company',''))} ({_esc(w.get('start_date',''))} – {_esc(w.get('end_date',''))})<br>{_esc(w.get('responsibilities',''))} {_esc(w.get('achievements',''))}</p>")
        elif sec == "skills" and content["skills"]:
            parts.append("<h2>Skills</h2><p>" + ", ".join([f"{_esc(s.get('name',''))}" for s in content["skills"]]) + "</p>")
        elif sec == "projects" and content["projects"]:
            parts.append("<h2>Projects</h2>")
            for p in content["projects"]:
                parts.append(f"<p><strong>{_esc(p.get('name',''))}</strong> — {_esc(p.get('description',''))} [{_esc(p.get('technologies',''))}]</p>")
        elif sec == "certifications" and content["certifications"]:
            parts.append("<h2>Certifications</h2>")
            for x in content["certifications"]:
                parts.append(f"<p>{_esc(x.get('name',''))} — {_esc(x.get('issuer',''))} ({_esc(x.get('issue_date',''))})</p>")
        elif sec == "languages" and content["languages"]:
            parts.append("<h2>Languages</h2><p>" + ", ".join([f"{_esc(l.get('name',''))} ({_esc(l.get('proficiency',''))})" for l in content["languages"]]) + "</p>")
        elif sec == "additional":
            if content["additional_experience"]:
                parts.append("<h2>Additional Experience</h2>")
                for a in content["additional_experience"]:
                    parts.append(f"<p>{_esc(a.get('title',''))} — {_esc(a.get('organization',''))}: {_esc(a.get('description',''))}</p>")
            if content["additional_info"]:
                parts.append("<h2>Additional Information</h2>")
                for a in content["additional_info"]:
                    parts.append(f"<p>{_esc(a.get('title',''))}: {_esc(a.get('description',''))}</p>")
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>CV — {_esc(c.get('full_name',''))}</title>
<style>body{{font-family:Georgia,serif;max-width:800px;margin:40px auto;padding:0 24px;color:#222;line-height:1.5}}
h1{{margin-bottom:2px}} .title{{color:#555;margin-top:0}} .contact{{color:#444;font-size:13px}} h2{{border-bottom:1px solid #999;padding-bottom:4px;margin-top:28px}}</style>
</head><body>{''.join(parts)}</body></html>"""

def _pdf_escape(s):
    return (s or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

def render_pdf(content, sections):
    """Minimal valid PDF with wrapped text lines."""
    c = content["candidate"]
    lines = []
    def add(t, size=11, bold=False):
        for w in textwrap.wrap(t or "", width=95):
            lines.append((w, size, bold))
    add(c.get("full_name", ""), 20, True)
    add(c.get("professional_title", ""), 12)
    add(" | ".join([x for x in [c.get("email"), c.get("phone"), c.get("city"), c.get("country")] if x]), 10)
    lines.append(("", 11, False))
    order = sections or ["summary", "education", "work", "skills", "projects", "certifications", "languages", "additional"]
    for sec in order:
        if sec == "summary" and c.get("summary"):
            add("Professional Summary", 13, True); add(c["summary"])
        elif sec == "education":
            if content["education"]:
                add("Education", 13, True)
                for e in content["education"]:
                    add(f"{e.get('degree','')} — {e.get('institution','')}, {e.get('field','')} ({e.get('start_date','')} - {e.get('grad_date') or e.get('expected_grad','')}) {e.get('grade','')}")
        elif sec == "work":
            if content["work"]:
                add("Work Experience", 13, True)
                for w in content["work"]:
                    add(f"{w.get('job_title','')} @ {w.get('company','')} ({w.get('start_date','')} - {w.get('end_date','')})")
                    add(w.get("responsibilities", ""))
        elif sec == "skills" and content["skills"]:
            add("Skills", 13, True); add(", ".join([s.get("name", "") for s in content["skills"]]))
        elif sec == "projects" and content["projects"]:
            add("Projects", 13, True)
            for p in content["projects"]:
                add(f"{p.get('name','')}: {p.get('description','')}")
        elif sec == "certifications" and content["certifications"]:
            add("Certifications", 13, True)
            for x in content["certifications"]:
                add(f"{x.get('name','')} - {x.get('issuer','')}")
        elif sec == "languages" and content["languages"]:
            add("Languages", 13, True); add(", ".join([f"{l.get('name','')} ({l.get('proficiency','')})" for l in content["languages"]]))
        elif sec == "additional":
            if content["additional_experience"]:
                add("Additional Experience", 13, True)
                for a in content["additional_experience"]:
                    add(f"{a.get('title','')} - {a.get('description','')}")
    # Build PDF
    stream_lines = []
    y = 780
    for text, size, bold in lines:
        if y < 60:
            stream_lines.append("ET\nBT\n/F1 11 Tf\n50 780 Td\nET\nBT\n/F1 11 Tf\n50 780 Td")
            y = 780
        font = "/F2" if bold else "/F1"
        stream_lines.append(f"BT {font} {size} Tf 50 {y} Td ({_pdf_escape(text)}) Tj ET")
        y -= (size + 6)
    stream = "\n".join(stream_lines)
    objects = []
    objects.append("<< /Type /Catalog /Pages 2 0 R >>")
    objects.append("<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>")
    objects.append(f"<< /Length {len(stream.encode())} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    pdf = "%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf.encode()))
        pdf += f"{i} 0 obj\n{obj}\nendobj\n"
    xref_pos = len(pdf.encode())
    pdf += f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n"
    for off in offsets:
        pdf += f"{off:010d} 00000 n \n"
    pdf += f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF"
    return pdf.encode()

def save_cv(candidate_id, template, sections):
    profile = get_full_profile(candidate_id)
    if not profile:
        return None
    import json
    conn = get_conn()
    try:
        row = conn.execute("SELECT COALESCE(MAX(version),0) as v FROM cv_records WHERE candidate_id=?", (profile["candidate"]["id"],)).fetchone()
        version = (row["v"] or 0) + 1
        os.makedirs(CV_DIR, exist_ok=True)
        fname = f"{profile['candidate']['readable_id']}_v{version}.pdf"
        fpath = os.path.join(CV_DIR, fname)
        pdf_bytes = render_pdf(profile, sections)
        with open(fpath, "wb") as f:
            f.write(pdf_bytes)
        rec_id = new_uuid()
        conn.execute("INSERT INTO cv_records(id,candidate_id,version,template,sections,content_snapshot,file_path,created_at) VALUES(?,?,?,?,?,?,?,?)",
                     (rec_id, profile["candidate"]["id"], version, template, json.dumps(sections), json.dumps(profile)[:50000], fpath, now_iso()))
        conn.commit()
        return {"id": rec_id, "version": version, "file_path": fpath, "filename": fname,
                "html": render_html(profile, sections, template)}
    finally:
        conn.close()

def ai_improve(text, kind="summary"):
    """AI improve: uses OpenAI-compatible API if configured, else rule-based polish.
    Never invents facts — only rewords provided text."""
    import urllib.request, json as _json
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("AI_API_KEY")
    base = os.environ.get("AI_BASE_URL", "https://api.openai.com/v1")
    model = os.environ.get("AI_MODEL", "gpt-4o-mini")
    if api_key and text.strip():
        try:
            payload = _json.dumps({"model": model, "messages": [
                {"role": "system", "content": "Rewrite the text professionally without inventing facts. Keep all facts unchanged."},
                {"role": "user", "content": text}] , "temperature": 0.3}).encode()
            req = urllib.request.Request(f"{base}/chat/completions", data=payload,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = _json.loads(r.read().decode())
                return data["choices"][0]["message"]["content"].strip(), "ai"
        except Exception as e:
            return text, f"ai-failed:{e}"
    # Fallback: light polish only
    t = " ".join((text or "").split())
    t = t.replace("  ", " ")
    if t and t[0].islower():
        t = t[0].upper() + t[1:]
    if t and not t.endswith((".", "!", "?")):
        t += "."
    return t, "rule-based"
