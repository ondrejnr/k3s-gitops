param(
    [switch]$RemoveOldTokens,
    [string]$SopsExe = "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe"
)

# Rotates the flux-bot token (scope read:package) that kubelet and the Flux image
# reflector use to pull from the Gitea registry at 192.168.93.10. It rewrites
# gitea-registry.sops.yaml with one gitea-registry Secret per namespace (demo, labops,
# telemetry, and preview for PR previews). The new token is created inside the Gitea
# pod and never printed. Commit the file through a Gitea pull request. The previous
# token stays valid until Flux has applied the new Secrets and you run this script
# again with -RemoveOldTokens.
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'GiteaBotToken.psm1') -Force
$repoRoot = Split-Path -Parent $PSScriptRoot
$user = 'flux-bot'
$prefix = 'registry-pull'
$registry = '192.168.93.10'
$namespaces = @('demo', 'labops', 'telemetry', 'preview')

if ($RemoveOldTokens) {
    $live = foreach ($namespace in $namespaces) {
        $config = Get-LiveSecretValue -Namespace $namespace -Name gitea-registry -Key '.dockerconfigjson' | ConvertFrom-Json
        $config.auths.$registry.password
    }
    Remove-StaleGiteaBotTokens -User $user -Prefix $prefix -LiveValues $live
    return
}

foreach ($path in @($SopsExe, (Join-Path $repoRoot '.sops.yaml'))) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file was not found: $path"
    }
}

$token = New-GiteaBotToken -User $user -Prefix $prefix -Scopes 'read:package'
$config = $null
try {
    $auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${user}:$($token.Value)"))
    $config = @{ auths = @{ $registry = [ordered]@{ username = $user; password = $token.Value; auth = $auth } } } | ConvertTo-Json -Depth 5 -Compress
    $documents = foreach ($namespace in $namespaces) {
        New-SecretDocument -Namespace $namespace -Name gitea-registry -Type 'kubernetes.io/dockerconfigjson' -StringData ([ordered]@{ '.dockerconfigjson' = $config })
    }
    Write-SopsFile -SopsExe $SopsExe -RepoRoot $repoRoot -Path 'clusters/k3s-lab/secrets/gitea-registry.sops.yaml' -Documents $documents
}
finally {
    $token = $null
    $auth = $null
    $config = $null
    $documents = $null
}
Write-Host 'Commit the file through a Gitea pull request. After Flux applies it, run this script with -RemoveOldTokens.'
