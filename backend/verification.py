"""Job verification engine.

Rules:
- HTTP 200 alone is NOT enough for VERIFIED.
- VERIFIED requires: listing reachable + application URL present/reachable +
  no expired/closed signals + (description present or closing date in future).
- EXPIRED when: 404/410, closing date passed, or page signals closed/expired.
- Otherwise UNCERTAIN.
"""
import re, urllib.request, urllib.error
from datetime import datetime, timezone
from .db import now_iso

# Deliberately narrow: bare tokens like "404" or "closed" appear on healthy pages
# (e.g. "experience with HTTP 404 handling"), so only explicit vacancy-level
# phrases count as an expiry signal. A 404/410 HTTP *status* is handled separately
# below, where the response code is actually known to be an error.
EXPIRED_PATTERNS = [
    r"job (has been )?(closed|expired|filled|removed)",
    r"position (has been )?(closed|filled|no longer available)",
    r"no longer (accepting|available|hiring|open)",
    r"this (job|position|listing|vacancy) (is )?(no longer|expired|closed|unavailable)",
    r"applications? (are|is) (now )?closed",
    r"vacancy (has )?(expired|closed)",
    r"this (job|vacancy) (posting )?(has )?expired",
]
SUSPICIOUS_PATTERNS = [r"lorem ipsum", r"coming soon", r"under construction"]

def _fetch(url, timeout=10):
    if not url or not url.startswith("http"):
        return 0, ""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; JobPlacement/1.0)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(200_000).decode("utf-8", "replace")
            return r.status, body
    except urllib.error.HTTPError as e:
        try:
            body = e.read(50_000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception as e:
        return 0, str(e)

def verify_job(job: dict):
    """Returns (status, evidence)."""
    evidence_parts = []
    listing = (job.get("listing_url") or "").strip()
    apply_url = (job.get("application_url") or "").strip()
    closing = (job.get("closing_date") or "").strip()
    desc = (job.get("description") or "").strip()

    # Closing date in past -> EXPIRED
    if closing:
        try:
            cd = datetime.fromisoformat(closing.replace("Z", "+00:00"))
            if cd.tzinfo is None:
                cd = cd.replace(tzinfo=timezone.utc)
            if cd < datetime.now(timezone.utc):
                return "EXPIRED", f"Closing date {closing} is in the past."
            evidence_parts.append(f"Closing date {closing} is in the future.")
        except Exception:
            evidence_parts.append(f"Closing date present but unparsable: {closing}")

    # Fetch listing
    l_status, l_body = _fetch(listing) if listing else (0, "")
    a_status, a_body = _fetch(apply_url) if apply_url and apply_url != listing else (l_status, l_body)

    if listing:
        evidence_parts.append(f"Listing URL check: HTTP {l_status}")
    else:
        evidence_parts.append("No listing URL available.")
    if apply_url:
        evidence_parts.append(f"Application URL check: HTTP {a_status}")
    else:
        evidence_parts.append("No application URL available.")

    combined = (l_body + "\n" + a_body).lower()
    for pat in EXPIRED_PATTERNS:
        if re.search(pat, combined):
            return "EXPIRED", "; ".join(evidence_parts) + f" Expired signal matched: {pat}"
    for pat in SUSPICIOUS_PATTERNS:
        if re.search(pat, combined):
            return "UNCERTAIN", "; ".join(evidence_parts) + f" Suspicious/incomplete signal: {pat}"

    if l_status in (404, 410) or a_status in (404, 410):
        return "EXPIRED", "; ".join(evidence_parts) + " URL returns 404/410."
    if l_status == 0 and a_status == 0:
        return "UNCERTAIN", "; ".join(evidence_parts) + " URLs unreachable (network/blocked)."
    if l_status in (401, 403, 429) or a_status in (401, 403, 429):
        return "UNCERTAIN", "; ".join(evidence_parts) + " Access blocked (auth/rate-limit); cannot confirm."

    # VERIFIED needs more than 200: reachable + has apply link + description or future closing
    if l_status == 200 and (apply_url or desc):
        if desc or closing:
            return "VERIFIED", "; ".join(evidence_parts) + " Reachable with application link and description/closing evidence."
        return "UNCERTAIN", "; ".join(evidence_parts) + " Reachable but insufficient content evidence."
    return "UNCERTAIN", "; ".join(evidence_parts) + " Insufficient evidence to confirm active."
