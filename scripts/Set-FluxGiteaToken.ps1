param(
    [switch]$RemoveOldTokens,
    [string]$SopsExe = "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe",
    [string]$AgeKeyFile = "$env:USERPROFILE\Documents\K3sLab\secrets\age.agekey"
)

# Rotates the flux-bot token (scopes write:repository, write:issue) that Flux uses to
# fetch the repository, push image updates, post commit statuses and run PR previews:
#   flux-system-gitea-git.sops.yaml  flux-system/flux-system-gitea (username, password)
#                                    flux-system/gitea-flux-token (token)
#                                    flux-system/gitea-webhook-token is kept as it is
#   preview-gitea-token.sops.yaml    preview/gitea-token (username, password, token)
# The new token is created inside the Gitea pod and never printed. Commit the files
# through a Gitea pull request. The previous token stays valid until Flux has applied
# the new Secrets and you run this script again with -RemoveOldTokens.
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'GiteaBotToken.psm1') -Force
$repoRoot = Split-Path -Parent $PSScriptRoot
$user = 'flux-bot'
$prefix = 'flux-git'

if ($RemoveOldTokens) {
    $live = @(
        Get-LiveSecretValue -Namespace flux-system -Name flux-system-gitea -Key password
        Get-LiveSecretValue -Namespace flux-system -Name gitea-flux-token -Key token
        Get-LiveSecretValue -Namespace preview -Name gitea-token -Key token
    )
    Remove-StaleGiteaBotTokens -User $user -Prefix $prefix -LiveValues $live
    return
}

foreach ($path in @($SopsExe, $AgeKeyFile, (Join-Path $repoRoot '.sops.yaml'))) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file was not found: $path"
    }
}
$gitFile = 'clusters/k3s-lab/secrets/flux-system-gitea-git.sops.yaml'
$webhook = @(Read-SopsDocuments -SopsExe $SopsExe -RepoRoot $repoRoot -AgeKeyFile $AgeKeyFile -Path $gitFile |
    Where-Object { $_ -match '(?m)^\s+name: gitea-webhook-token\s*$' })
if ($webhook.Count -ne 1) {
    throw "The gitea-webhook-token Secret was not found in $gitFile."
}

$token = New-GiteaBotToken -User $user -Prefix $prefix -Scopes 'write:repository,write:issue'
try {
    Write-SopsFile -SopsExe $SopsExe -RepoRoot $repoRoot -Path $gitFile -Documents @(
        (New-SecretDocument -Namespace flux-system -Name flux-system-gitea -StringData ([ordered]@{ username = $user; password = $token.Value })),
        (New-SecretDocument -Namespace flux-system -Name gitea-flux-token -StringData ([ordered]@{ token = $token.Value })),
        $webhook[0]
    )
    Write-SopsFile -SopsExe $SopsExe -RepoRoot $repoRoot -Path 'clusters/k3s-lab/secrets/preview-gitea-token.sops.yaml' -Documents @(
        (New-SecretDocument -Namespace preview -Name gitea-token -StringData ([ordered]@{ username = $user; password = $token.Value; token = $token.Value }))
    )
}
finally {
    $token = $null
    $webhook = $null
}
Write-Host 'Commit the files through a Gitea pull request. After Flux applies them, run this script with -RemoveOldTokens.'
