# Verification Log (Group 11)

## Automated Test Suite

Verified locally on Windows 11 (Python 3.12.10, `pytest 9.2.0`) and in GitHub Actions (`.github/workflows/tests.yml`):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

- **Functional tests (`tests/functional/test_functional.py`):** 8 passed (seed idempotency, roles, movement lifecycle, guest history scoping, admin account/role management, Week 6 DB migration, occupancy views).
- **Environment & hardening tests (`tests/security/test_config_env.py`):** 16 passed (`GALLERY_SECRET_KEY` length checks, environment/boolean validation, production mode blocking demo logins, `create-admin` and `disable-demo-accounts` guardrails).
- **Security tests (`tests/security/test_security.py`):** 18 passed (409 state rejection, room capacity, SQL parameterization, XSS escaping, 403 audit logging, login rate limit, CSRF checks, concurrent duplicate movements, 16 KiB payload limit, session cookie flags, logout/role-change revocation, timing-safe unknown usernames, dual-admin demotion protection, append-only audit/event checks).
- **Total:** **42 passed** (Break It scripts under `tests/breakit/` skip by default unless `BREAKIT_G10_URL` is configured).

## Manual & Burp Suite Checks

- Tested all three roles (`guest11`, `employee11`, `admin11`) manually at `http://127.0.0.1:5678`.
- Verified in Burp Suite Repeater that sending `GET /admin` with a logged-in Guest session cookie returns `HTTP/1.1 403 FORBIDDEN` along with `Content-Security-Policy` (`script-src 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, and `HttpOnly; SameSite=Lax` session cookies.
- Confirmed rejected `/admin` attempts appear immediately in `/admin/audit` with actor, target, outcome (`rejected`), and IP.
- Fixed an earlier `admin.html` template bug where the "Add a person" form had been placed inside the `<title>` block; added a regression test to ensure it stays inside the page body.