"""SkillzDunya adapter — configurable endpoint.

SkillzDunya does not publish a stable public job-search API. This adapter therefore
uses an admin-configured base URL + optional API key and expects a JSON response
with a `jobs`/`data` array. It never fabricates listings: if unconfigured, it
reports an error and is skipped by the search engine.
Docs note: configure base_url (e.g. https://api.skillzdunya.com) in Settings.
"""
from .base import empty_job, http_get, ProviderResult, register
import json

class SkillzDunyaProvider:
    name = "skillzdunya"; display = "SkillzDunya"; auth_type = "API Key + Base URL (configurable)"
    def __init__(self, creds, config):
        self.api_key = (creds.get("api_key") or "").strip()
        self.base_url = (config.get("base_url") or creds.get("base_url") or "").strip().rstrip("/")
    def _url(self):
        return f"{self.base_url}/jobs" if self.base_url else ""
    def test_connection(self):
        if not self.base_url:
            return ProviderResult(False, error="SkillzDunya base_url not configured (Settings > SkillzDunya > base_url)")
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        status, body = http_get(self._url(), headers=headers, params={"search": "software", "limit": 1})
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        if not self.base_url:
            return ProviderResult(False, error="SkillzDunya base_url not configured")
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        status, body = http_get(self._url(), headers=headers, params={"search": query, "location": location, "limit": limit})
        if status != 200:
            return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
        try:
            data = json.loads(body)
        except Exception as e:
            return ProviderResult(False, error=f"Invalid JSON: {e}")
        items = data.get("jobs") or data.get("data") or (data if isinstance(data, list) else [])
        jobs = []
        for it in items[:limit]:
            j = empty_job()
            j["external_id"] = str(it.get("id", ""))
            j["title"] = it.get("title", "")
            j["company"] = it.get("company", "")
            j["location"] = it.get("location", "")
            j["description"] = it.get("description", "")
            j["listing_url"] = it.get("url", "") or it.get("listing_url", "")
            j["application_url"] = it.get("apply_url", "") or j["listing_url"]
            jobs.append(j)
        return ProviderResult(True, jobs=jobs, usage={"count": len(jobs)})

register("skillzdunya", SkillzDunyaProvider)
