import unittest
from tests.breakit._g10_client import send, target_url

class TestBreak02CsrfRateLimitAuditFlood(unittest.TestCase):
    def test_unauthenticated_nocsrf_login_posts_are_rate_limited(self):
        base = target_url()
        if not base:
            self.skipTest("Set BREAKIT_G10_URL=http://127.0.0.1:8000 to run against Group 10")
        statuses = [send(base, "POST", "/login", {"username": "x", "password": "y"})[0] for _ in range(15)]
        self.assertIn(
            429, statuses,
            f"BREAK CONFIRMED (SR-7/SR-11): 15 rapid no-CSRF POST /login requests bypassed the 10/min "
            f"rate limit (statuses={statuses}) and inserted 15 csrf_rejected rows into append-only audit_logs",
        )
