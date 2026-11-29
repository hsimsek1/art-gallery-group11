import os, unittest
from tests.breakit._g10_client import extract_csrf, send, target_url

class TestBreak03ReloginSessionPersistence(unittest.TestCase):
    def test_relogin_revokes_previous_active_session(self):
        base = target_url()
        pw = os.environ.get("BREAKIT_G10_PASSWORD", "")
        if not base or not pw:
            self.skipTest("Set BREAKIT_G10_URL and BREAKIT_G10_PASSWORD to run against Group 10")
        _, h0, c1, _ = send(base, "GET", "/login")
        st1, _, c1, _ = send(base, "POST", "/login",
                             {"csrf_token": extract_csrf(h0), "username": "guest.olivia", "password": pw}, c1)
        self.assertEqual(st1, 302, "Initial login as guest.olivia failed")
        tok_olivia = c1["sg_session"]
        try:
            _, h1, c1, _ = send(base, "GET", "/", cookies=c1)
            st2, _, c2, _ = send(base, "POST", "/login",
                                 {"csrf_token": extract_csrf(h1), "username": "guest.liam", "password": pw}, c1)
            self.assertEqual(st2, 302)
            _, h2, c2, _ = send(base, "GET", "/", cookies=c2)
            send(base, "POST", "/logout", {"csrf_token": extract_csrf(h2)}, c2)
            st_replay, body, _, _ = send(base, "GET", "/me/visits", cookies={"sg_session": tok_olivia})
            self.assertEqual(
                st_replay, 302,
                f"BREAK CONFIRMED (SR-5/CWE-613): prior guest.olivia sg_session remained active "
                f"(HTTP {st_replay}, exposes guest.olivia={'guest.olivia' in body}) after re-login as guest.liam and logout",
            )
        finally:
            _, ho, co, _ = send(base, "GET", "/", cookies={"sg_session": tok_olivia})
            if extract_csrf(ho):
                send(base, "POST", "/logout", {"csrf_token": extract_csrf(ho)}, co)
