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

### Finding 4 - Logged-Out Requests to POST-Only Admin Routes Return 405 Instead of Redirecting (GitHub Issue #5)
- **Affected Component / Endpoint:** `src/backend/app/auth.py` (line 55) and `src/backend/app/__init__.py` (lines 84-87) - e.g. `GET /admin/users/1/deactivate`, `GET /admin/users/1/role`, `GET /logout`
- **Severity:** Low/Medium (CWE-200: Exposure of Sensitive Information; violates SR-3)
- **Executable Test Case:** `tests/breakit/test_break_04_unauth_method_oracle.py`
- **Issue & Root Cause:** `enforce_login()` skips authentication whenever `request.endpoint is None`. Flask leaves `request.endpoint` as `None` both for missing paths (`404`) and for valid routes hit with the wrong HTTP method (`405`). Because the `405` handler also sends an `Allow` header, an unauthenticated user can probe endpoints and distinguish nonexistent paths (`404`), protected GET routes (`302 -> /login`), and POST-only admin actions (`405` with `Allow: OPTIONS, POST`).
- **Observed Evidence:** Confirmed via both Python script and Burp Suite Repeater (0 cookies sent): `GET /admin/users/1/deactivate` returned `HTTP/1.1 405 METHOD NOT ALLOWED` with `Allow: OPTIONS, POST`.
- **Recommended Mitigation:** Redirect unauthenticated callers to `/login` before letting `405 Method Not Allowed` pass through, allowing only `/login`, `/health-flag`, and `/static/*` without a session.

---

## 3. Functional / Correctness Finding (1x Correctness Weight)

### Finding 5 - Deactivated Users Permanently Lock Out Their Person, and "Link a person first." Has No UI (GitHub Issue #6)
- **Affected Component / Endpoint:** `POST /admin/users`, `POST /admin/users/<id>/role` (`src/backend/app/admin.py`, lines 113-114, 125-144; `database/schema.sql`, line 19)
- **Severity:** Medium - Functional / Correctness Bug (FR-2)
- **Executable Test Case:** `tests/breakit/test_break_05_admin_user_deadends.py`
- **Issue & Root Cause:**
  1. `users.person_id` has a table-wide `UNIQUE` constraint (`one_account_per_person`) that stays enforced even after `is_active` is set to `false`. Because there is no reactivate or unlink action, deactivating an account like `old.staff` (Carmen Diaz) permanently prevents creating a replacement account for that person (`409: That person already has an account.`).
  2. On `/admin/users`, the role dropdown lets an admin attempt to switch an unlinked employee/admin account to `Guest`, which fails with `409: Link a person first.` even though there is no page or control to link a person to an existing user.
- **Observed Evidence:** Confirmed in the browser on `/admin/users` and via automated script (`409 Conflict` on both paths).
- **Recommended Mitigation:** Add a reactivate/unlink workflow (or use a partial unique index `WHERE is_active`), and either add a person-linking control on `/admin/users` or hide `Guest` for unlinked accounts.

---

## 4. GitHub Issue Tracking Summary

| Group 10 GitHub Issue | Category | Status |
| --- | --- | --- |
| `#1` Login lockout timing leak | Security (CWE-208) | Confirmed & closed by Group 10 |
| `#2` Missing-CSRF POSTs bypass login rate limit & flood `audit_logs` | Security (CWE-770) | Confirmed & closed by Group 10 |
| `#3` Re-login does not revoke prior active session | Security (CWE-613) | Confirmed & closed by Group 10 |
| `#5` Logged-out `GET` to POST-only admin routes leaks `405` + `Allow` | Security (CWE-200) | Filed on GitHub |
| `#6` Deactivated user lockout & `"Link a person first."` UI dead-end | Functional (FR-2) | Filed on GitHub |