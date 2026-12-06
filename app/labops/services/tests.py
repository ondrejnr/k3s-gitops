import io
import os
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db.utils import OperationalError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from mozilla_django_oidc.auth import OIDCAuthenticationBackend

from .management.commands import update_statuses
from .management.commands.update_statuses import compute_status, wait_for_database
from .models import Service


class ServiceCatalogTests(TestCase):
    def setUp(self):
        self.service = Service.objects.create(
            name="Demo website",
            slug="demo-website",
            environment=Service.Environment.PRODUCTION,
            namespace="demo",
            url="https://example.test/demo",
            owner="Lab",
            deployed_version="1.0.0",
            status=Service.Status.HEALTHY,
        )

    def test_service_list_shows_catalog_entry(self):
        response = self.client.get(reverse("services:list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Demo website")
        self.assertContains(response, "Semaphore")
        self.assertContains(response, "PostgreSQL HA")
        self.assertContains(response, "1.0.0")

    def test_service_detail_shows_operational_metadata(self):
        response = self.client.get(self.service.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "demo")
        self.assertContains(response, "Healthy")

    def test_service_detail_shows_dashboard_and_runbook_links(self):
        self.service.dashboard_url = "https://headlamp.example.test/demo"
        self.service.runbook_url = "https://gitlab.example.test/runbooks#demo"
        self.service.save()

        response = self.client.get(self.service.get_absolute_url())

        self.assertContains(response, "Dashboard")
        self.assertContains(response, "Runbook")

    def test_health_endpoint_does_not_require_database(self):
        response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_ready_endpoint_checks_database(self):
        response = self.client.get("/readyz")

        self.assertEqual(response.status_code, 200)
        self.assertJSONEqual(response.content, {"status": "ready"})

    def test_bootstrap_admin_updates_email_without_resetting_password(self):
        user = get_user_model().objects.create_superuser(
            username="labops-admin",
            email="admin@localhost",
            password="existing-password",
        )
        bootstrap_environment = {
            "LABOPS_ADMIN_USERNAME": "labops-admin",
            "LABOPS_ADMIN_PASSWORD": "bootstrap-password",
            "LABOPS_ADMIN_EMAIL": "admin@k3s-lab.local",
        }

        with patch.dict(os.environ, bootstrap_environment):
            call_command("bootstrap_admin", stdout=io.StringIO())

        user.refresh_from_db()
        self.assertEqual(user.email, "admin@k3s-lab.local")
        self.assertTrue(user.check_password("existing-password"))

    @override_settings(LABOPS_OIDC_ENABLED=True)
    def test_admin_login_redirects_to_oidc_by_default(self):
        response = self.client.get("/labops/admin/login/")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/labops/oidc/authenticate/", response["Location"])

    @override_settings(LABOPS_OIDC_ENABLED=True)
    def test_admin_login_keeps_local_break_glass_route(self):
        response = self.client.get("/labops/admin/login/?local=1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Log in")

    @override_settings(
        OIDC_OP_TOKEN_ENDPOINT="https://authentik.example.test/token/",
        OIDC_OP_USER_ENDPOINT="https://authentik.example.test/userinfo/",
        OIDC_OP_JWKS_ENDPOINT="https://authentik.example.test/jwks/",
        OIDC_RP_CLIENT_ID="labops-test",
        OIDC_RP_CLIENT_SECRET="test-secret",
        OIDC_RP_SIGN_ALGO="RS256",
        OIDC_VERIFY_SSL="/run/oidc-ca/ca.crt",
    )
    def test_oidc_userinfo_uses_custom_ca_bundle(self):
        response = Mock()
        response.headers = {}
        response.json.return_value = {"sub": "labops-admin"}

        with patch(
            "mozilla_django_oidc.auth.requests.get", return_value=response
        ) as request:
            userinfo = OIDCAuthenticationBackend().get_userinfo(
                "access-token", "id-token", {}
            )

        self.assertEqual(userinfo, {"sub": "labops-admin"})
        self.assertEqual(
            request.call_args.kwargs["verify"], "/run/oidc-ca/ca.crt"
        )


class WaitForDatabaseTests(SimpleTestCase):
    def test_retries_until_the_connection_is_established(self):
        connection = Mock()
        connection.ensure_connection.side_effect = [OperationalError("timeout"), None]

        with patch.object(update_statuses, "connections", {"default": connection}):
            wait_for_database(timeout=10, interval=0)

        self.assertEqual(connection.ensure_connection.call_count, 2)
        connection.close.assert_called_once_with()

    def test_raises_when_the_database_never_comes_back(self):
        connection = Mock()
        connection.ensure_connection.side_effect = OperationalError("timeout")

        with patch.object(update_statuses, "connections", {"default": connection}):
            with self.assertRaises(OperationalError):
                wait_for_database(timeout=0, interval=0)


class StatusComputationTests(TestCase):
    def test_healthy_when_all_workloads_ready(self):
        workloads = [
            {"kind": "Deployment", "name": "one", "desired": 1, "ready": 1, "available": 1},
            {"kind": "Deployment", "name": "two", "desired": 2, "ready": 2, "available": 2},
        ]

        self.assertEqual(compute_status(workloads), Service.Status.HEALTHY)

    def test_degraded_when_a_replica_is_missing(self):
        workloads = [
            {"kind": "Deployment", "name": "one", "desired": 2, "ready": 1, "available": 1},
        ]

        self.assertEqual(compute_status(workloads), Service.Status.DEGRADED)

    def test_degraded_without_workloads(self):
        self.assertEqual(compute_status([]), Service.Status.DEGRADED)

    def test_degraded_when_flux_or_database_is_unready(self):
        workloads = [
            {"kind": "Deployment", "name": "one", "desired": 1, "ready": 1, "available": 1},
        ]

        self.assertEqual(
            compute_status(workloads, flux_ready=False), Service.Status.DEGRADED
        )
        self.assertEqual(
            compute_status(workloads, database_ready=False), Service.Status.DEGRADED
        )
