"""JSearch (RapidAPI) adapter. Docs: https://rapidapi.com/jsearch/api/jsearch — GET /search?query="""
from .base import empty_job, http_get, ProviderResult, register
import json

class JSearchProvider:
    name = "jsearch"; display = "JSearch (RapidAPI)"; auth_type = "API Key (RapidAPI)"
    def __init__(self, creds, config):
        self.api_key = (creds.get("api_key") or "").strip()
    def _headers(self):
        return {"X-RapidAPI-Key": self.api_key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}
    def test_connection(self):
        if not self.api_key:
            return ProviderResult(False, error="Missing RapidAPI key")
        status, body = http_get("https://jsearch.p.rapidapi.com/search", headers=self._headers(),
                                params={"query": "software engineer", "page": 1, "num_pages": 1})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        if not self.api_key:
            return ProviderResult(False, error="Missing RapidAPI key")
        q = query + (f" in {location}" if location else "")
        status, body = http_get("https://jsearch.p.rapidapi.com/search", headers=self._headers(),
                                params={"query": q, "page": 1, "num_pages": 1, "date_posted": "week"})
        if status != 200:
            return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
        try:
            data = json.loads(body)
        except Exception as e:
            return ProviderResult(False, error=f"Invalid JSON: {e}")
        jobs = []
        for it in (data.get("data") or [])[:limit]:
            j = empty_job()
            j["external_id"] = str(it.get("job_id", ""))
            j["title"] = it.get("job_title", "")
            j["company"] = it.get("employer_name", "")
            j["company_website"] = it.get("employer_website", "")
            j["location"] = ", ".join([x for x in [it.get("job_city"), it.get("job_country")] if x])
            j["country"] = it.get("job_country", "")
            j["description"] = it.get("job_description", "")
            j["employment_type"] = it.get("job_employment_type", "")
            j["listing_url"] = it.get("job_google_link", "") or it.get("job_apply_link", "")
            j["application_url"] = it.get("job_apply_link", "") or it.get("job_google_link", "")
            j["posting_date"] = it.get("job_posted_datetime_utc", "")
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("jsearch", JSearchProvider)
