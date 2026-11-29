# Break It & Phase III Code Review Report — Group 10 Target

- **Review / Attack Team:** Group 11 (Huseyin Simsek, Gustavo Casado Pepe)
- **Assigned Target:** Group 10 (`https://github.com/YurySergeev/secure-gallery-breakit`)
- **Target Commit SHA:** `363b9ae` (`Secure Gallery: Build It submission`)
- **Date & Environment:** 2026-11-29 | Windows 11, Docker Desktop (WSL 2), Python 3.12, target running locally at `http://127.0.0.1:8000` with synthetic demo data (`for-breakIt-team/demo_data.py`)

---

## 1. Scope of Manual Code Review & Verified Defenses

We manually reviewed all 10 backend modules (`src/backend/app/*.py`), database schema and role initialization (`database/schema.sql`, `database/00-app-role.sh`, `database/seed.sql`), deployment configuration (`docker-compose.yml`, `src/backend/Dockerfile`), all 12 Jinja2 templates (`src/frontend/templates/`), and security specifications (`docs/security-requirements.md`, `docs/threat-model.md`). We also ran Group 10's provided setup and database security checks.

**Controls verified as properly implemented (no break claimed):**
- **SQL Injection (SR-2):** All queries use `%s` parameterization enforced by `db._check()` and `LiteralString`.
- **RBAC & IDOR (SR-3, SR-4):** Non-public routes enforce `@require_role(...)`; `/me/visits` binds strictly to `g.user["person_id"]`; guest `/occupancy` never queries occupant names.
- **XSS & Browser Headers (SR-8):** Templates rely on Jinja2 auto-escaping with zero `|safe` usage, paired with `script-src 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Cache-Control: no-store`.
- **Gallery State Consistency & Concurrency (SR-10):** `gallery.py` checks state transitions inside a transaction using `SELECT ... FOR UPDATE` on `person_state`, backed by PostgreSQL `CHECK` constraints.
- **Database Least Privilege & Hardening (SR-14):** All 15 `schema_checks.sql` checks passed (append-only `audit_logs` and `gallery_events`, `gallery_app` cannot modify/delete logs or alter schema, non-root `appuser` container, DB not exposed on host ports).
- **Test-Suite Note (Verification Limitation, Not a Vulnerability):** Running Group 10's default setup script reported `51 passed, 198 skipped` because DB-backed integration tests in `tests/conftest.py` skip unless `TEST_PG_ADMIN_DSN` is provided via `docker compose --profile test run --rm tests`.

---

## 2. Confirmed Security Vulnerabilities (4x Security Weight)

### Finding 1 — Username Enumeration via Account Lockout Timing Side-Channel
- **Affected Component / Endpoint:** `POST /login` (`src/backend/app/auth.py`, lines 106–111)
- **Severity:** Medium (CWE-208: Observable Timing Discrepancy / Information Disclosure)
- **Executable Test Case:** `tests/breakit/test_break_01_lockout_timing_enum.py`
  - Run: `$env:BREAKIT_G10_URL="http://127.0.0.1:8000"; .\.venv\Scripts\python.exe -m pytest tests/breakit/test_break_01_lockout_timing_enum.py -v`
- **Attack Description:** Group 10 intentionally runs a dummy Argon2id check on unknown usernames (`auth.py:107`, `security.py:17`) to prevent timing-based username enumeration. However, when a valid user is locked (`elif u["locked"]:` at `auth.py:109–110`), the handler skips `verify_password()` completely. Because `LOCK_AFTER = 5` is below `LOGIN_RATE_LIMIT = 10/min`, an unauthenticated attacker can send 5 failed logins for a candidate username and time the 6th request to distinguish valid usernames (including deactivated accounts) from nonexistent usernames.
- **Steps to Reproduce:**
  1. Start Group 10 at `http://127.0.0.1:8000` with `demo_data.py` loaded.
  2. Fetch a valid CSRF token from `GET /login`.
  3. Send up to 5 failed `POST /login` requests for `locked.guest` until locked, then time one `POST /login` for `locked.guest` and one for nonexistent `no.such.user.999`.
- **Expected Behavior:** Locked valid accounts and nonexistent accounts return `HTTP 401` with generic messaging and comparable Argon2id timing.
- **Observed Evidence (3/3 runs):**
  - Pre-lock attempts on `locked.guest`: `93.9–105.4 ms` (`HTTP 401`).
  - Once locked: `locked.guest` returned in `26.8–27.4 ms` (`HTTP 401`) vs. `no.such.user.999` in `94.8–95.4 ms` (`HTTP 401`) — a **3.5x** timing gap.
- **Security Impact:** Enables unauthenticated enumeration of valid staff, guest, and admin usernames for targeted credential-stuffing or lockout denial-of-service attacks.
- **Root Cause:** `auth.py:109–110` returns immediately on `elif u["locked"]:` without calling `verify_password(None, password[:PASSWORD_MAX])`.
- **Recommended Mitigation:** Run the dummy Argon2id check inside the `elif u["locked"]:` branch so locked accounts perform constant work matching nonexistent usernames.

---

### Finding 2 — Unauthenticated Rate-Limit Bypass and Append-Only Audit Log Flooding
- **Affected Component / Endpoint:** Request hook ordering & CSRF error handler (`src/backend/app/__init__.py`, lines 48–51, 95–100; `src/backend/app/extensions.py`, line 10) — affects `POST /login` and all POST paths
- **Severity:** High (CWE-770: Allocation of Resources Without Limits / CWE-779: Logging of Excessive Data; violates SR-7, SR-11, and Threat T10)
- **Executable Test Case:** `tests/breakit/test_break_02_csrf_ratelimit_audit_flood.py`
  - Run: `$env:BREAKIT_G10_URL="http://127.0.0.1:8000"; .\.venv\Scripts\python.exe -m pytest tests/breakit/test_break_02_csrf_ratelimit_audit_flood.py -v`
- **Attack Description:** In `create_app()`, `csrf.init_app(app)` is registered before `auth.enforce_login` and `limiter.init_app(app)`, and `Limiter` sets `default_limits=[]`. Consequently, any unauthenticated `POST` missing a CSRF token triggers `CSRFError` before Flask-Limiter runs, completely bypassing the `10 per minute` limit on `/login`. Each rejected request writes a row (`action='csrf_rejected'`, `target=request.path[:200]`) to the append-only `audit_logs` table.
- **Steps to Reproduce:**
  1. Query `SELECT count(*) FROM audit_logs WHERE action='csrf_rejected';` in PostgreSQL.
  2. Send 15 rapid unauthenticated `POST /login` requests without a `csrf_token` field.
  3. Observe HTTP status codes and re-query `audit_logs`.
- **Expected Behavior:** Requests exceeding `10 per minute` on `POST /login` are throttled with `HTTP 429` (SR-7), and unauthenticated requests cannot write unbounded entries into `audit_logs`.
- **Observed Evidence (3/3 runs):**
  - All `15/15` rapid `POST /login` requests returned `HTTP 400` in `328.6–348.9 ms` (`0` requests returned `HTTP 429`).
  - `audit_logs` `csrf_rejected` row count increased immediately by `+17` rows (15 from the burst + 2 prior probes) with no throttling.
- **Security Impact:** An unauthenticated attacker can flood the append-only `audit_logs` table at full network speed, burying legitimate security alerts (log-stuffing / repudiation impact on SR-11) and growing PostgreSQL storage without bound (DoS under T10).
- **Root Cause:** `CSRFProtect` executes before `Limiter` in Flask's `before_request` chain, `default_limits=[]` leaves non-login routes unthrottled, and `csrf_rejected()` unconditionally executes a database `INSERT` into `audit_logs`.
- **Recommended Mitigation:** Register `limiter.init_app(app)` before `csrf.init_app(app)`, configure a global POST rate limit or per-IP throttle on error handlers, and avoid persisting unauthenticated invalid-CSRF noise directly into the primary `audit_logs` table without per-IP rate limiting.

---

### Finding 3 — Prior Active Server-Side Session Not Revoked Upon Re-Authentication
- **Affected Component / Endpoint:** `POST /login` (`src/backend/app/auth.py`, lines 125–138)
- **Severity:** Medium (CWE-613: Insufficient Session Expiration; weakens SR-5 and Threat T2)
- **Executable Test Case:** `tests/breakit/test_break_03_relogin_session_persistence.py`
  - Run: `$env:BREAKIT_G10_URL="http://127.0.0.1:8000"; $env:BREAKIT_G10_PASSWORD="<local-demo-pw>"; .\.venv\Scripts\python.exe -m pytest tests/breakit/test_break_03_relogin_session_persistence.py -v`
- **Attack Description:** When a client holding an active `sg_session` cookie authenticates via `POST /login` (e.g., switching accounts on a shared front-desk terminal), `login()` issues a new `sg_session` cookie and clears the Flask cookie, but only deletes *expired* sessions for the new user (`auth.py:125–126`). It never revokes the previously active `g.user["session_id"]` row in PostgreSQL.
- **Steps to Reproduce:**
  1. Log in as `guest.olivia` via `POST /login` and record the issued `sg_session` cookie value (`tok_olivia`).
  2. While sending `tok_olivia` and a valid CSRF token, submit `POST /login` as `guest.liam`.
  3. Log out as `guest.liam` via `POST /logout`.
  4. Replay `GET /me/visits` with `Cookie: sg_session=<tok_olivia>`.
- **Expected Behavior:** Re-authenticating with an active session revokes the prior server-side session token; replaying `tok_olivia` should redirect to `/login` (`HTTP 302`).
- **Observed Evidence (2/2 runs):**
  - `guest.liam`'s token was revoked on logout (`HTTP 302`), but replaying `tok_olivia` returned `HTTP 200` and rendered `guest.olivia`'s private visit history (`exposes guest.olivia=True`).
- **Security Impact:** On shared gallery terminals or after token exposure, an earlier user's session remains silently valid in PostgreSQL for up to 30 minutes even after another user logs in and logs out of the same browser.
- **Root Cause:** `auth.py:125–138` does not check `g.get("user")` and delete `g.user["session_id"]` from `sessions` before issuing the replacement cookie.
- **Recommended Mitigation:** Inside `login()`, if `g.get("user")` is set when authentication succeeds, execute `DELETE FROM sessions WHERE id = %s` for `g.user["session_id"]` inside the same database transaction.

---

## 3. Additional Hardening Observations (Informational / Non-Breaking)
- **No Admin Account Unlock:** Unauthenticated callers can trigger a 15-minute lockout on any known account (`LOCK_AFTER = 5`), and `admin.py` exposes no admin unlock route (Threat T10 notes 15-minute expiry as the mitigation).
- **Dual-Admin Concurrent Demotion Edge Case:** `admin.py:111–138` prevents self-demotion/deactivation (`u["id"] == g.user["id"]`), but does not check remaining active admin count if two admins concurrently deactivate each other.
