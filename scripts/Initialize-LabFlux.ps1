param(
    [ValidateSet('GitLabMirror', 'Gitea')]
    [string]$Source = 'GitLabMirror',
    [string]$ControlPlane = '192.168.93.10',
    [string]$LabRoot = "$env:USERPROFILE\Documents\K3sLab",
    [string]$KnownHosts = "$env:USERPROFILE\Documents\K3sLab\el10\known_hosts",
    [string]$SecretsRoot = "$env:USERPROFILE\Documents\K3sLab\secrets",
    [ValidateRange(5, 60)]
    [int]$TimeoutMinutes = 20
)

# Installs Flux on the lab cluster and points it at clusters/k3s-lab.
# -Source GitLabMirror (disaster recovery): a fresh cluster has no Gitea yet, so Flux
#   starts from the read-only GitLab mirror with the flux-k3s-lab SSH deploy key. The
#   first apply of clusters/k3s-lab switches the GitRepository to the in-cluster Gitea;
#   the cluster keeps running from the last fetched revision until Gitea is restored
#   from a backup (docs/gitea.md).
# -Source Gitea: reinstalls Flux while Gitea still runs and the Secret
#   flux-system/flux-system-gitea exists.
$ErrorActionPreference = 'Stop'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$repoRoot = Split-Path -Parent $PSScriptRoot
$fluxDirectory = Join-Path $repoRoot 'clusters\k3s-lab\flux-system'
$deployKey = Join-Path $SecretsRoot 'flux-deploy-key'
$ageKey = Join-Path $SecretsRoot 'age.agekey'
$mirrorUrl = 'ssh://git@gitlab.com/ondrej-group/k3s-gitops.git'
$required = @(
    $ssh, (Join-Path $LabRoot 'k3s-admin'), $KnownHosts, $ageKey,
    (Join-Path $fluxDirectory 'gotk-components.yaml'), (Join-Path $fluxDirectory 'gotk-sync.yaml')
)
if ($Source -eq 'GitLabMirror') {
    $required += @((Join-Path $deployKey 'identity'), (Join-Path $deployKey 'identity.pub'), (Join-Path $deployKey 'known_hosts'))
}
foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file was not found: $path"
    }
}

$sshArgs = @(
    '-i', (Join-Path $LabRoot 'k3s-admin'), '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=10',
    '-o', 'StrictHostKeyChecking=yes', '-o', "UserKnownHostsFile=$KnownHosts", "kubeadmin@$ControlPlane"
)

function Invoke-Remote {
    param([string]$Command, [string]$InputText, [string]$Step)
    $quoted = foreach ($argument in @($sshArgs) + @($Command)) { '"' + $argument.Replace('"', '\"') + '"' }
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $ssh
    $startInfo.Arguments = $quoted -join ' '
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.RedirectStandardInput = $true
    $process = [Diagnostics.Process]::Start($startInfo)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if ($InputText) {
        $process.StandardInput.Write($InputText)
    }
    $process.StandardInput.Close()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        throw "$Step failed: $($stderr.Result.Trim())"
    }
    $stdout.Result.Trim()
}

function ConvertTo-Base64File([string]$Path) {
    [Convert]::ToBase64String([IO.File]::ReadAllBytes($Path))
}

$timeout = "$($TimeoutMinutes * 60)s"
Write-Host 'Waiting for the K3s API and the Traefik CRDs'
Invoke-Remote -Step 'K3s readiness' -Command "set -e; for i in `$(seq 1 120); do sudo /usr/local/bin/k3s kubectl get crd middlewares.traefik.io tlsstores.traefik.io >/dev/null 2>&1 && break; sleep 5; done; sudo /usr/local/bin/k3s kubectl wait --for=condition=Established crd/middlewares.traefik.io crd/tlsstores.traefik.io --timeout=$timeout; sudo /usr/local/bin/k3s kubectl wait --for=condition=Ready node --all --timeout=$timeout" | Out-Null

Write-Host 'Installing Flux components'
$components = [IO.File]::ReadAllText((Join-Path $fluxDirectory 'gotk-components.yaml')) -replace "`r", ''
Invoke-Remote -Step 'Flux components' -Command 'sudo /usr/local/bin/k3s kubectl apply --server-side --force-conflicts --field-manager=flux-bootstrap -f - >/dev/null' -InputText $components | Out-Null
Invoke-Remote -Step 'Flux rollout' -Command "sudo /usr/local/bin/k3s kubectl -n flux-system rollout status deployment/source-controller --timeout=$timeout && sudo /usr/local/bin/k3s kubectl -n flux-system rollout status deployment/kustomize-controller --timeout=$timeout" | Out-Null

$deployKeySecret = ''
if ($Source -eq 'GitLabMirror') {
    $deployKeySecret = @"
apiVersion: v1
kind: Secret
metadata:
  name: flux-system
  namespace: flux-system
type: Opaque
data:
  identity: $(ConvertTo-Base64File (Join-Path $deployKey 'identity'))
  identity.pub: $(ConvertTo-Base64File (Join-Path $deployKey 'identity.pub'))
  known_hosts: $(ConvertTo-Base64File (Join-Path $deployKey 'known_hosts'))
---
"@
}
else {
    Invoke-Remote -Step 'Gitea credentials' -Command 'sudo /usr/local/bin/k3s kubectl -n flux-system get secret flux-system-gitea -o name' | Out-Null
}

Write-Host 'Creating the SOPS age key Secret'
$secrets = $deployKeySecret + @"
apiVersion: v1
kind: Secret
metadata:
  name: sops-age
  namespace: flux-system
type: Opaque
data:
  age.agekey: $(ConvertTo-Base64File $ageKey)
"@
Invoke-Remote -Step 'Flux secrets' -Command 'sudo /usr/local/bin/k3s kubectl apply --server-side --field-manager=lab-bootstrap -f - >/dev/null' -InputText ($secrets -replace "`r", '') | Out-Null
$secrets = $null
$deployKeySecret = $null

Write-Host "Applying the GitOps sync configuration (source: $Source)"
$sync = [IO.File]::ReadAllText((Join-Path $fluxDirectory 'gotk-sync.yaml')) -replace "`r", ''
$waitFor = 'gitrepository/flux-system kustomization/flux-system'
if ($Source -eq 'GitLabMirror') {
    if ($sync -notmatch '(?m)^\s+name: flux-system-gitea$' -or $sync -notmatch '(?m)^\s+url: ') {
        throw 'gotk-sync.yaml no longer has the expected secretRef and url fields.'
    }
    $sync = $sync -replace '(?m)^(\s+name: )flux-system-gitea$', '${1}flux-system' -replace '(?m)^(\s+url: ).+$', "`${1}$mirrorUrl"
    # The GitRepository switches to Gitea after the first apply and is not Ready until
    # Gitea is restored, so wait only for that first apply.
    $waitFor = 'kustomization/flux-system'
}
Invoke-Remote -Step 'Flux sync' -Command 'sudo /usr/local/bin/k3s kubectl apply --server-side --field-manager=flux-bootstrap -f - >/dev/null' -InputText $sync | Out-Null
Invoke-Remote -Step 'Flux sync readiness' -Command "sudo /usr/local/bin/k3s kubectl -n flux-system wait --for=condition=Ready $waitFor --timeout=$timeout" | Out-Null

Write-Host 'Flux is reconciling clusters/k3s-lab. Current Kustomizations:'
Invoke-Remote -Step 'Flux status' -Command 'sudo /usr/local/bin/k3s kubectl -n flux-system get kustomizations'
if ($Source -eq 'GitLabMirror') {
    Write-Host 'Next: when the gitea Kustomization is Ready, restore Gitea from the newest backup (docs/gitea.md). The flux-system GitRepository becomes Ready afterwards.'
}
