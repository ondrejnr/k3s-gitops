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

    def test_set_menu_resource_inserts_and_updates(self):
        src = (
            'variable "lab_revision" {\n  default = "v3"\n}\n\n'
            'output "sandbox_inventory" {\n  value = "ok"\n}\n'
        )
        result, detail = portal.set_menu_resource(src, "lab-cafe")
        self.assertIn('resource "random_pet" "menu" {', result)
        self.assertIn('prefix = "lab-cafe"', result)
        self.assertIn('output "menu_id" {', result)
        self.assertLess(result.index('resource "random_pet" "menu"'), result.index('output "sandbox_inventory"'))
        self.assertIn("prefix=lab-cafe", detail)
        updated, detail = portal.set_menu_resource(result, "lab-special")
        self.assertIn('prefix = "lab-special"', updated)
        self.assertNotIn('prefix = "lab-cafe"', updated)
        self.assertEqual(updated.count('resource "random_pet" "menu" {'), 1)
        self.assertIn("lab-cafe -> lab-special", detail)
        with self.assertRaises(portal.PortalError):
            portal.set_menu_resource(updated, "lab-special")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_resource(src, "bad-prefix")

    def test_add_policy_guard_is_idempotent_guarded(self):
        src = "package main\n\nviolation contains msg if {\n  false\n}\n"
        result, detail = portal.add_policy_guard(src)
        self.assertIn(portal.POLICY_GUARD_MARKER, result)
        self.assertIn("random_pet length must be at most 4", result)
        self.assertIn("change.change.after.length > 4", result)
        self.assertIn("policy/main.rego", detail)
        with self.assertRaises(portal.PortalError):
            portal.add_policy_guard(result)

    def test_add_policy_guard_output_touches_terraform_dir(self):
        main_src = 'variable "lab_revision" {\n  default = "v3"\n}\n'
        updated, detail = portal.add_policy_guard_output(main_src)
        self.assertIn('output "policy_guard" {', updated)
        self.assertIn('"random_pet.length <= 4"', updated)
        self.assertIn("stategraph-lab/main.tf", detail)
        with self.assertRaises(portal.PortalError):
            portal.add_policy_guard_output(updated)

    def test_template_availability(self):
        main_src = 'variable "lab_revision" {\n  default = "v3"\n}\n'
        rego_src = "package main\n"
        release = portal.TEMPLATES_BY_ID["release-v3"]
        rollback = portal.TEMPLATES_BY_ID["rollback-v2"]
        self.assertEqual(portal.template_available(release, main_src, rego_src)[0], False)
        self.assertEqual(portal.template_available(rollback, main_src, rego_src)[0], True)
        self.assertEqual(portal.get_lab_revision(main_src), "v3")
        self.assertEqual(portal.template_available(portal.TEMPLATES_BY_ID["add-menu"], main_src, rego_src)[0], True)
        with_menu, _ = portal.set_menu_resource(main_src, "lab-menu")
        self.assertEqual(portal.template_available(portal.TEMPLATES_BY_ID["add-menu"], with_menu, rego_src)[0], True)
        with_rego, _ = portal.add_policy_guard(rego_src)
        self.assertEqual(portal.template_available(portal.TEMPLATES_BY_ID["policy-guard"], main_src, with_rego)[0], False)
        main_with_output, _ = portal.add_policy_guard_output(main_src)
        self.assertEqual(portal.template_available(portal.TEMPLATES_BY_ID["policy-guard"], main_with_output, rego_src)[0], False)

    def test_validate_change_name(self):
        portal.validate_change_name("jesenne menu 2026")
        with self.assertRaises(portal.PortalError):
            portal.validate_change_name("x")
        with self.assertRaises(portal.PortalError):
            portal.validate_change_name("bad/name")
        with self.assertRaises(portal.PortalError):
            portal.validate_change_name("a" * 61)

    def test_make_branch(self):
        branch = portal.make_branch("release-v3", "Jesenne menu 2026")
        self.assertTrue(branch.startswith("portal/release-v3-jesenne-menu-2026-"))

    def test_signed_session_round_trip_and_tamper(self):
        payload = {"sub": "abc", "username": "labops-admin", "exp": 9999999999}
        token = portal.sign_json(payload, "secret")
        self.assertEqual(portal.verify_json(token, "secret")["username"], "labops-admin")
        self.assertIsNone(portal.verify_json(token + "x", "secret"))
        self.assertIsNone(portal.verify_json(token, "wrong-secret"))
        self.assertIsNone(portal.verify_json("", "secret"))
        self.assertIsNone(portal.verify_json(portal.sign_json({"exp": 1}, "secret"), "secret"))

    def test_audit_store_round_trip_and_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = portal.AuditStore(os.path.join(tmp, "audit.db"))
            entry = {
                "ts": "2026-01-01T00:00:00+00:00", "actor": "portal", "client_ip": "127.0.0.1",
                "action": "create_mr", "target": "stategraph-lab", "template_id": "release-v3",
                "change_name": "test", "menu_version": "v3", "status": "success", "detail": "ok",
                "branch": "portal/test", "mr_iid": 7, "mr_url": "https://example/mr/7",
            }
            store.record(entry)
            rows = store.recent()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mr_iid"], 7)
            self.assertEqual(rows[0]["template_id"], "release-v3")
            failed = dict(entry, status="error", detail="fail", mr_iid=None)
            store.record(failed)
            stats = store.stats()
            self.assertEqual(stats, {"total": 2, "success": 1, "error": 1})

    def test_audit_store_migrates_old_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "audit.db")
            import sqlite3
            conn = sqlite3.connect(db)
            conn.execute(
                """CREATE TABLE audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL,
                    client_ip TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
                    change_name TEXT NOT NULL, menu_version TEXT NOT NULL, status TEXT NOT NULL,
                    detail TEXT NOT NULL, branch TEXT NOT NULL DEFAULT '',
                    mr_iid INTEGER, mr_url TEXT NOT NULL DEFAULT ''
                )"""
            )
            conn.commit()
            conn.close()
            store = portal.AuditStore(db)
            entry = {
                "ts": "2026-01-01T00:00:00+00:00", "actor": "portal", "client_ip": "127.0.0.1",
                "action": "create_mr", "target": "stategraph-lab", "template_id": "add-menu",
                "change_name": "test", "menu_version": "v3", "status": "success", "detail": "ok",
                "branch": "portal/test", "mr_iid": 7, "mr_url": "https://example/mr/7",
            }
            store.record(entry)
            self.assertEqual(store.recent()[0]["template_id"], "add-menu")

    def test_html_page_renders_templates(self):
        states = []
        for t in portal.TEMPLATES:
            available = t["id"] != "release-v3"
            states.append({"template": t, "available": available, "reason": "" if available else "Verzia v3 je už na main"})
        body = portal.html_page(
            [], "labops-admin", actor_name="Lab Ops", template_states=states,
            current_rev="v3", open_mrs=2, stats={"total": 5, "success": 4, "error": 1},
        )
        self.assertIn("Vyber šablónu zmeny", body)
        self.assertIn("data-template-id=\"rollback-v2\"", body)
        self.assertIn("Šablóna", body)
        self.assertIn("rollback-v2", body)
        self.assertIn("/static/style.css", body)
        self.assertIn("Verzia v3 je už na main", body)
        self.assertIn("<strong>labops-admin</strong>", body)

    def test_unavailable_template_falls_back_to_ready_one(self):
        states = []
        for t in portal.TEMPLATES:
            available = t["id"] != "release-v3"
            states.append({"template": t, "available": available, "reason": "" if available else "Verzia v3 je už na main"})
        body = portal.html_page(
            [], "labops-admin", form={"template_id": "release-v3", "change_name": "test"},
            template_states=states,
        )
        self.assertIn('id="preview-template">Rollback na v2<', body)
        self.assertIn('value="rollback-v2" checked', body)

    def test_apply_gate_state(self):
        plan_ok = {"name": "terrateam_job", "status": "success"}
        apply_pending = {"name": "stategraph apply", "status": "pending"}
        apply_done = {"name": "stategraph apply", "status": "success"}
        self.assertEqual(portal.apply_gate_state([apply_pending, plan_ok]), "needs_apply")
        self.assertEqual(portal.apply_gate_state([apply_done, plan_ok]), "done")
        self.assertEqual(portal.apply_gate_state([plan_ok]), "needs_apply")
        self.assertEqual(portal.apply_gate_state([{"name": "terrateam_job", "status": "running"}, apply_pending]), "not_ready")
        self.assertEqual(portal.apply_gate_state([{"name": "terrateam_job", "status": "failed"}, apply_pending]), "not_ready")
        self.assertEqual(portal.apply_gate_state([{"name": "stategraph apply", "status": "failed"}, plan_ok]), "failed")

    def test_auto_apply_comments_after_merge_and_cleans_branch(self):
        class FakeGitLab:
            def __init__(self):
                self.notes = []
                self.deleted = []
                self.statuses = [
                    {"name": "stategraph apply", "status": "pending"},
                    {"name": "terrateam_job", "status": "success"},
                ]

            def get_merge_request(self, iid):
                return {"iid": iid, "state": "merged", "sha": "abc123", "source_branch": "portal/test"}

            def get_commit_statuses(self, sha):
                return list(self.statuses)

            def branch_exists(self, branch):
                return branch not in self.deleted

            def create_merge_request_note(self, iid, body):
                self.notes.append((iid, body))
                return {"id": 1}

            def delete_branch(self, branch):
                self.deleted.append(branch)

        with tempfile.TemporaryDirectory() as tmp:
            store = portal.AuditStore(os.path.join(tmp, "audit.db"))
            store.record({
                "ts": "2026-01-01T00:00:00+00:00", "actor": "labops-admin", "client_ip": "127.0.0.1",
                "action": "create_mr", "target": "stategraph-lab", "template_id": "add-menu",
                "change_name": "test", "menu_version": "prefix=lab-special", "status": "success",
                "detail": "ok", "branch": "portal/add-menu-test", "mr_iid": 19,
                "mr_url": "https://example/mr/19",
            })
            gitlab = FakeGitLab()
            portal.auto_apply_once(store, gitlab)
            self.assertEqual(gitlab.notes, [(19, "stategraph apply")])
            self.assertEqual(gitlab.deleted, [])
            self.assertEqual(store.apply_state(19)["state"], "requested")
            actions = [r["action"] for r in store.recent()]
            self.assertEqual(actions.count("stategraph_apply"), 1)
            self.assertEqual(store.recent()[0]["template_id"], "add-menu")

            portal.auto_apply_once(store, gitlab)
            self.assertEqual(len(gitlab.notes), 1)

            gitlab.statuses = [
                {"name": "stategraph apply", "status": "success"},
                {"name": "terrateam_job", "status": "success"},
            ]
            portal.auto_apply_once(store, gitlab)
            self.assertEqual(store.apply_state(19)["state"], "done")
            self.assertEqual(gitlab.deleted, ["portal/add-menu-test"])

    def test_auto_apply_skips_open_mr_and_non_portal_branch(self):
        class FakeGitLab:
            def __init__(self):
                self.notes = []
                self.deleted = []

            def get_merge_request(self, iid):
                return {"iid": iid, "state": "merged", "sha": "abc123", "source_branch": "feature/x"}

            def get_commit_statuses(self, sha):
                return [
                    {"name": "stategraph apply", "status": "pending"},
                    {"name": "terrateam_job", "status": "success"},
                ]

            def branch_exists(self, branch):
                return branch == "portal/still-exists"

            def create_merge_request_note(self, iid, body):
                self.notes.append((iid, body))

            def delete_branch(self, branch):
                self.deleted.append(branch)

        with tempfile.TemporaryDirectory() as tmp:
            store = portal.AuditStore(os.path.join(tmp, "audit.db"))
            for iid, branch in ((20, "feature/x"), (21, "portal/deleted-branch")):
                store.record({
                    "ts": "2026-01-01T00:00:00+00:00", "actor": "labops-admin", "client_ip": "127.0.0.1",
                    "action": "create_mr", "target": "stategraph-lab", "template_id": "add-menu",
                    "change_name": "test", "menu_version": "v3", "status": "success",
                    "detail": "ok", "branch": branch, "mr_iid": iid, "mr_url": "",
                })
            gitlab = FakeGitLab()
            portal.auto_apply_once(store, gitlab)
            self.assertEqual(gitlab.notes, [])
            self.assertEqual(store.apply_state(20)["state"], "skipped")
            self.assertEqual(store.apply_state(21)["state"], "skipped")


SAMPLE_MAIN = '''terraform {
  required_providers {
    random = {
      source  = "hashicorp/random"
      version = "3.7.2"
    }
  }
}

variable "lab_revision" {
  type    = string
  default = "v2"
}

resource "random_pet" "network" {
  prefix = "lab-network"
  length = 2
}

resource "random_pet" "app" {
  prefix = "lab-app"
  length = 2
}

resource "terraform_data" "app_config" {
  input = {
    network_id = random_pet.network.id
    app_id     = random_pet.app.id
    revision   = var.lab_revision
  }
}

output "sandbox_inventory" {
  value = "ok"
}
'''


class TemplateTransformTests(unittest.TestCase):
    def test_set_release_channel_adds_updates_and_rejects_same(self):
        updated, detail = portal.set_release_channel(SAMPLE_MAIN, "prod")
        self.assertIn('    channel = "prod"', updated)
        self.assertEqual(portal.get_app_config_attr(updated, "channel"), "prod")
        self.assertIn("channel added (prod)", detail)
        updated2, detail2 = portal.set_release_channel(updated, "staging")
        self.assertEqual(portal.get_app_config_attr(updated2, "channel"), "staging")
        self.assertNotIn('channel = "prod"', updated2)
        self.assertIn("prod -> staging", detail2)
        with self.assertRaises(portal.PortalError):
            portal.set_release_channel(updated2, "staging")
        with self.assertRaises(portal.PortalError):
            portal.set_release_channel(updated2, "bad")

    def test_set_release_note_validates_and_updates(self):
        updated, detail = portal.set_release_note(SAMPLE_MAIN, "jesenne-menu-2026")
        self.assertIn('    release_note = "jesenne-menu-2026"', updated)
        self.assertIn("release_note added", detail)
        updated2, detail2 = portal.set_release_note(updated, "zima-2026")
        self.assertIn("jesenne-menu-2026", detail2)
        self.assertEqual(portal.get_app_config_attr(updated2, "release_note"), "zima-2026")
        with self.assertRaises(portal.PortalError):
            portal.set_release_note(updated2, "zima-2026")
        for bad in ("", "ab", 'x"y', "x\\y", "a" * 81):
            with self.assertRaises(portal.PortalError):
                portal.set_release_note(SAMPLE_MAIN, bad)

    def test_set_menu_item_inserts_updates_and_validates(self):
        updated, detail = portal.set_menu_item(SAMPLE_MAIN, "Latte", "coffee", "3.5")
        self.assertIn('resource "terraform_data" "menu_item" {', updated)
        self.assertIn('price    = 3.50', updated)
        self.assertIn("menu_item added", detail)
        self.assertLess(
            updated.index('resource "terraform_data" "menu_item"'),
            updated.index('output "sandbox_inventory"'),
        )
        updated2, detail2 = portal.set_menu_item(updated, "Zeleny caj", "tea", "2.75")
        self.assertEqual(updated2.count('resource "terraform_data" "menu_item" {'), 1)
        self.assertIn('name     = "Zeleny caj"', updated2)
        self.assertIn("menu_item updated", detail2)
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(updated2, "Zeleny caj", "tea", "2.75")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(SAMPLE_MAIN, "Latte", "coffee", "100")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(SAMPLE_MAIN, "Latte", "coffee", "0.10")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(SAMPLE_MAIN, "Latte", "coffee", "3.999")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(SAMPLE_MAIN, 'Latte"x', "coffee", "3.50")
        with self.assertRaises(portal.PortalError):
            portal.set_menu_item(SAMPLE_MAIN, "Latte", "soup", "3.50")

    def test_add_local_menu_file_adds_provider_and_resource_once(self):
        updated, detail = portal.add_local_menu_file(SAMPLE_MAIN)
        self.assertIn('    local = {', updated)
        self.assertIn('source  = "hashicorp/local"', updated)
        self.assertIn('resource "local_file" "menu" {', updated)
        self.assertIn('content         = "Cafe Lab menu\\nrevision: ${var.lab_revision}\\n"', updated)
        self.assertLess(
            updated.index('resource "local_file" "menu"'),
            updated.index('output "sandbox_inventory"'),
        )
        self.assertIn("local_file.menu", detail)
        with self.assertRaises(portal.PortalError):
            portal.add_local_menu_file(updated)
        self.assertEqual(portal.template_available(portal.TEMPLATES_BY_ID["menu-file"], updated, "package main\n")[0], False)

    def test_policy_blast_radius_adds_rule_output_and_guards(self):
        rego = "package main\n"
        updated, detail = portal.add_policy_blast_radius(rego)
        self.assertIn(portal.BLAST_RADIUS_MARKER, updated)
        self.assertIn('c.change.actions != ["no-op"]', updated)
        self.assertIn("count(changed) > 5", updated)
        with self.assertRaises(portal.PortalError):
            portal.add_policy_blast_radius(updated)
        main_updated, main_detail = portal.add_policy_touch_output(
            SAMPLE_MAIN, "policy_blast_radius", '"max 5 resource changes"'
        )
        self.assertIn('output "policy_blast_radius" {', main_updated)
        self.assertIn("stategraph-lab/main.tf", main_detail)
        with self.assertRaises(portal.PortalError):
            portal.add_policy_touch_output(main_updated, "policy_blast_radius", '"x"')
        self.assertEqual(
            portal.template_available(portal.TEMPLATES_BY_ID["policy-blast-radius"], SAMPLE_MAIN, rego)[0], True
        )
        self.assertEqual(
            portal.template_available(portal.TEMPLATES_BY_ID["policy-blast-radius"], main_updated, rego)[0], False
        )
        self.assertEqual(
            portal.template_available(portal.TEMPLATES_BY_ID["policy-blast-radius"], SAMPLE_MAIN, updated)[0], False
        )

    def test_policy_menu_prefix_adds_allowlist_rule_and_output(self):
        rego = "package main\n"
        updated, detail = portal.add_policy_menu_prefix(rego)
        self.assertIn(portal.MENU_PREFIX_MARKER, updated)
        self.assertIn('allowed_menu_prefixes := {"lab-menu", "lab-cafe", "lab-special"}', updated)
        self.assertIn('change.address == "random_pet.menu"', updated)
        self.assertIn("not allowed_menu_prefixes[change.change.after.prefix]", updated)
        with self.assertRaises(portal.PortalError):
            portal.add_policy_menu_prefix(updated)
        main_updated, _ = portal.add_policy_touch_output(
            SAMPLE_MAIN, "policy_menu_prefix", '"lab-menu, lab-cafe, lab-special"'
        )
        self.assertIn('output "policy_menu_prefix" {', main_updated)
        self.assertEqual(
            portal.template_available(portal.TEMPLATES_BY_ID["policy-menu-prefix"], SAMPLE_MAIN, updated)[0], False
        )
        self.assertEqual(
            portal.template_available(portal.TEMPLATES_BY_ID["policy-menu-prefix"], main_updated, rego)[0], False
        )

    def test_new_templates_render_text_and_number_fields(self):
        body = portal.html_page([], "labops-admin", form={"template_id": "menu-item"})
        self.assertIn('type="text" id="field-menu-item-item_name"', body)
        self.assertIn('type="number" id="field-menu-item-price"', body)
        self.assertIn('name="item_name"', body)
        self.assertIn('name="price"', body)
        self.assertIn('data-template-id="menu-file"', body)
        self.assertIn('data-template-id="policy-menu-prefix"', body)
        self.assertIn('data-template-action="set_local_menu_file"', body)
        self.assertIn('type="text" id="field-release-note-note"', body)


if __name__ == "__main__":
    unittest.main()
