"""Lever adapter (public). Docs: https://www.lever.co/developers — GET api.lever.co/v0/postings/{company}?mode=json"""
from .base import empty_job, http_get, ProviderResult, register
import json

DEFAULT_COMPANIES = ["netflix", "spotify", "shopify", "duolingo", "reddit"]

class LeverProvider:
    name = "lever"; display = "Lever"; auth_type = "Public (company slug)"
    def __init__(self, creds, config):
        companies = config.get("companies") or DEFAULT_COMPANIES
        if isinstance(companies, str):
            companies = [c.strip() for c in companies.split(",") if c.strip()]
        self.companies = companies or DEFAULT_COMPANIES
    def test_connection(self):
        status, body = http_get(f"https://api.lever.co/v0/postings/{self.companies[0]}", params={"mode": "json"})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        jobs = []
        q = query.lower()
        errors = []
        ok_companies = 0
        for company in self.companies:
            status, body = http_get(f"https://api.lever.co/v0/postings/{company}", params={"mode": "json"})
            if status != 200:
                errors.append(f"{company}: HTTP {status} {body[:120]}")
                continue
            ok_companies += 1
            try:
                data = json.loads(body)
            except Exception:
                continue
            for it in (data if isinstance(data, list) else []):
                title = it.get("text", "")
                if q and q not in title.lower():
                    continue
                j = empty_job()
                j["external_id"] = f"{company}:{it.get('id','')}"
                j["title"] = title
                j["company"] = company
                cats = it.get("categories") or {}
                j["location"] = cats.get("location", "")
                j["employment_type"] = cats.get("commitment", "")
                j["listing_url"] = it.get("hostedUrl", "")
                j["application_url"] = it.get("applyUrl", "") or it.get("hostedUrl", "")
                j["posting_date"] = it.get("createdAt", "")
                j["description"] = it.get("descriptionPlain", "") or ""
                j["work_arrangement"] = "Remote" if "remote" in str(cats.get("location", "")).lower() else ""
                jobs.append(j)
                if len(jobs) >= limit:
                    break
            if len(jobs) >= limit:
                break
        if ok_companies == 0:
            return ProviderResult(False, error="All company requests failed: " + "; ".join(errors[:3]))
        return ProviderResult(True, jobs=jobs,
                              usage={"count": len(jobs), "companies": self.companies, "companies_ok": ok_companies,
                                     "company_errors": errors[:3]})

register("lever", LeverProvider)
