# Secure Art Gallery — Weeks 7–10 Continuation

**BIBIFI Group 11** · Huseyin Simsek and Gustavo Pepe · Fall 2026  
**Project:** Secure Art Gallery  
**Stack:** Python 3.12, Flask, SQLite, Jinja, Flask-Login and Flask-WTF

## Starting point

The Weeks 4–6 report defined the Flask/SQLite structure, guest/employee/administrator roles, `users` distinct from `persons`, a login-only baseline, an event-sourced `GalleryEvents` design, four movement invariants and STRIDE security considerations. This implementation extends that design; the original reference document is not modified.

## Week 7 — Functional Web App

**Implemented:** A staff-only movement form (`GET/POST /events`) that records entry and exit from the gallery and rooms. `gallery_events` stores `person_id`, nullable `room_id`, one of four event types, server-derived `recorded_by` and timestamp. `GET /dashboard` shows current room counts, `GET /occupancy` shows location counts and staff-only person names, and `GET /history` gives bounded event history. Administrators can create persons and accounts and change other users' roles. Staff can view the persons list (`GET /persons`). The history page supports person, room, and event-type filters with safe parameter binding.

**State rules:**

1. `gallery_enter`: person must currently be outside.
2. `room_enter`: person must be on gallery floor, the requested room must exist and have capacity.
3. `room_leave`: person must occupy that exact room.
4. `gallery_leave`: person must be on gallery floor rather than a room.

Latest accepted event determines location; no duplicated mutable occupancy field exists. State validation and insertion are performed under `BEGIN IMMEDIATE` to prevent two parallel requests from accepting the same prior state. Invalid states return **409**, do not write a movement, and create a rejected audit entry. Malformed fields return **400**. Pagination defaults to 10 rows and limits page size to **25**.

## Week 8 — Security-Complete Build

| Risk / control | Where implemented | Verification case |
| --- | --- | --- |
| Server-side access control | `role_required` + linked guest history filtering | `test_guest_history_only_their_person`; `test_denied_403_and_admin_changes_audited` |
| Invalid/replayed/concurrent events | `BEGIN IMMEDIATE` + event-state logic | `test_invalid_sequence_is_409_and_unchanged`; `test_concurrent_duplicate_movements_only_one_accepted` |
| Over-capacity room | `room_enter` occupancy/capacity check | `test_capacity_enforced` |
| SQL injection / invalid parameters | `?` parameters and strictly parsed integer IDs | `test_request_validation_and_parameterization` |
| XSS | Jinja HTML escaping, CSP, no inline scripts | `test_xss_is_escaped_on_history` |
| CSRF | Flask-WTF on all POSTs | `test_csrf_on_state_changes` |
| Login brute force | database-backed 5 username failures / 20 IP failures per 15 minutes | `test_rate_limit_and_same_bad_credential_message` |
| Confidentiality / sessions | `HttpOnly`, `SameSite=Lax`, 30-minute session, clear on login/logout; `Cache-Control: no-store` | `test_login_and_roles` and header tests |
| Repudiation | login, logout, accepted/rejected events, 403, admin changes logged with actor/target/outcome/IP | audit assertions in tests |
| Resource exhaustion | 16 KiB POST cap; max 25 history records/page | `test_size_limit`; pagination tests |
| Sensitive failures | generic login errors and controlled 403/404/500 pages | route/error checks |

**Threat model update:** Spoofing is reduced by password hashing, role-checked sessions and login rate limiting. Tampering is limited by CSRF, validated state transitions and atomic writes. Repudiation is addressed by an append-only UI audit log (not tamper-proof against DB administrators). Information disclosure is mitigated by record ownership, output escaping and error handling. DoS is reduced by request-size and history limits; local SQLite and a small worker configuration still impose availability limits. Privilege escalation is reduced by server-side role checks and restricted fields, including refusing admin self-demotion.

**Security caveats:** Classroom controls are not a professional penetration test. With the local HTTP configuration the traffic is not encrypted. Production deployment requires TLS, secure cookies, secret management, backups and monitoring. A distributed DoS, stolen session cookie or compromised database account can still cause harm; the audit log is not cryptographically protected.

## Week 9 — Final Build It

**Files:** `README.md` (installation, roles, routes, Docker deployment), `tests/conftest.py`, `tests/functional/test_functional.py`, `tests/security/test_security.py`, GitHub Actions workflow and database migration routine in `src/backend/db.py`. The Week 6 database may be upgraded in place via `flask --app src.backend init-db` without deleting records; a backup is recommended. Local configuration and passwords remain excluded from version control.

**Local run:** Initialize/seed an isolated DB, log in as Employee, enter the gallery, enter/leave a room, leave the gallery, inspect occupancy and history. Log in as Guest to verify no unrelated movement is visible and direct staff/admin requests are denied. Log in as Administrator to exercise account creation/role changes and review the audit log.

**Tests:** The test suite covers functional behavior, security controls, and environment configuration (`tests/functional/test_functional.py`, `tests/security/test_security.py`, `tests/security/test_config_env.py`). Running `.\.venv\Scripts\python.exe -m pytest -v` passes **42 tests**, and GitHub Actions runs the same suite on Python 3.12 for every push and PR. Local deployment is supported through either the Flask dev server or `docker compose up --build`.

## Week 10 - Break It & Fix It Summary

During Break It, we audited Group 10's Secure Gallery (`YurySergeev/secure-gallery-breakit`, commit `363b9ae`) using manual source review, Burp Suite Proxy/Repeater, and Python scripts. We filed **5 issues** on their repository (4 security bugs and 1 functional bug), and Group 10 confirmed and closed our first 3 issues:

1. **Issue #1 (Security, CWE-208):** Login timing gap between unknown usernames (~95 ms) and locked accounts (~27 ms). *Confirmed & closed.*
2. **Issue #2 (Security, CWE-770):** CSRF validation runs before the 10/min login rate limit and writes unthrottled `csrf_rejected` rows to `audit_logs`. *Confirmed & closed.*
3. **Issue #3 (Security, CWE-613):** Logging in while holding an active `sg_session` cookie fails to delete the prior session row in PostgreSQL. *Confirmed & closed.*
4. **Issue #5 (Security, CWE-200):** Unauthenticated `GET` requests to POST-only `/admin/*` endpoints return `405 Method Not Allowed` with an `Allow` header instead of redirecting to `/login`. *Reported.*
5. **Issue #6 (Functional, FR-2):** Deactivating a user permanently blocks their linked person (`UNIQUE(person_id)` with no reactivate option), and changing an unlinked account to Guest hits `"Link a person first."` with no UI to link a person. *Reported.*

Full details and reproduction steps are in `docs/break_it_report_group10.md` and `tests/breakit/`.

During Fix It, our opposing team tested Group 11 and confirmed all tests passed with **0 vulnerabilities**. They suggested restricting Admins from creating other Admins (or adding a `Super Admin` tier). We kept the 3-role specification, tightened production admin setup in PR #7 (`flask create-admin`, `disable-demo-accounts`, strict startup env validation, and 16 new tests), and noted a `Super Admin` role as future work.
## Traceability

- **FR-7–FR-9:** Gallery entry/exit and room movement events — `POST /events`.
- **FR-10:** Occupancy — `/dashboard` and `/occupancy`.
- **FR-11:** Paginated/filterable event history — `/history`.
- **FR-12:** Administrator person/account/role functions — `/admin` and admin POST endpoints.
- **FR-13; SEC-10:** Valid state transitions, rejected events, atomic writes — `routes.events`.
- **SEC-11:** Record-level ownership on guest history — `routes.history`.
- **SEC-12:** Validation, injection/XSS defense, session/cookie configuration and error pages.
- **SEC-13:** Brute-force protection in `routes.login` and `login_failures` table.
- **SEC-14:** Page-size limit (`PAGE_MAX=25`).
- **SEC-15:** Audit metadata in `audit_logs` and `db.audit`.
