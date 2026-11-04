param(
    [string]$RegistryUser = 'k3s-demo-pull',
    [string]$SopsExe = "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe"
)

# The demo/gitlab-registry Secret is managed by Flux from a SOPS-encrypted file.
# This script only rewrites that file; commit it through a merge request afterwards.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$target = 'clusters/k3s-lab/secrets/demo-gitlab-registry.sops.yaml'
if (-not (Test-Path $SopsExe)) {
    throw "sops was not found at $SopsExe."
}
if (-not (Test-Path (Join-Path $repoRoot '.sops.yaml'))) {
    throw 'The repository .sops.yaml was not found.'
}

$secureToken = Read-Host 'GitLab read_registry deploy token (hidden)' -AsSecureString
$pointer = [IntPtr]::Zero
$plainToken = $null
$config = $null
$auth = $null
$manifest = $null

try {
    if ($secureToken.Length -eq 0) {
        throw 'The token must not be empty.'
    }
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
    $plainToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${RegistryUser}:$plainToken"))
    $config = @{ auths = @{ 'registry.gitlab.com' = @{ auth = $auth } } } | ConvertTo-Json -Depth 5 -Compress
    $encodedConfig = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($config))
    $manifest = "apiVersion: v1`nkind: Secret`nmetadata:`n  name: gitlab-registry`n  namespace: demo`ntype: kubernetes.io/dockerconfigjson`ndata:`n  .dockerconfigjson: $encodedConfig`n"

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $SopsExe
    $psi.WorkingDirectory = $repoRoot
    $psi.Arguments = "--disable-version-check encrypt --filename-override $target --input-type yaml --output-type yaml --output $target"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardError = $true
    $process = [Diagnostics.Process]::Start($psi)
    $process.StandardInput.Write($manifest)
    $process.StandardInput.Close()
    $null = $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        throw 'sops could not encrypt the registry secret. No credentials were printed.'
    }
    Write-Host "Encrypted $target. Commit it through a merge request; Flux applies it after the merge."
} finally {
    if ($pointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
    $secureToken.Dispose()
    $plainToken = $null
    $config = $null
    $auth = $null
    $manifest = $null
}
