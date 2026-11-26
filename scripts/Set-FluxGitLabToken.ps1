param(
    [string]$TokenFile = "$env:USERPROFILE\Documents\K3sLab\secrets\gitlab-flux-token.txt",
    [string]$SopsExe = "$env:USERPROFILE\Documents\K3sLab\tools\sops.exe"
)

# Encrypts the GitLab personal access token used by Flux into two SOPS files:
#   flux-system/gitlab-flux-token  commit statuses for cluster syncs (key: token)
#   preview/gitlab-token           merge request previews (keys: username, password, token)
# The token is read from $TokenFile, or from a hidden prompt when the file does
# not exist. It is never printed. Commit the files through a merge request.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$targets = @(
    @{ Path = 'clusters/k3s-lab/secrets/flux-system-gitlab-flux-token.sops.yaml'; Namespace = 'flux-system'; Name = 'gitlab-flux-token'; Keys = @('token') },
    @{ Path = 'clusters/k3s-lab/secrets/preview-gitlab-token.sops.yaml'; Namespace = 'preview'; Name = 'gitlab-token'; Keys = @('username', 'password', 'token') }
)
if (-not (Test-Path $SopsExe)) {
    throw "sops was not found at $SopsExe."
}
if (-not (Test-Path (Join-Path $repoRoot '.sops.yaml'))) {
    throw 'The repository .sops.yaml was not found.'
}

$plainToken = $null
$secureToken = $null
$pointer = [IntPtr]::Zero
$manifest = $null

try {
    if (Test-Path -LiteralPath $TokenFile) {
        $plainToken = ([IO.File]::ReadAllText($TokenFile)).Trim()
    } else {
        $secureToken = Read-Host 'GitLab personal access token with scope api (hidden)' -AsSecureString
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
        $plainToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    if ([string]::IsNullOrEmpty($plainToken) -or $plainToken -match '\s') {
        throw 'The token must be a single line without spaces.'
    }

    try {
        $info = Invoke-RestMethod -Uri 'https://gitlab.com/api/v4/personal_access_tokens/self' -Headers @{ 'PRIVATE-TOKEN' = $plainToken }
    } catch {
        throw 'GitLab rejected the token. No credentials were printed.'
    }
    if ($info.scopes -notcontains 'api') {
        throw "The token '$($info.name)' needs the api scope (has: $($info.scopes -join ', '))."
    }
    Write-Host "Token '$($info.name)' is valid; scopes: $($info.scopes -join ', '); expires: $($info.expires_at)."

    $values = @{ username = 'flux'; password = $plainToken; token = $plainToken }
    foreach ($target in $targets) {
        $data = ($target.Keys | ForEach-Object {
            "  ${_}: " + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($values[$_]))
        }) -join "`n"
        $manifest = "apiVersion: v1`nkind: Secret`nmetadata:`n  name: $($target.Name)`n  namespace: $($target.Namespace)`ntype: Opaque`ndata:`n$data`n"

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
    if ($secureToken) {
        $secureToken.Dispose()
    }
    $plainToken = $null
    $values = $null
    $manifest = $null
}
