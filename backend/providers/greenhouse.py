"""Greenhouse adapter (public boards API). Docs: https://developers.greenhouse.io/ — GET boards-api.greenhouse.io/v1/boards/{board}/jobs"""
from .base import empty_job, http_get, ProviderResult, register
import json

DEFAULT_BOARDS = ["airbnb", "stripe", "openai", "datadog", "hubspot"]

class GreenhouseProvider:
    name = "greenhouse"; display = "Greenhouse"; auth_type = "Public (board token)"
    def __init__(self, creds, config):
        boards = config.get("boards") or DEFAULT_BOARDS
        if isinstance(boards, str):
            boards = [b.strip() for b in boards.split(",") if b.strip()]
        self.boards = boards or DEFAULT_BOARDS
    def test_connection(self):
        status, body = http_get(f"https://boards-api.greenhouse.io/v1/boards/{self.boards[0]}/jobs")
        if status == 200:
            return ProviderResult(True, usage={"status": status})
        return ProviderResult(False, error=f"HTTP {status}: {body[:300]}")
    def search(self, query, location="", limit=10):
        jobs = []
        q = query.lower()
        errors = []
        ok_boards = 0
        for board in self.boards:
            status, body = http_get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs")
            if status != 200:
                errors.append(f"{board}: HTTP {status} {body[:120]}")
                continue
            ok_boards += 1
            try:
                data = json.loads(body)
            except Exception:
                continue
            for it in (data.get("jobs") or []):
                title = it.get("title", "")
                if q and q not in title.lower():
                    continue
                j = empty_job()
                j["external_id"] = f"{board}:{it.get('id','')}"
                j["title"] = title
                j["company"] = board
                j["location"] = (it.get("location") or {}).get("name", "")
                j["listing_url"] = it.get("absolute_url", "")
                j["application_url"] = it.get("absolute_url", "")
                j["posting_date"] = it.get("updated_at", "")
                jobs.append(j)
                if len(jobs) >= limit:
                    break
            if len(jobs) >= limit:
                break
        if ok_boards == 0:
            # Every configured board failed: report failure instead of a misleading empty success.
            return ProviderResult(False, error="All board requests failed: " + "; ".join(errors[:3]))
        return ProviderResult(True, jobs=jobs,
                              usage={"count": len(jobs), "boards": self.boards, "boards_ok": ok_boards,
                                     "board_errors": errors[:3]})

    def fetch_detail(self, job):
        """Retrieve the full description for a single posting (detail endpoint)."""
        ext = (job.get("external_id") or "")
        if ":" not in ext:
            return job
        board, job_id = ext.split(":", 1)
        status, body = http_get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}")
        if status != 200:
            return job
        try:
            data = json.loads(body)
        except Exception:
            return job
        import html as _html
        content = _html.unescape(data.get("content") or "")
        if content:
            import re as _re
            text = _re.sub(r"<[^>]+>", "\n", content)
            text = _re.sub(r"\n{2,}", "\n", text).strip()
            job["description"] = job.get("description") or text[:6000]
            job["company_website"] = (data.get("company") or {}).get("website", "") or job.get("company_website", "")
            job["company"] = (data.get("company") or {}).get("name", "") or job.get("company", "")
        return job


register("greenhouse", GreenhouseProvider)
