"""Jooble adapter. Docs: https://jooble.org/api/ — POST https://jooble.org/api/{api_key}"""
from .base import empty_job, http_post_json, ProviderResult, register
import json

class JoobleProvider:
    name = "jooble"; display = "Jooble"; auth_type = "API Key"
    def __init__(self, creds, config):
        self.api_key = (creds.get("api_key") or "").strip()
    def test_connection(self):
        if not self.api_key:
            return ProviderResult(False, error="Missing api_key")
        status, body = http_post_json(f"https://jooble.org/api/{self.api_key}", {"keywords": "software", "location": ""})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        if not self.api_key:
            return ProviderResult(False, error="Missing Jooble API key")
        status, body = http_post_json(f"https://jooble.org/api/{self.api_key}",
                                      {"keywords": query, "location": location, "page": 1})
        if status != 200:
            return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
        try:
            data = json.loads(body)
        except Exception as e:
            return ProviderResult(False, error=f"Invalid JSON: {e}")
        jobs = []
        for it in data.get("jobs", [])[:limit]:
            j = empty_job()
            j["external_id"] = str(it.get("id", ""))
            j["title"] = it.get("title", "")
            j["company"] = it.get("company", "")
            j["location"] = it.get("location", "")
            j["description"] = it.get("snippet", "") or it.get("description", "")
            j["listing_url"] = it.get("link", "")
            j["application_url"] = it.get("link", "")
            j["posting_date"] = it.get("updated", "")
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("jooble", JoobleProvider)
