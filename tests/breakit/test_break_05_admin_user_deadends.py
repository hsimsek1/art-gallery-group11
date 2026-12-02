import os
import re
import unittest
from tests.breakit._g10_client import extract_csrf, send, target_url


class TestBreak05AdminUserDeadends(unittest.TestCase):
    def test_deactivated_person_cannot_be_reassigned(self):
        base = target_url()
        pw = os.environ.get("BREAKIT_G10_PASSWORD", "")
        if not base or not pw:
            self.skipTest("Set BREAKIT_G10_URL and BREAKIT_G10_PASSWORD to run against Group 10")

        _, login_html, jar, _ = send(base, "GET", "/login")
        st, _, jar, _ = send(
            base,
            "POST",
            "/login",
            {"csrf_token": extract_csrf(login_html), "username": "admin.demo", "password": pw},
            jar,
        )
        self.assertEqual(st, 302, "Admin login failed")

        _, ev_html, jar, _ = send(base, "GET", "/events/new", cookies=jar)
        m = re.search(r'<option value="(\d+)">Carmen Diaz', ev_html)
        self.assertIsNotNone(m, "Expected Carmen Diaz in demo data")
        carmen_id = m.group(1)

        _, users_html, jar, _ = send(base, "GET", "/admin/users", cookies=jar)
        c1, b1, jar, _ = send(
            base,
            "POST",
            "/admin/users",
            {
                "csrf_token": extract_csrf(users_html),
                "username": "carmen.replacement",
                "password": pw,
                "role": "employee",
                "person_id": carmen_id,
            },
            jar,
        )
        self.assertEqual(
            c1,
            303,
            f"FUNCTIONAL BREAK CONFIRMED (FR-2): deactivated person Carmen Diaz blocked with HTTP {c1} "
            f"(already_has_account={'already has an account' in b1})",
        )