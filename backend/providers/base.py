"""Provider base: normalized job shape + HTTP helpers + registry."""
import json, urllib.request, urllib.parse, urllib.error, ssl

TIMEOUT = 15

def http_get(url, headers=None, params=None):
    if params:
        qs = urllib.parse.urlencode(params)
        url = url + ("&" if "?" in url else "?") + qs
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "JobPlacement/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:2000]
        except Exception:
            pass
        return e.code, body
    except Exception as e:
        return 0, str(e)

def http_post_json(url, payload, headers=None):
    data = json.dumps(payload).encode()
    h = {"Content-Type": "application/json", "User-Agent": "JobPlacement/1.0"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")[:2000]
        except Exception:
            pass
        return e.code, body
    except Exception as e:
        return 0, str(e)

def empty_job():
    return {
        "external_id": "", "title": "", "company": "", "company_website": "",
        "description": "", "responsibilities": "", "qualifications": "", "skills": "",
        "experience_req": "", "location": "", "country": "", "employment_type": "",
        "work_arrangement": "", "salary": "", "posting_date": "", "closing_date": "",
        "listing_url": "", "application_url": "",
    }

class ProviderResult:
    def __init__(self, ok, jobs=None, error="", usage=None):
        self.ok = ok
        self.jobs = jobs or []
        self.error = error
        self.usage = usage or {}

# Registry filled by providers/__init__.py
REGISTRY = {}

def register(name, cls):
    REGISTRY[name] = cls
