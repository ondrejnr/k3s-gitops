import io
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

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