#!/usr/bin/env bash
set -euo pipefail

KUBERNETES_VERSION=1.37.0
FLUX_VERSION=2.10.2
KUBECONFORM_VERSION=0.7.0
tools=$(mktemp -d)
trap 'rm -rf -- "$tools"' EXIT

python3 clusters/k3s-lab/test_event_pruner.py
(cd app/gitops-portal && python3 -m unittest -q test_portal.py)
python3 clusters/k3s-lab/terrakube/test_backup.py
python3 scripts/test_compact_kine.py

download() {
  curl -fsSL --retry 4 --retry-all-errors --retry-delay 2 --retry-max-time 240 \
    --connect-timeout 10 --max-time 120 "$1" -o "$2"
}
download "https://dl.k8s.io/release/v${KUBERNETES_VERSION}/bin/linux/amd64/kubectl" "$tools/kubectl"
download "https://github.com/fluxcd/flux2/releases/download/v${FLUX_VERSION}/flux_${FLUX_VERSION}_linux_amd64.tar.gz" "$tools/flux.tar.gz"
download "https://github.com/yannh/kubeconform/releases/download/v${KUBECONFORM_VERSION}/kubeconform-linux-amd64.tar.gz" "$tools/kubeconform.tar.gz"
tar -xzf "$tools/flux.tar.gz" -C "$tools" flux
tar -xzf "$tools/kubeconform.tar.gz" -C "$tools" kubeconform
chmod +x "$tools/kubectl" "$tools/flux" "$tools/kubeconform"
export PATH="$tools:$PATH"

mkdir -p build
flux install --export --version="v${FLUX_VERSION}" \
  --components=source-controller,kustomize-controller,helm-controller,notification-controller \
  --components-extra=image-reflector-controller,image-automation-controller > build/flux-components.yaml
diff -u clusters/k3s-lab/flux-system/gotk-components.yaml build/flux-components.yaml
kubectl kustomize clusters/k3s-lab > build/manifests.yaml
kubectl kustomize clusters/k3s-lab/authentik > build/authentik.yaml
kubectl kustomize clusters/ephemeral > build/ephemeral.yaml
kubectl kustomize clusters/ephemeral/bootstrap > build/ephemeral-bootstrap.yaml
kubectl kustomize clusters/ephemeral/bootstrap-semaphore > build/ephemeral-semaphore-bootstrap.yaml
kubectl kustomize clusters/ephemeral/postgres-lab > build/ephemeral-postgres-lab.yaml
kubectl kustomize --load-restrictor=LoadRestrictionsNone clusters/ephemeral/semaphore > build/ephemeral-semaphore.yaml
grep -q '^  instances: 1$' build/ephemeral-postgres-lab.yaml
if grep -q '^kind: Ingress$' build/ephemeral-semaphore.yaml; then
  echo 'Ephemeral Semaphore must not expose an Ingress' >&2
  exit 1
fi
for dir in cnpg-operator postgres-lab flux-operator previews monitoring monitoring/config logging terrakube; do
  printf '\n---\n' >> build/manifests.yaml
  kubectl kustomize "clusters/k3s-lab/$dir" >> build/manifests.yaml
done
kubectl kustomize deploy/preview/demo > build/preview-demo-template.yaml
MR_ID=1 COMMIT_SHA=0123456789abcdef0123456789abcdef01234567 flux envsubst --strict \
  < build/preview-demo-template.yaml > build/preview-demo.yaml
grep -q 'demo:0123456789abcdef0123456789abcdef01234567$' build/preview-demo.yaml
test -s build/manifests.yaml

kubeconform -strict -summary -skip CustomResourceDefinition -kubernetes-version "$KUBERNETES_VERSION" \
  -schema-location default \
  -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{ .Group }}/{{ .ResourceKind }}_{{ .ResourceAPIVersion }}.json' \
  build/manifests.yaml build/authentik.yaml build/preview-demo.yaml build/ephemeral.yaml \
  build/ephemeral-bootstrap.yaml build/ephemeral-semaphore-bootstrap.yaml \
  build/ephemeral-postgres-lab.yaml build/ephemeral-semaphore.yaml
