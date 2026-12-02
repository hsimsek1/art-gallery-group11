import unittest
from tests.breakit._g10_client import send, target_url


class TestBreak04UnauthMethodOracle(unittest.TestCase):
    def test_unauthenticated_post_only_admin_routes_redirect_to_login(self):
        base = target_url()
        if not base:
            self.skipTest("Set BREAKIT_G10_URL to run against Group 10")

        for path in ("/admin/users/1/deactivate", "/admin/users/1/role"):
            status, _, _, _ = send(base, "GET", path)
            self.assertEqual(
                status,
                302,
                f"BREAK CONFIRMED (SR-3/CWE-200): logged-out GET {path} returned HTTP {status} instead of 302 -> /login",
            )