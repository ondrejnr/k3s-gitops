# LabOps

LabOps is a private Django service inventory for the K3s lab. It records service URLs, namespaces, environments, owners, deployed versions, notes, and an operator-maintained status. The initial migration registers the demo app, Semaphore, and the PostgreSQL cluster with status `Unknown`.

The first release does not query or modify the Kubernetes API. The web workload has no service-account token and its status field is informational until a separate read-only integration is added.

## Local Development

From `app/labops`, create a virtual environment and install `requirements.txt`. For local SQLite development, set `DJANGO_DEBUG=true`, run `python manage.py migrate`, then `python manage.py createsuperuser` and `python manage.py runserver`. The local-only fallback key is not accepted when `DEBUG` is disabled.

## Deployment

GitLab CI runs Django checks, verifies migration consistency, executes application tests, and builds the non-root image. The default-branch image is published with the commit SHA and a `main-<pipeline IID>-<short SHA>` tag, and the pipeline exports its immutable registry digest. Flux deploys only the digest-pinned image; its image automation updates the pin through an auto-merged `chore(images)` merge request (see [gitops-delivery.md](gitops-delivery.md)).

In the cluster, LabOps runs in its own namespace and uses a separate retained database and login in the existing CloudNativePG cluster. Django applies migrations at container startup, then creates the initial administrator from the SOPS-encrypted bootstrap Secret if that account does not already exist. The bootstrap password is not reset on later restarts.

The service is routed through the existing Traefik ingress at `https://192.168.93.10/labops/` and uses a namespace-local SOPS-encrypted copy of the lab's internal TLS certificate. It does not require router, DNS, or WAN changes. Only the Windows host with a route to the VMware NAT network can reach that ingress by default.