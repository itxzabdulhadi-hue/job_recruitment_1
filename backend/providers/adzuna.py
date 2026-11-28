"""Adzuna adapter. Docs: https://developer.adzuna.com/ — GET /v1/sites/{country}/search/{page}"""
from .base import empty_job, http_get, ProviderResult, register
import json

class AdzunaProvider:
    name = "adzuna"; display = "Adzuna"; auth_type = "App ID + App Key"
    def __init__(self, creds, config):
        self.app_id = (creds.get("app_id") or "").strip()
        self.app_key = (creds.get("app_key") or "").strip()
        self.country = (config.get("country") or "gb").strip() or "gb"
    def test_connection(self):
        if not self.app_id or not self.app_key:
            return ProviderResult(False, error="Missing app_id/app_key")
        status, body = http_get(f"https://api.adzuna.com/v1/sites/{self.country}/search/1",
                                params={"app_id": self.app_id, "app_key": self.app_key, "results_per_page": 1, "what": "software"})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        if not self.app_id or not self.app_key:
            return ProviderResult(False, error="Missing Adzuna credentials")
        status, body = http_get(f"https://api.adzuna.com/v1/sites/{self.country}/search/1",
                                params={"app_id": self.app_id, "app_key": self.app_key,
                                        "results_per_page": limit, "what": query, "where": location, "content-type": "application/json"})
        if status != 200:
            return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
        try:
            data = json.loads(body)
        except Exception as e:
            return ProviderResult(False, error=f"Invalid JSON: {e}")
        jobs = []
        for it in data.get("results", [])[:limit]:
            j = empty_job()
            j["external_id"] = str(it.get("id", ""))
            j["title"] = it.get("title", "")
            j["company"] = (it.get("company") or {}).get("display_name", "")
            j["location"] = (it.get("location") or {}).get("display_name", "")
            j["description"] = it.get("description", "")
            j["listing_url"] = it.get("redirect_url", "")
            j["application_url"] = it.get("redirect_url", "")
            j["posting_date"] = it.get("created", "")
            j["employment_type"] = it.get("contract_type", "")
            sal = it.get("salary_min") or it.get("salary_max")
            if sal:
                j["salary"] = str(sal)
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("adzuna", AdzunaProvider)
