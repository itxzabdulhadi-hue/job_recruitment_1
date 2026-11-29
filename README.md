# AI-Powered Job Placement & CV Management System

A standalone, locally runnable application that combines a candidate CRM, a CRM-synced CV
generator, a modular multi-provider job-search engine, a job verification engine, and an
AI job-search agent that retrieves candidates **by their permanent CRM ID**.

Everything is built from scratch in this repository: no external CRM, no reused database, no
pre-existing API infrastructure. There are no third-party runtime dependencies.

---

## 1. Project structure

```
job_recruitment_1/
├── run.py                      # entry point (loads .env, starts the server)
├── seed.py                     # optional: fictional demo candidates only
├── .env.example                # full environment configuration template
├── backend/
│   ├── server.py               # python -m backend.server
│   ├── api.py                  # REST API + static frontend serving (routing, RBAC, validation)
│   ├── db.py                   # SQLite schema/migrations, readable-ID counter, audit log
│   ├── crypto.py               # PBKDF2 password hashing, credential encryption, masking
│   ├── auth.py                 # sessions, token→user, role checks, candidate ownership
│   ├── agent.py                # AI agent: profile analysis, search, dedupe, cache, storage
│   ├── verification.py         # job verification engine (VERIFIED / UNCERTAIN / EXPIRED)
│   ├── cv.py                   # CV HTML preview + PDF writer + AI text improvement
│   └── providers/
│       ├── base.py             # shared HTTP helpers, normalized job shape, registry
│       ├── adzuna.py  jooble.py  jsearch.py  careerjet.py
│       ├── remotive.py  greenhouse.py  lever.py  skillzdunya.py
├── frontend/
│   ├── index.html              # single-page application shell
│   ├── style.css               # responsive admin UI + document-style CV preview
│   └── app.js                  # all views: dashboard, CRM, CV, agent, jobs, settings
├── tests/
│   ├── test_system.py          # 19 acceptance/security tests over real HTTP
│   ├── test_pipeline.py        # 10 pipeline tests (dedupe/verify/cache) with mock adapters
│   ├── test_gaps.py            # 16 tests for the §20 criteria the first two missed
│   └── test_uniqueness.py      # 8 tests: no false merges, no duplicates, verified-only
├── data/                       # SQLite database + generated CV PDFs (git-ignored)
└── docs/                       # additional notes (API reference)
```

## 2. Technologies used and why

| Concern | Choice | Reason |
|---|---|---|
| Backend | Python 3.11 `http.server` | Zero install friction: the app runs on any Python 3.9+ machine with no `pip install`. Modular package layout keeps each concern in its own module. |
| Database | SQLite (WAL, foreign keys ON) | Relational integrity with real FKs/indexes, single-file deployment, no server to provision. |
| Frontend | Vanilla HTML/CSS/JS SPA | No build step, no toolchain, served directly by the backend; easy to audit and extend. |
| Auth | Session tokens in `HttpOnly` cookies + PBKDF2-SHA256 (200k iterations) | No password or token ever stored in plaintext; cookies are not readable by JS. |
| Credential storage | Encrypted at rest (`SECRET_KEY`-keyed stream cipher), write-only API | Keys are never returned by the API, only masked previews. |
| AI | OpenAI-compatible endpoint via `AI_BASE_URL`/`AI_MODEL`/`OPENAI_API_KEY`, with a deterministic rule-based fallback | Model configuration is separated from application logic; the system works with **no** AI key. |
| PDF | Purpose-built minimal PDF writer in `cv.py` | No heavyweight dependency; produces valid single-document PDFs. |

## 3. Database schema and migrations

Schema lives in `backend/db.py:SCHEMA` and is applied idempotently by `init_db()`
(`CREATE TABLE IF NOT EXISTS`), which is the migration path — adding a table or index is a
change to `SCHEMA` plus an `ALTER`-style guard for existing rows.

Entities: `users`, `sessions`, `counters`, `candidates`, `education`, `work_experience`,
`additional_experience`, `skills`, `projects`, `certifications`, `languages`,
`additional_info`, `preferences`, `cv_records` (versioned), `provider_configs`, `jobs`,
`job_searches`, `search_results`, `verification_records`, `audit_log`.

Key design points:
- **UUID primary keys** everywhere; user-facing IDs `USR-000001` / `JOB-000001` come from the
  `counters` table (`next_readable_id`) and are permanent and unique.
- Child tables use `ON DELETE CASCADE`; `preferences` is one row per candidate (`UNIQUE`).
- Repeatable sections all carry a `sort` column to preserve user ordering.
- `jobs.sources_json` preserves every provider that reported the same vacancy.
- `search_results` is the many-to-many link between searches and jobs (a job can appear in
  many searches; a search returns many jobs).

## 4. API endpoints

All endpoints are under `/api`. Authentication is a session cookie (`session=…`) or
`Authorization: Bearer <token>`. Roles: `admin`, `candidate`.

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/api/auth/login` | public | Log in, sets session cookie |
| POST | `/api/auth/logout` | any | Destroy session |
| GET | `/api/auth/me` | any | Current user |
| GET | `/api/dashboard` | admin | Statistics computed from stored data |
| GET | `/api/candidates?q=` | admin (all) / candidate (self) | List/search candidates |
| POST | `/api/candidates` | admin | Create candidate → returns `USR-00000N` |
| GET | `/api/candidates/{id or USR-…}` | admin / owner | Full profile with all sections |
| PUT | `/api/candidates/{id}` | admin / owner | Partial update; untouched sections preserved |
| DELETE | `/api/candidates/{id}` | admin | Delete candidate and dependants |
| POST | `/api/cv/generate` | admin / owner | Generate versioned CV (PDF + HTML preview) |
| POST | `/api/cv/ai-improve` | admin / owner | Rewrite text professionally (never invents facts) |
| GET | `/api/cv/download/{cv_id}` | admin / owner | Download PDF |
| GET | `/api/providers` | admin | Provider list with masked credentials, status, errors |
| PUT | `/api/providers/{provider}` | admin | Set credentials/config, enable/disable |
| DELETE | `/api/providers/{provider}` | admin | Remove credentials + disable |
| POST | `/api/providers/{provider}/test` | admin | Connection test (updates status honestly) |
| POST | `/api/agent/search` | admin / owner | `{candidate_id, force}` → full agent workflow |
| GET | `/api/jobs?status=` | any | Stored listings |
| GET | `/api/jobs/{id or JOB-…}` | any | Single listing |
| POST | `/api/jobs/{id}/verify` | admin | Re-run verification, store record |
| GET | `/api/searches` | admin / owner | Search history |
| GET | `/api/searches/{id}` | admin / owner | Search detail + its jobs |
| GET/POST | `/api/users` | admin | List / create user accounts |

## 5. Implemented job API integrations

Each adapter exposes the same internal interface — `test_connection()`, `search(query, location, limit)`,
and optionally `fetch_detail(job)` — and is registered in `backend/providers/base.py:REGISTRY`, so a new
provider only needs one new file plus a `register()` call.

| Provider | Auth | Endpoint used | Notes |
|---|---|---|---|
| Adzuna | App ID + App Key | `GET api.adzuna.com/v1/sites/{country}/search/{page}` | Country configurable (default `gb`) |
| Jooble | API Key | `POST jooble.org/api/{key}` | Key in path |
| JSearch | RapidAPI key | `GET jsearch.p.rapidapi.com/search` | `X-RapidAPI-Key` / `X-RapidAPI-Host` headers |
| Careerjet | API key (optional) | `GET public.api.careerjet.com/search` | `userip`/`useragent` supplied |
| Remotive | Public | `GET remotive.com/api/remote-jobs` | No credentials |
| Greenhouse | Public | `GET boards-api.greenhouse.io/v1/boards/{board}/jobs` | Boards configurable; `fetch_detail` implemented |
| Lever | Public | `GET api.lever.co/v0/postings/{company}?mode=json` | Companies configurable |
| SkillzDunya | API key + base URL | Configurable endpoint | No stable public API exists, so the base URL is administrator-supplied; the adapter reports an explicit error when unconfigured rather than inventing data |

Failure handling: timeouts (15 s), HTTP error capture, invalid-JSON capture, per-provider error
recording, and `continue` to the next provider. A provider is marked `connected` **only** after a
successful request; failures are stored as `error` with the message. Greenhouse/Lever return a
failure (not a misleading empty success) when every board/company request fails.

## 6. Environment configuration

Copy `.env.example` to `.env`. The most important variables:

```bash
SECRET_KEY=…            # encrypts stored provider credentials (set this!)
ENCRYPTION_KEY=…        # optional explicit encryption key override
DATABASE_URL=data/app.db
CV_STORAGE_DIR=data/cvs
ADMIN_EMAIL=admin@example.com
ADMIN_PASSWORD=Admin123!   # change it
OPENAI_API_KEY=            # optional; without it a rule-based polish is used
AI_BASE_URL=https://api.openai.com/v1
AI_MODEL=gpt-4o-mini
SEARCH_CACHE_HOURS=24
```

Provider credentials are **not** environment variables in normal use — an administrator enters
them in the UI, where they are encrypted at rest. No key is ever hardcoded or committed.

## 7. Local installation and run

```bash
python3 --version          # 3.9+ required, 3.11 recommended
cp .env.example .env       # then edit SECRET_KEY and ADMIN_PASSWORD
python3 seed.py            # OPTIONAL: two fictional demo candidates
python3 run.py             # http://localhost:8000
```

First start creates the database, the schema, the eight provider rows (all disabled) and a
bootstrap administrator (`ADMIN_EMAIL` / `ADMIN_PASSWORD`). Log in, then:

1. **CRM → New Candidate** — add personal details, summary, education, work, skills, projects,
   certifications, languages, additional information and employment preferences. Repeatable
   sections support add/remove rows. The candidate receives `USR-000001` and keeps it forever.
2. **CV Generator** — choose sections and their order, pick a layout, generate. Each generation
   creates a new saved version and a downloadable PDF. *Apply fresh-graduate order* prioritises
   education, projects, skills and certifications, and no work experience is required.
3. **API Integrations** — configure credentials, **Test connection**, then **Enable**. Only
   enabled providers are searched. Status, last success, last error and usage are shown.
4. **AI Agent** — enter `USR-000001` and press *Find jobs*. The agent derives queries from the CRM
   record only, searches enabled providers, normalizes, de-duplicates, verifies, stores and lists
   the results with direct application links.
5. **Job Listings / Job Searches** — review stored listings and per-search history.

### Why a job search returns no jobs

Run `python3 doctor.py USR-000001` — it checks the database, which providers are enabled,
missing credentials, whether the provider hosts are reachable from this machine, and then runs a
real search and explains the outcome. The three causes, in order of likelihood:

1. **No provider is enabled.** All eight ship disabled. A search with nothing enabled can only
   return zero. Fix: *API Integrations → Configure → Enable* (and *Test connection*).
2. **No credentials for the enabled provider.** Adzuna, Jooble, JSearch and SkillzDunya need keys.
   Careerjet, Remotive, Greenhouse and Lever are public and need none.
3. **The machine cannot reach the provider hosts.** Providers are external services; the app
   cannot invent listings. If outbound internet is blocked (many CI sandboxes and corporate
   networks do this), every provider fails with a network error. Run the app somewhere with
   normal internet access.

The agent UI now states which of these applies instead of showing a bare empty list.

### Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Address already in use` | Another instance is running. Find it with `ss -ltnp \| grep 8000` (or `lsof -i :8000`) and stop it, or start on another port: `PORT=8010 python3 run.py`. |
| `ModuleNotFoundError: No module named 'backend'` | Start from the repository root (`python3 run.py`), not from inside `backend/`. |
| Banner prints nothing when piping output | Fixed: `run.py` line-buffers stdout. Otherwise set `PYTHONUNBUFFERED=1`. |
| Logged out / stored provider keys stop decrypting | `SECRET_KEY` changed. Credentials are encrypted with it — keep it stable, or re-enter the credentials. |
| Forgot the admin password | No reset flow exists. Stop the server, delete the admin row *or* the whole DB, restart: `sqlite3 data/app.db "DELETE FROM users WHERE role='admin';"` then start again to re-bootstrap from `ADMIN_EMAIL`/`ADMIN_PASSWORD`. |
| Provider stays `error` after Test connection | The API rejected the credentials or the host is unreachable. The exact message is shown on the card and stored in `last_error`. |
| Start completely fresh | Stop the server and `rm -rf data/app.db data/cvs` — schema and bootstrap admin are recreated on next start. |

Run the tests:

```bash
python3 tests/test_system.py     # 19 acceptance + security tests (real HTTP server)
python3 tests/test_pipeline.py   # 10 pipeline tests with injected mock adapters
python3 tests/test_gaps.py       # 16 tests: multi-record CRM, provider testing,
                                 #   every verification branch, CV freshness, search isolation
python3 tests/test_uniqueness.py # 8 tests: duplicate handling and verified-only filtering
```

## 8. Testing results

All suites pass on a clean checkout:

```
tests/test_system.py    Ran 19 tests … OK
tests/test_pipeline.py  Ran 10 tests … OK
tests/test_gaps.py      Ran 16 tests … OK
tests/test_uniqueness.py Ran 8 tests … OK
```

**53 tests total, all passing.**

Covered: unauthenticated access rejected; login/logout/`me`; candidate creation with unique
permanent ID; duplicate-email rejection; partial update preserving omitted fields; multiple
education/experience/project records; profile retrieval by readable ID; CV versioning and valid
`%PDF-1.4` output; fresh-graduate CV without work experience; AI-rewrite not inventing facts;
credentials encrypted at rest, absent from API responses and masked; disabled providers excluded;
a failing provider not aborting the search and not being marked connected; cache reuse and
force-refresh; invalid candidate ID; search history and job storage; verification rules
(HTTP 200 alone never yields `VERIFIED`; past closing date yields `EXPIRED`); dashboard stats from
real data; candidate RBAC (cannot read another candidate, cannot reach admin settings, list is
scoped to self); bogus bearer token rejected; frontend served.

Pipeline tests (mock adapters, no live third-party calls) additionally prove: queries derived from
CRM data only; missing information reported rather than assumed; 4 raw listings across 3 feeds
collapse to 2 unique jobs; `sources_json` retains both feeds; unreachable listings stay
`UNCERTAIN`; a 503 provider is recorded as `error` while others complete; repeated runs create no
duplicate job rows.

## 9. Known limitations

- **Live provider calls were not executed against the public endpoints from this build
  environment** (outbound network is restricted here; every request returned a TLS connection
  error). The adapters are written to the documented request/response shapes and the full
  pipeline is proven with mock adapters, but field-level mapping for each provider has not been
  validated against a live response. Use **Test connection** after entering real credentials.
- **SkillzDunya** has no stable public API; it is a configurable-endpoint adapter and will report
  an error until an administrator supplies a base URL and optional bearer key.
- Verification fetches the listing and application URLs and inspects the HTML for expiry signals.
  Sites that render entirely client-side, or that block scripted requests (401/403/429), yield
  `UNCERTAIN` by design — never a false `VERIFIED`. Expiry detection is phrase-based and
  deliberately narrow (it ignores bare tokens such as "404" in ordinary page text), so a vacancy
  whose page uses unusual wording may be graded `UNCERTAIN` rather than `EXPIRED`.
- No browser is available in the build sandbox, so the frontend is verified by static syntax
  checking and by exercising every API endpoint it calls; the UI itself has **not** been
  driven through an automated browser test.
- Job searches run synchronously inside the request (bounded by the per-provider limit and a 15 s
  timeout each). A background worker queue is not implemented; long searches therefore hold one
  request open.
- PDF generation writes a single-page-flow document (no page splitting), and only Helvetica
  built-in fonts are available — no embedded Unicode fonts.
- Credential encryption uses a `SECRET_KEY`-keyed SHA-256 counter-mode stream. For a
  multi-tenant production deployment, swap the implementation in `backend/crypto.py` for
  AES-GCM via the `cryptography` package; the interface is already isolated.
- There is no password-reset / email-verification flow, no pagination on list endpoints
  (capped at 500 rows), and no rate limiting on the API itself.
- No automatic application submission, no approval workflow, and no email monitoring are
  implemented — out of scope for this specification.
