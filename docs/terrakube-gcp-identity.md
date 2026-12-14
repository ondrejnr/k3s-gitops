# Terrakube GCP IAM identity

The dedicated GCP agent is disabled during the GCP retirement. The
`lab-gcp-iam` workspace cannot run while its agent has zero replicas; other
workspaces continue to use the shared executor. Scaling the agent down does
not revoke its GCP permissions: follow the cleanup procedure below.

The `lab-gcp-iam` workspace runs remotely from `main` through the dedicated
identity and agent below when enabled. A remote plan, an approval-gated apply changing only
a Terraform output, and a subsequent clean plan were verified. The full bucket
IAM policy was unchanged by that apply.

The Kubernetes service account is `terrakube/terrakube-gcp-iam-agent`, with
UID `ba9289d8-a776-4ba6-8824-b45ae1521d19`. Its manifest is managed by the
Terrakube Flux kustomization.
Deleting and recreating it changes the UID and breaks federation.

The GCP project is `tough-cider-288916` (number `907165679331`):

- Pool: `projects/907165679331/locations/global/workloadIdentityPools/terrakube-lab-gcp-iam`
- Provider: `projects/907165679331/locations/global/workloadIdentityPools/terrakube-lab-gcp-iam/providers/k3s-lab`
- Custom role: `projects/tough-cider-288916/roles/terrakubeBucketIam`
- Bucket: `k3s-lab-backups-907165679331`

The provider trusts the K3s issuer's uploaded public JWKS, the exact service
account subject and UID, and the provider audience. It uses short-lived
projected tokens, not a GCP service account key. The provider is enabled.
The agent's actual projected token has been exchanged successfully; reading
the target bucket IAM policy succeeded, while listing project buckets was
denied.
Update the provider's uploaded JWKS whenever the K3s service-account signing
keys rotate; otherwise federation will fail. The GCP pool, provider, role,
bucket binding and enabled STS API were created directly and are **not yet
reconciled by GitOps**. Establish their declarative ownership and drift
monitoring before relying on them.

The role contains only `storage.buckets.get`, `storage.buckets.getIamPolicy`
and `storage.buckets.setIamPolicy`, bound on this bucket to the federated
subject. `setIamPolicy` can change the **entire bucket policy**, including
granting data access; it cannot be constrained to one Terraform membership.
Anyone able to create a pod using this Kubernetes service account, mint its
tokens, or execute code as the agent can exercise that authority.

Terrakube 2.34.3 defaults `AgentSsrfBlockPrivateNetworks` to true. A dedicated
agent Service resolves to a private cluster address, which the API's agent URL
validator rejects. The 2.34.3 validator has no per-host allowlist. Do not
disable this instance-wide SSRF protection without a reviewed, effective
replacement. The gateway is configured as the trusted default executor URL
and dispatches only the exact organization and workspace IDs to the GCP
agent; other requests go to the shared executor. NetworkPolicies limit gateway
ingress to API pods and agent ingress to gateway pods. These policies require
an enforcing CNI. The gateway forwards Terrakube's authorization header and
does not log request bodies or tokens. Unit tests cover routing and malformed
requests. Actual Gitea and GCP jobs were observed on their respective
executors; the shared executor was unable to reach the GCP agent. The
version-pinned [validator](https://github.com/terrakube-io/terrakube/blob/2.34.3/api/src/main/java/io/terrakube/api/plugin/scheduler/job/tcl/executor/persistent/AgentUrlValidator.java)
and [dispatcher](https://github.com/terrakube-io/terrakube/blob/2.34.3/api/src/main/java/io/terrakube/api/plugin/scheduler/job/tcl/executor/persistent/PersistentExecutorService.java)
show the distinction between an agent URL and the operator-configured default.

On 2026-12-10 a disposable K3s NetworkPolicy probe allowed the selected pod and
denied a second pod. The shared executor's default service account could not
create pods, pod exec sessions, or service-account tokens, read Secrets, or
patch Deployments in the namespace. The Terrakube API service account could
not create Jobs.
At the initial audit the workspace had no project or agent and its only organization team was
`labops-sso-admins`, with plan, approve and manage permissions. Workspace
permissions are additive: re-audit them when access changes. A user
who can run arbitrary configuration in the trusted workspace can use its
credentials even during plan; approval before apply does not prevent that.

The workspace is VCS-backed and restricts apply to `main`. Its default
template includes an approval step, and `requireApproveToApply` is enabled;
that permission setting alone does not insert an approval step into other
templates. Review the plan before approving any apply.

## Cleanup

These resources were created manually, so removing the Kubernetes manifest
alone does **not** revoke GCP access. Coordinate cleanup with other operators.
Use a gcloud identity authorized for these resources; the active gcloud account
can differ from Windows Application Default Credentials.

1. Disable the provider to prevent new exchanges. Already-issued tokens can
   remain valid until expiry.
   ```powershell
   gcloud.cmd iam workload-identity-pools providers update-oidc k3s-lab --project=tough-cider-288916 --location=global --workload-identity-pool=terrakube-lab-gcp-iam --disabled
   ```
2. Remove only the dedicated, unconditional bucket binding:
   ```powershell
   gcloud.cmd storage buckets remove-iam-policy-binding gs://k3s-lab-backups-907165679331 --member="principal://iam.googleapis.com/projects/907165679331/locations/global/workloadIdentityPools/terrakube-lab-gcp-iam/subject/system:serviceaccount:terrakube:terrakube-gcp-iam-agent" --role="projects/tough-cider-288916/roles/terrakubeBucketIam" --condition=None
   ```
3. After checking that no other resources use the provider, pool or role,
   delete them:
   ```powershell
   gcloud.cmd iam workload-identity-pools providers delete k3s-lab --project=tough-cider-288916 --location=global --workload-identity-pool=terrakube-lab-gcp-iam
   gcloud.cmd iam workload-identity-pools delete terrakube-lab-gcp-iam --project=tough-cider-288916 --location=global
   gcloud.cmd iam roles delete terrakubeBucketIam --project=tough-cider-288916
   ```
   Pool and provider deletion is soft; their names cannot be reused until
   Google purges them.
4. First restore the default executor URL and reconcile the API. Remove the
   gateway, agent, NetworkPolicies and service account manifests and their
   kustomization entries, then reconcile Flux and verify their removal.
   Check the bucket policy and the deleted GCP resources afterward.

Do not disable `sts.googleapis.com` without checking all other project
consumers: it is project-wide and may have acquired other users.
