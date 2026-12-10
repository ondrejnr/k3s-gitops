# Terrakube lab

Terrakube provides a separate Terraform UI at `https://192.168.93.10:30443`.
Its API and registry use ports 30444 and 30445. The workstation must trust the
existing K3s Lab Local Root CA. The HTTPS proxy runs on `k3s-cp` and restricts
access to the lab LAN and cluster pod network. The Terrakube UI and Dex run
on `k3s-cp`, next to the proxy and Authentik. The API, executor, registry,
database, object storage and their single-replica Longhorn volumes remain on
`gcp-longhorn-test`. API requests therefore still traverse WireGuard. Its
WireGuard node address `10.77.0.1` is also allowed because pod traffic to the
proxy is source-NATed to that address. Update the proxy allowlist if it changes.
The proxy mounts its configuration using `subPath`; increment its
`proxy-config-version` pod annotation whenever that configuration changes.

Open the **Terraform** tile in Authentik and sign in with the existing lab SSO
account. Authentik limits the application to `labops-sso-admins`; Dex passes
that group to Terrakube and keeps the existing Terraform-compatible OIDC
endpoint. Dex's upstream group claims can remain valid until a token expires
after a user's group membership changes. The former local LDAP deployment and
account are disabled; encrypted credentials remain in Git for rollback. Signing,
database and storage credentials are SOPS-encrypted in Git. The proxy uses an encrypted copy of the lab IP
certificate; update that copy whenever the original `automation/lab-tls`
certificate is rotated.

The API startup probe allows ten minutes for initial database migrations on the
two-vCPU worker. Tightening it can restart the API before migration completes.
Its 1536 MiB memory limit also gives the buildpack enough JVM heap to start.
The API's `TerrakubeHostname` includes port 30444 so it generates reachable
state-upload and configuration-upload URLs; the chart's domain alone omits it.
Increment the API's `state-hostname-version` pod annotation when changing that
post-rendered value so its environment is reloaded.

The database and object storage are independent of HCP Terraform. No existing
workspaces or state have been migrated. Do not apply an existing Terraform
configuration against a new empty state: wait for HCP to recover and plan a
verified state migration. The `longhorn-local` volumes have one replica and
are not backups. Configure and test independent backups before storing
important state in Terrakube.

The chart uses the vendor's legacy Bitnami images for its bundled database,
object storage and LDAP. This setup is for a trusted lab, not a production
deployment. The executor can execute Terraform provider code with any
credentials supplied to its workspace; grant access only to trusted users.
