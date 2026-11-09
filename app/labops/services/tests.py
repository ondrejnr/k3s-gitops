from django.test import TestCase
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