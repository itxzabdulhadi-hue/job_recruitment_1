# Architecture notes

## Module boundaries

```
frontend/app.js  ──HTTP/JSON──►  backend/api.py  (routing, validation, RBAC, static files)
                                      │
      ┌───────────────┬───────────────┼───────────────┬────────────────┐
      ▼               ▼               ▼               ▼                ▼
   auth.py         agent.py         cv.py      providers/*.py   verification.py
      │               │               │               │                │
      └───────────────┴───────► db.py (SQLite) ◄──────┘────────────────┘
                              crypto.py (hashing, credential encryption)
```

Each module owns one concern and imports only `db`/`crypto` (plus providers from `agent`).
`api.py` is the single place that knows about HTTP.

## Data flow for "Find jobs for USR-000001"

1. `api.py` validates the request, requires an authenticated user, and (for candidates) enforces
   that the requested ID is their own.
2. `agent.get_candidate_bundle()` loads the candidate plus education, work, skills and preferences.
3. `agent.analyze_candidate()` derives titles, skills, location and queries **exclusively** from
   stored CRM values; anything absent is returned in `missing` and never guessed.
4. Cache check: an identical `queries`+`location` search for the same candidate within
   `SEARCH_CACHE_HOURS` returns the cached result with `cached: true`.
5. `agent.enabled_providers()` instantiates adapters for enabled rows only, decrypting credentials
   in memory.
6. Each adapter's `search()` runs inside its own try/except. Success ⇒ provider marked `connected`
   with `last_success_at`; failure ⇒ `error` + message. Either way the loop continues.
7. Listings missing a description get one bounded `fetch_detail()` attempt.
8. De-duplication clusters listings sharing **any** identity signal — external ID, normalized
   application URL, or title+company+location — and merges the most complete information while
   accumulating `sources_json`.
9. Each cluster is stored: matched against existing rows by external ID, normalized application
   URL, then title+company+location, so repeated searches never duplicate jobs.
10. `verification.verify_job()` re-fetches the listing and application URL and assigns
    `VERIFIED` / `UNCERTAIN` / `EXPIRED`, writing a `verification_records` row with evidence.
11. A `job_searches` row plus `search_results` links are written, then the jobs are returned.

## Verification rules (why HTTP 200 is not enough)

`VERIFIED` requires all of: listing reachable with HTTP 200, an application destination present,
no expiry/removal signal in the HTML, and either a description or a future closing date.
A past closing date or 404/410 ⇒ `EXPIRED`. Blocked (401/403/429), unreachable, or thin content
⇒ `UNCERTAIN`.

## Security model

- Passwords: PBKDF2-SHA256, 200 000 iterations, per-user random salt, constant-time comparison.
- Sessions: random 32-byte URL-safe tokens in the `sessions` table, 7-day expiry, delivered as
  `HttpOnly; SameSite=Lax` cookies (also usable as a bearer token).
- RBAC: `admin` vs `candidate`. Candidate endpoints verify ownership against
  `candidates.id` (`auth.can_access_candidate`); admin-only endpoints (dashboard, providers,
  users, candidate create/delete, job re-verify) reject candidates with 403.
- Input: field allow-lists on candidate payloads, length truncation, email format validation,
  typed coercion for booleans.
- Credentials: encrypted before storage, decrypted only in-process, returned only as
  `mask_secret()` previews, never logged, write-only through the API.
- Audit: candidate create/update/delete, provider changes and job searches are written to
  `audit_log`.
