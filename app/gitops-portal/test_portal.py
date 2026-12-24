import os
import tempfile
import unittest

os.environ.setdefault("PORTAL_GITLAB_TOKEN", "test-token")
os.environ.setdefault("PORTAL_AUDIT_DB", os.path.join(tempfile.gettempdir(), "portal-test.db"))

import portal  # noqa: E402


class PortalTests(unittest.TestCase):
    def test_set_lab_revision_updates_default(self):
        src = 'variable "lab_revision" {\n  type = string\n  default = "v2"\n}\n'
        result, old = portal.set_lab_revision(src, "v3")
        self.assertEqual(old, "v2")
        self.assertIn('default = "v3"', result)
        self.assertNotIn('default = "v2"', result)

    def test_set_lab_revision_rejects_same_version(self):
        src = 'variable "lab_revision" {\n  default = "v2"\n}\n'
        with self.assertRaises(portal.PortalError):
            portal.set_lab_revision(src, "v2")

    def test_validate_request(self):
        portal.validate_request("stategraph-lab", "v3", "jesenne menu")
        with self.assertRaises(portal.PortalError):
            portal.validate_request("stategraph-lab", "v9", "x")
        with self.assertRaises(portal.PortalError):
            portal.validate_request("unknown", "v3", "nazov")
        with self.assertRaises(portal.PortalError):
            portal.validate_request("stategraph-lab", "v3", "bad/name")

    def test_make_branch(self):
        branch = portal.make_branch("stategraph-lab", "v3", "Jesenne menu 2026")
        self.assertTrue(branch.startswith("portal/stategraph-lab-v3-jesenne-menu-2026-"))

    def test_signed_session_round_trip_and_tamper(self):
        payload = {"sub": "abc", "username": "labops-admin", "exp": 9999999999}
        token = portal.sign_json(payload, "secret")
        self.assertEqual(portal.verify_json(token, "secret")["username"], "labops-admin")
        self.assertIsNone(portal.verify_json(token + "x", "secret"))
        self.assertIsNone(portal.verify_json(token, "wrong-secret"))
        self.assertIsNone(portal.verify_json("", "secret"))
        self.assertIsNone(portal.verify_json(portal.sign_json({"exp": 1}, "secret"), "secret"))

    def test_audit_store_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = portal.AuditStore(os.path.join(tmp, "audit.db"))
            entry = {
                "ts": "2026-01-01T00:00:00+00:00", "actor": "portal", "client_ip": "127.0.0.1",
                "action": "create_mr", "target": "stategraph-lab", "change_name": "test",
                "menu_version": "v3", "status": "success", "detail": "ok", "branch": "portal/test",
                "mr_iid": 7, "mr_url": "https://example/mr/7",
            }
            store.record(entry)
            rows = store.recent()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mr_iid"], 7)
            self.assertEqual(rows[0]["target"], "stategraph-lab")


if __name__ == "__main__":
    unittest.main()
