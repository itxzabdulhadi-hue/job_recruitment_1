"""Remotive adapter (public). Docs: https://remotive.com/api — GET /api/remote-jobs"""
from .base import empty_job, http_get, ProviderResult, register
import json

class RemotiveProvider:
    name = "remotive"; display = "Remotive"; auth_type = "Public (no key)"
    def __init__(self, creds, config):
        pass
    def test_connection(self):
        status, body = http_get("https://remotive.com/api/remote-jobs", params={"limit": 1})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        status, body = http_get("https://remotive.com/api/remote-jobs", params={"search": query, "limit": limit})
        if status != 200:
            return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
        try:
            data = json.loads(body)
        except Exception as e:
            return ProviderResult(False, error=f"Invalid JSON: {e}")
        jobs = []
        for it in (data.get("jobs") or [])[:limit]:
            j = empty_job()
            j["external_id"] = str(it.get("id", ""))
            j["title"] = it.get("title", "")
            j["company"] = it.get("company", "")
            j["company_website"] = it.get("company_logo_url", "")
            j["location"] = it.get("candidate_required_location", "")
            j["description"] = it.get("description", "")
            j["employment_type"] = it.get("job_type", "")
            j["listing_url"] = it.get("url", "")
            j["application_url"] = it.get("url", "")
            j["posting_date"] = it.get("publication_date", "")
            j["work_arrangement"] = "Remote"
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("remotive", RemotiveProvider)
