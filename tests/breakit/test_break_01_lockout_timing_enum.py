import unittest
from tests.breakit._g10_client import extract_csrf, send, target_url

class TestBreak01LockoutTimingEnum(unittest.TestCase):
    def test_locked_account_matches_unknown_user_timing(self):
        base = target_url()
        if not base:
            self.skipTest("Set BREAKIT_G10_URL=http://127.0.0.1:8000 to run against Group 10")
        _, html, jar, _ = send(base, "GET", "/login")
        csrf = extract_csrf(html)
        # Ensure locked.guest is currently locked (up to 5 failed attempts)
        for _ in range(5):
            st, _, jar, dt = send(base, "POST", "/login",
                                  {"csrf_token": csrf, "username": "locked.guest", "password": "WrongPassword123!"}, jar)
            if st == 429:
                self.skipTest("Rate limit reached; wait 60s and re-run")
            if dt < 45.0:
                break
        st_l, _, jar, dt_locked = send(base, "POST", "/login",
                                       {"csrf_token": csrf, "username": "locked.guest", "password": "WrongPassword123!"}, jar)
        st_u, _, jar, dt_unknown = send(base, "POST", "/login",
                                        {"csrf_token": csrf, "username": "no.such.user.999", "password": "WrongPassword123!"}, jar)
        self.assertEqual((st_l, st_u), (401, 401))
        ratio = dt_unknown / max(dt_locked, 0.1)
        self.assertLess(
            ratio, 1.8,
            f"BREAK CONFIRMED (CWE-208): locked valid user returned in {dt_locked:.1f} ms vs "
            f"nonexistent user in {dt_unknown:.1f} ms ({ratio:.1f}x faster; Argon2id skipped when locked)",
        )
