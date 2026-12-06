"""Update LabOps service statuses from the in-cluster Kubernetes API."""

import json
import logging
import os
import ssl
import time
import urllib.request

from django.core.management.base import BaseCommand
from django.db import connections
from django.db.utils import OperationalError

from services.models import Service

SERVICEACCOUNT_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_RETRY_SECONDS = 60
DATABASE_RETRY_INTERVAL = 2.0


def wait_for_database(timeout=None, interval=DATABASE_RETRY_INTERVAL):
    """Block until PostgreSQL accepts connections.

    A CloudNativePG restart or failover can outlast a single connect attempt, and
    a CronJob run that fails on the first try leaves a failed Job behind that
    keeps the KubeJobFailed alert firing.
    """
    if timeout is None:
        timeout = int(
            os.environ.get(
                "DATABASE_CONNECT_RETRY_SECONDS", DEFAULT_DATABASE_RETRY_SECONDS
            )
        )
    deadline = time.monotonic() + timeout
    connection = connections["default"]
    while True:
        try:
            connection.ensure_connection()
            return
        except OperationalError as error:
            connection.close()
            if time.monotonic() >= deadline:
                raise
            logger.warning(
                "Database not reachable (%s); retrying in %ss", error, interval
            )
            time.sleep(interval)


def compute_status(workloads, flux_ready=True, database_ready=True):
    """Return a Service status for gathered workload state.

    Workloads are dicts with desired/ready/available replicas. A namespace
    without any workloads or pods counts as degraded so that missing services
    stand out instead of silently showing Healthy.
    """
    if not flux_ready or not database_ready:
        return Service.Status.DEGRADED
    if not workloads:
        return Service.Status.DEGRADED
    for workload in workloads:
        desired = workload.get("desired") or 0
        ready = workload.get("ready") or 0
        available = workload.get("available") or 0
        if desired > 0 and (ready != desired or available != desired):
            return Service.Status.DEGRADED
    return Service.Status.HEALTHY


class ClusterClient:
    def __init__(self):
        host = os.environ.get("KUBERNETES_SERVICE_HOST")
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        if not host:
            raise RuntimeError("KUBERNETES_SERVICE_HOST is not set; run inside the cluster")
        self.api = f"https://{host}:{port}"
        token_path = os.path.join(SERVICEACCOUNT_DIR, "token")
        ca_path = os.path.join(SERVICEACCOUNT_DIR, "ca.crt")
        with open(token_path, encoding="utf-8") as token_file:
            self.token = token_file.read().strip()
        self.context = ssl.create_default_context(cafile=ca_path)

    def get(self, path):
        request = urllib.request.Request(
            self.api + path,
            headers={"Authorization": f"Bearer {self.token}"},
        )
        with urllib.request.urlopen(request, context=self.context, timeout=15) as response:
            return json.load(response)

    def workloads_for(self, namespace):
        workloads = []
        for resource, replica_fields in (
            ("deployments", ("spec.replicas", "status.readyReplicas", "status.availableReplicas")),
            ("statefulsets", ("spec.replicas", "status.readyReplicas", "status.availableReplicas")),
        ):
            listing = self.get(
                f"/apis/apps/v1/namespaces/{namespace}/{resource}?limit=500"
            )
            for item in listing.get("items", []):
                desired = _pick(item, replica_fields[0])
                if not desired:
                    continue
                workloads.append(
                    {
                        "kind": item.get("kind") or resource,
                        "name": item["metadata"]["name"],
                        "desired": desired,
                        "ready": _pick(item, replica_fields[1]) or 0,
                        "available": _pick(item, replica_fields[2]) or 0,
                    }
                )
        if not workloads:
            pods = self.get(f"/api/v1/namespaces/{namespace}/pods?limit=500")
            ready_pods = 0
            for pod in pods.get("items", []):
                if pod.get("status", {}).get("phase") not in ("Running", "Succeeded"):
                    continue
                conditions = pod.get("status", {}).get("conditions", [])
                if any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions):
                    ready_pods += 1
            if ready_pods:
                workloads.append(
                    {"kind": "Pods", "name": "all", "desired": ready_pods, "ready": ready_pods, "available": ready_pods}
                )
        return workloads

    def flux_ready(self):
        for path in (
            "/apis/kustomize.toolkit.fluxcd.io/v1/kustomizations?limit=500",
            "/apis/helm.toolkit.fluxcd.io/v2/helmreleases?limit=500",
        ):
            for item in self.get(path).get("items", []):
                conditions = item.get("status", {}).get("conditions", [])
                if not any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions):
                    return False
        return True

    def database_ready(self):
        cluster = self.get(
            "/apis/postgresql.cnpg.io/v1/namespaces/postgres-lab/clusters/pg-ha-lab"
        )
        ready = cluster.get("status", {}).get("readyInstances") or 0
        instances = cluster.get("status", {}).get("instances") or 0
        return ready >= instances > 0


def _pick(mapping, dotted_path):
    value = mapping
    for part in dotted_path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


class Command(BaseCommand):
    help = "Update service statuses from the current Kubernetes cluster state"

    def handle(self, *args, **options):
        wait_for_database()
        client = ClusterClient()
        flux_ready = client.flux_ready()
        database_ready = client.database_ready()
        updated = skipped = 0
        for service in Service.objects.all():
            if service.status == Service.Status.MAINTENANCE:
                skipped += 1
                continue
            if service.slug == "flux":
                status = compute_status(client.workloads_for(service.namespace), flux_ready=flux_ready)
            elif service.slug == "postgresql-ha":
                status = compute_status(client.workloads_for(service.namespace), database_ready=database_ready)
            else:
                status = compute_status(client.workloads_for(service.namespace))
            if service.status != status:
                service.status = status
                service.save(update_fields=("status", "updated_at"))
                updated += 1
                self.stdout.write(f"{service.slug}: {service.status} -> {status}")
        self.stdout.write(
            self.style.SUCCESS(
                f"Status sync complete: {updated} updated, {skipped} maintenance skipped"
            )
        )
