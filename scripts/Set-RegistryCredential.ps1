param(
    [string]$RegistryUser = 'k3s-demo-pull',
    [string]$ControlPlane = '192.168.93.10',
    [string]$KeyFile = "$env:USERPROFILE\Documents\K3sLab\k3s-admin"
)

$ErrorActionPreference = 'Stop'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
if (-not (Test-Path $ssh) -or -not (Test-Path $KeyFile)) {
    throw 'SSH executable or lab key was not found.'
}

$secureToken = Read-Host 'GitLab read_registry deploy token (hidden)' -AsSecureString
$pointer = [IntPtr]::Zero
$plainToken = $null
$config = $null
$auth = $null

try {
    if ($secureToken.Length -eq 0) {
        throw 'The token must not be empty.'
    }
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureToken)
    $plainToken = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    $auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${RegistryUser}:$plainToken"))
    $config = @{ auths = @{ 'registry.gitlab.com' = @{ auth = $auth } } } | ConvertTo-Json -Depth 5 -Compress
    $command = 'set -o pipefail; sudo k3s kubectl -n demo create secret generic gitlab-registry --type=kubernetes.io/dockerconfigjson --from-file=.dockerconfigjson=/dev/stdin --dry-run=client -o yaml 2>/dev/null | sudo k3s kubectl apply --server-side --field-manager=registry-setup -f - 2>/dev/null'
    $config | & $ssh -i $KeyFile -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 "kubeadmin@$ControlPlane" $command
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not configure the registry secret. No credentials were printed.'
    }
    Write-Host 'Registry secret configured. No token was written to Git or a local file.'
} finally {
    if ($pointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
    $secureToken.Dispose()
    $plainToken = $null
    $config = $null
    $auth = $null
}