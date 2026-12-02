# Group 10 Break It Tests

Executable reproduction tests targeting Group 10 (`YurySergeev/secure-gallery-breakit`, commit `363b9ae`).
All tests skip automatically in normal `pytest` runs and GitHub Actions CI unless `BREAKIT_G10_URL` (and `BREAKIT_G10_PASSWORD` where login is required) are set against a local container at `http://127.0.0.1:8000`.

- `test_break_01_lockout_timing_enum.py` - GitHub Issue #1 (CWE-208 timing leak on locked accounts)
- `test_break_02_csrf_ratelimit_audit_flood.py` - GitHub Issue #2 (CWE-770 CSRF before rate limit / audit log flood)
- `test_break_03_relogin_session_persistence.py` - GitHub Issue #3 (CWE-613 prior session survives re-login)
- `test_break_04_unauth_method_oracle.py` - GitHub Issue #5 (CWE-200 logged-out 405 route leak)
- `test_break_05_admin_user_deadends.py` - GitHub Issue #6 (FR-2 deactivated person lockout & UI dead-end)