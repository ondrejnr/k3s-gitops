param(
    [string]$RegistryUser = 'k3s-demo-pull',
    [string]$SopsExe = "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe"
)

# The gitlab-registry Secrets in demo and preview (merge request previews pull the
# same demo image) are managed by Flux from SOPS-encrypted files.
# This script only rewrites those files; commit them through a merge request afterwards.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$targets = @(
    @{ Path = 'clusters/k3s-lab/secrets/demo-gitlab-registry.sops.yaml'; Namespace = 'demo' },
    @{ Path = 'clusters/k3s-lab/secrets/preview-gitlab-registry.sops.yaml'; Namespace = 'preview' }
)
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

    foreach ($target in $targets) {
        $manifest = "apiVersion: v1`nkind: Secret`nmetadata:`n  name: gitlab-registry`n  namespace: $($target.Namespace)`ntype: kubernetes.io/dockerconfigjson`ndata:`n  .dockerconfigjson: $encodedConfig`n"

        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $SopsExe
        $psi.WorkingDirectory = $repoRoot
        $psi.Arguments = "--disable-version-check encrypt --filename-override $($target.Path) --input-type yaml --output-type yaml --output $($target.Path)"
        $psi.UseShellExecute = $false
        $psi.RedirectStandardInput = $true
        $psi.RedirectStandardError = $true
        $process = [Diagnostics.Process]::Start($psi)
        $process.StandardInput.Write($manifest)
        $process.StandardInput.Close()
        $null = $process.StandardError.ReadToEnd()
        $process.WaitForExit()
        if ($process.ExitCode -ne 0) {
            throw "sops could not encrypt $($target.Path). No credentials were printed."
        }
        Write-Host "Encrypted $($target.Path)."
    }
    Write-Host 'Commit the files through a merge request; Flux applies them after the merge.'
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
