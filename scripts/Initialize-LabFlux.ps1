param(
    [string]$ControlPlane = '192.168.93.10',
    [string]$LabRoot = "$env:USERPROFILE\Documents\K3sLab",
    [string]$KnownHosts = "$env:USERPROFILE\Documents\K3sLab\el10\known_hosts",
    [string]$SecretsRoot = "$env:USERPROFILE\Documents\K3sLab\secrets",
    [ValidateRange(5, 60)]
    [int]$TimeoutMinutes = 20
)

# Installs Flux on the lab cluster and points it at clusters/k3s-lab.
# The GitOps source of truth is github.com/ondrejnr/k3s-gitops; the bootstrap
# needs a GitHub token with repository read access in GITHUB_TOKEN or GH_TOKEN.
# Flux then decrypts clusters/k3s-lab/secrets/github.sops.yaml with the age key.
$ErrorActionPreference = 'Stop'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$repoRoot = Split-Path -Parent $PSScriptRoot
$fluxDirectory = Join-Path $repoRoot 'clusters\k3s-lab\flux-system'
$ageKey = Join-Path $SecretsRoot 'age.agekey'
$githubToken = if (-not [string]::IsNullOrWhiteSpace($env:GITHUB_TOKEN)) { $env:GITHUB_TOKEN } else { $env:GH_TOKEN }
if ([string]::IsNullOrWhiteSpace($githubToken)) {
    throw 'Set GITHUB_TOKEN (or GH_TOKEN) to a GitHub token with read access to ondrejnr/k3s-gitops.'
}
$required = @(
    $ssh, (Join-Path $LabRoot 'k3s-admin'), $KnownHosts, $ageKey,
    (Join-Path $fluxDirectory 'gotk-components.yaml'), (Join-Path $fluxDirectory 'gotk-sync.yaml')
)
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

function ConvertTo-Base64Text([string]$Text) {
    [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Text))
}

$timeout = "$($TimeoutMinutes * 60)s"
Write-Host 'Waiting for the K3s API and the Traefik CRDs'
Invoke-Remote -Step 'K3s readiness' -Command "set -e; for i in `$(seq 1 120); do sudo /usr/local/bin/k3s kubectl get crd middlewares.traefik.io tlsstores.traefik.io >/dev/null 2>&1 && break; sleep 5; done; sudo /usr/local/bin/k3s kubectl wait --for=condition=Established crd/middlewares.traefik.io crd/tlsstores.traefik.io --timeout=$timeout; sudo /usr/local/bin/k3s kubectl wait --for=condition=Ready node --all --timeout=$timeout" | Out-Null

Write-Host 'Installing Flux components'
$components = [IO.File]::ReadAllText((Join-Path $fluxDirectory 'gotk-components.yaml')) -replace "`r", ''
Invoke-Remote -Step 'Flux components' -Command 'sudo /usr/local/bin/k3s kubectl apply --server-side --force-conflicts --field-manager=flux-bootstrap -f - >/dev/null' -InputText $components | Out-Null
Invoke-Remote -Step 'Flux rollout' -Command "sudo /usr/local/bin/k3s kubectl -n flux-system rollout status deployment/source-controller --timeout=$timeout && sudo /usr/local/bin/k3s kubectl -n flux-system rollout status deployment/kustomize-controller --timeout=$timeout" | Out-Null

Write-Host 'Creating the GitHub credentials and SOPS age key Secrets'
$secrets = @"
apiVersion: v1
kind: Secret
metadata:
  name: flux-system-github
  namespace: flux-system
type: Opaque
data:
  username: $(ConvertTo-Base64Text 'ondrejnr')
  password: $(ConvertTo-Base64Text $githubToken)
  token: $(ConvertTo-Base64Text $githubToken)
---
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
$githubToken = $null

Write-Host 'Applying the GitOps sync configuration (source: GitHub)'
$sync = [IO.File]::ReadAllText((Join-Path $fluxDirectory 'gotk-sync.yaml')) -replace "`r", ''
Invoke-Remote -Step 'Flux sync' -Command 'sudo /usr/local/bin/k3s kubectl apply --server-side --field-manager=flux-bootstrap -f - >/dev/null' -InputText $sync | Out-Null
Invoke-Remote -Step 'Flux sync readiness' -Command "sudo /usr/local/bin/k3s kubectl -n flux-system wait --for=condition=Ready gitrepository/flux-system kustomization/flux-system --timeout=$timeout" | Out-Null

Write-Host 'Flux is reconciling clusters/k3s-lab. Current Kustomizations:'
Invoke-Remote -Step 'Flux status' -Command 'sudo /usr/local/bin/k3s kubectl -n flux-system get kustomizations'