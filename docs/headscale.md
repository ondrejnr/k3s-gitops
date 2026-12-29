# Headscale + Headplane

A self-hosted [Tailscale](https://tailscale.com) control server ([Headscale](https://headscale.net)) with its web UI ([Headplane](https://headplane.net)), deployed 2026-12-29. This is a **separate, optional tailnet** for laptops and phones: the cluster's own node link stays the manual WireGuard tunnel `wg-cloud` (see [k3s-network-recovery.md](k3s-network-recovery.md)), which Headscale does not replace or touch.

| What | Where |
| --- | --- |
| Headplane UI | `https://192.168.93.10/admin` (lab SSO, oauth2-proxy forward-auth) |
| Headscale control server | `http://164.5.250.37:30800` (hostPort on the `cloud-worker` pod, public edge) |
| Manifests | [clusters/k3s-lab/headscale/](../clusters/k3s-lab/headscale/) |
| Secrets | `clusters/k3s-lab/secrets/headplane-secrets.sops.yaml` (cookie secret, Headscale API key) |

## Components

| Component | Role | Placement |
| --- | --- | --- |
| Headscale 0.29.9 | Tailscale control server: node registry, Noise key exchange, pre-auth keys, MagicDNS `*.tailnet.k3s-lab.internal`, SQLite on a 1Gi local-path PVC | `cloud-worker` |
| Headplane 0.8.4 | Web UI in **limited mode** (API-only): machines, users, pre-auth keys, ACLs; no Docker/K8s/proc integration | `cloud-worker` |

## Access

- **UI**: `https://192.168.93.10/admin` redirects to Authentik sign-in (group `labops-sso-admins` through the oauth2-proxy forward-auth gate, the same pattern as Radar). oauth2-proxy injects `X-Auth-Request-*` headers; Headplane's `proxy_auth` trusts them from the pod CIDR (`10.42.0.0/16`) and maps the SSO user to a Headplane session. The first signed-in user becomes the **owner**.
- **Tailnet clients** (laptops, phones with the Tailscale app): `tailscale up --login-server http://164.5.250.37:30800`. The Noise protocol is a plain TCP stream, so it cannot go through the nginx ingress. The pod exposes **hostPort 30800** (with `NET_BIND_SERVICE`) on `cloud-worker`, the public edge node — a NodePort/LoadBalancer port would only bind on `k3s-cp` (k3s ServiceLB runs there), which is unreachable from the internet. Port 30800 is open on the public edge firewall (`/etc/nftables/lab-edge.nft` on `cloud-worker`).
- **Headscale API key** (for Headplane): mint with `kubectl -n headscale exec deploy/headscale -- headscale apikeys create --expiration 90d`, then update `api_key` in the SOPS secret and restart the deployment. The current key expires 2027-03-29.

## Headplane quirks (verified 2026-12-29)

- **`server.base_path` is effectively hardcoded to `/admin`**: Headplane 0.8.4 serves its UI under `/admin` regardless of the configured base path (the React Router basename is `/admin/`). The ingress path and both probes must use `/admin`; any other prefix produces 404s and the liveness probe kills the container in a loop.
- **`integration.kubernetes.pod_name` is required** by the config validator even when `integration.kubernetes.enabled: false`; set it to any string.
- **`/admin/api/info` answers 403** unless `server.info_secret` is set — that is the documented debug endpoint protection, not an auth failure. Use `/admin/login` (200) for probes.
- Proxy auth headers: `user_header: X-Auth-Request-Preferred-Username`, `email_header: X-Auth-Request-Email`, `name_header: X-Auth-Request-User` (what oauth2-proxy `set-xauthrequest` injects). `trusted_proxy_cidrs`/`allowed_cidrs` cover the pod CIDR because the direct socket peer of Headplane is the ingress-nginx controller pod.

## Operations

- Check: `kubectl -n headscale get pods,svc,ingress` (both Deployments 1/1).
- Logs: `kubectl -n headscale logs deploy/headscale` / `deploy/headplane`.
- Headscale CLI: `kubectl -n headscale exec deploy/headscale -- headscale <command>` (e.g. `users list`, `nodes list`, `preauthkeys create --user <name> --expiration 1h`).
- Join a device: create a user in the UI (or CLI), mint a pre-auth key, then on the device `tailscale up --login-server http://164.5.250.37:30800 --authkey <key>`.
- DERP relaying uses Tailscale's public DERP map (`derp.urls` default); the embedded DERP server is off because it requires TLS on `server_url`. Direct connections work without it; relayed ones depend on Tailscale Inc.'s DERP servers.
- The tailnet has no ACL policy yet (`policy.mode: database`, empty policy allows all traffic between nodes). Edit ACLs in the Headplane UI once devices exist.
- Backups: the SQLite database lives on the `headscale-data` local-path PVC on `cloud-worker` with no copy; node registrations would have to be redone after a disk loss (see [backup-vm.md](backup-vm.md)).
