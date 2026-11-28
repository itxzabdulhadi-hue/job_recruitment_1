"""Careerjet adapter. Docs: https://www.careerjet.co.uk/partners/api/ — GET public.api.careerjet.com/search"""
from .base import empty_job, http_get, ProviderResult, register
import json

class CareerjetProvider:
    name = "careerjet"; display = "Careerjet"; auth_type = "API Key (optional)"
    def __init__(self, creds, config):
        self.api_key = (creds.get("api_key") or "").strip()
        self.userip = (config.get("userip") or "127.0.0.1").strip()
    def test_connection(self):
        params = {"userip": self.userip, "url": "https://example.com", "keywords": "software", "location": "", "pagesize": 1, "useragent": "Mozilla/5.0"}
        if self.api_key:
            params["api_key"] = self.api_key
        status, body = http_get("https://public.api.careerjet.com/search", params=params)
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        params = {"userip": self.userip, "url": "https://example.com", "keywords": query,
                  "location": location, "pagesize": limit, "useragent": "Mozilla/5.0"}
        if self.api_key:
            params["api_key"] = self.api_key
        status, body = http_get("https://public.api.careerjet.com/search", params=params)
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
            j["location"] = it.get("locations", "")
            j["description"] = it.get("description", "")
            j["listing_url"] = it.get("url", "")
            j["application_url"] = it.get("url", "")
            j["posting_date"] = it.get("date", "")
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("careerjet", CareerjetProvider)
