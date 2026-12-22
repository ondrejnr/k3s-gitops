[CmdletBinding()]
param(
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,40}$')]
    [string]$RunId = (Get-Date -Format 'yyyyMMddHHmmss'),
    [string]$BaseVmdk = "$env:USERPROFILE\Documents\K3sLab\noble-server-cloudimg-amd64.vmdk",
    [ValidateRange(1, 4)]
    [int]$CpuCount = 1,
    [ValidateRange(1024, 4096)]
    [int]$MemoryMB = 1536,
    [ValidateRange(5, 30)]
    [int]$TimeoutMinutes = 20,
    [ValidateRange(0, 30)]
    [int]$MemoryWaitMinutes = 10,
    # Timeout of the CI job that runs this script; 0 means no job limit.
    [ValidateRange(0, 240)]
    [int]$JobTimeoutMinutes = 0,
    [string]$K3sVersion = 'v1.37.3+k3s1',
    [switch]$TestFlux,
    [switch]$TestSemaphore,
    [switch]$KeepOnFailure,
    [switch]$CleanupOnly,
    [string]$LogDirectory = (Join-Path $env:LOCALAPPDATA 'k3s-ephemeral\logs')
)

$ErrorActionPreference = 'Stop'
$transcriptPath = $null
# CI job logs need a sign-in, so keep a local copy on the runner host for diagnosis.
if (-not $CleanupOnly -and $LogDirectory) {
    New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
    Get-ChildItem -LiteralPath $LogDirectory -Filter 'k3s-ci-*.log' -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip 19 |
        Remove-Item -Force
    $transcriptPath = Join-Path $LogDirectory ("k3s-ci-$RunId".ToLowerInvariant() + '.log')
    Start-Transcript -LiteralPath $transcriptPath -Append | Out-Null
    Write-Host "Local log copy: $transcriptPath"
}
trap {
    if ($script:transcriptPath) {
        Write-Warning "Failed: $($_.Exception.Message)"
        try {
            Stop-Transcript | Out-Null
        }
        catch {
        }
        $script:transcriptPath = $null
    }
    break
}
$workDeadline = $null
$jobTimeoutSeconds = $JobTimeoutMinutes * 60
if ($jobTimeoutSeconds -gt 0 -and -not $CleanupOnly) {
    if ($jobTimeoutSeconds -le 600) {
        throw "The job timeout of $jobTimeoutSeconds seconds is too short."
    }
    # Stop work early enough to collect diagnostics and remove the VM before the runner kills the job.
    $workDeadline = (Get-Date).AddSeconds($jobTimeoutSeconds - 300)
    Write-Host "Effective job timeout is $jobTimeoutSeconds seconds; test work must finish by $($workDeadline.ToString('HH:mm:ss'))."
}
if ($TestSemaphore) {
    if (-not $PSBoundParameters.ContainsKey('MemoryMB')) {
        $MemoryMB = 2048
    }
    if (-not $PSBoundParameters.ContainsKey('CpuCount')) {
        $CpuCount = 2
    }
}
$vmrun = 'C:\Program Files\VMware\VMware Workstation\vmrun.exe'
$vdiskmanager = 'C:\Program Files\VMware\VMware Workstation\vmware-vdiskmanager.exe'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$sshKeygen = "$env:WINDIR\System32\OpenSSH\ssh-keygen.exe"
$python = $null
foreach ($candidate in @(
    (Get-Command python.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    (Join-Path $env:APPDATA 'uv\python\cpython-3.15.3-windows-x86_64-none\python.exe')
)) {
    if ($candidate -and $candidate -notlike '*\WindowsApps\python.exe' -and (Test-Path -LiteralPath $candidate)) {
        $python = $candidate
        break
    }
}
$uv = (Get-Command uv.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
if (-not $uv) {
    $uvFallback = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
    if (Test-Path -LiteralPath $uvFallback) { $uv = $uvFallback }
}
$seedGenerator = Join-Path $PSScriptRoot 'New-NoCloudSeed.py'
$repoRoot = Split-Path $PSScriptRoot -Parent
$fluxComponentsPath = Join-Path $repoRoot 'clusters\k3s-lab\flux-system\gotk-components.yaml'
$fluxBootstrapPath = Join-Path $repoRoot 'clusters\ephemeral\bootstrap\git-source.yaml'
# The ephemeral cluster clones from GitLab behind the lab Traefik, whose certificate this CA signs.
$labCaPath = Join-Path $repoRoot 'clusters\k3s-lab\authentik-ca.crt'
$fluxSemaphoreBootstrapPath = Join-Path $repoRoot 'clusters\ephemeral\bootstrap-semaphore\flux-stack.yaml'
$vmRoot = Join-Path $env:TEMP 'k3s-ephemeral'
$vmName = "k3s-ci-$RunId".ToLowerInvariant()
$vmDirectory = Join-Path $vmRoot $vmName
$vmxPath = Join-Path $vmDirectory "$vmName.vmx"
$createdDirectory = $false
$succeeded = $false
$sshArgs = $null

function New-RandomSecretValue {
    $bytes = New-Object byte[] 32
    $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    [Convert]::ToBase64String($bytes)
}

function ConvertTo-SecretData {
    param(
        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$Values
    )

    $data = [ordered]@{}
    foreach ($key in $Values.Keys) {
        $data[$key] = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$Values[$key]))
    }
    $data
}

function Invoke-OpenSsh {
    param(
        [Parameter(Mandatory)]
        [string]$Executable,
        [Parameter(Mandatory)]
        [string[]]$BaseArguments,
        [Parameter(Mandatory)]
        [string]$RemoteCommand,
        [AllowEmptyString()]
        [string]$StandardInput,
        [int]$TimeoutSeconds = 0
    )

    if ($TimeoutSeconds -le 0 -and $script:workDeadline) {
        $TimeoutSeconds = [int][math]::Floor(($script:workDeadline - (Get-Date)).TotalSeconds)
        if ($TimeoutSeconds -le 0) {
            throw 'The job time budget is exhausted.'
        }
    }

    $allArguments = @($BaseArguments) + @($RemoteCommand)
    $quotedArguments = foreach ($argument in $allArguments) {
        '"' + $argument.Replace('"', '\"') + '"'
    }
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $Executable
    $startInfo.Arguments = $quotedArguments -join ' '
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $startInfo.RedirectStandardInput = $PSBoundParameters.ContainsKey('StandardInput')
    $process = [System.Diagnostics.Process]::Start($startInfo)
    $stdoutTask = $process.StandardOutput.ReadToEndAsync()
    $stderrTask = $process.StandardError.ReadToEndAsync()
    if ($startInfo.RedirectStandardInput) {
        $process.StandardInput.Write($StandardInput)
        $process.StandardInput.Close()
    }
    if ($TimeoutSeconds -gt 0 -and -not $process.WaitForExit($TimeoutSeconds * 1000)) {
        try {
            $process.Kill()
        }
        catch {
        }
        $process.WaitForExit()
        throw "Remote command exceeded its time limit of $TimeoutSeconds seconds."
    }
    $process.WaitForExit()
    $stdout = $stdoutTask.Result
    $stderr = $stderrTask.Result

    [pscustomobject]@{
        ExitCode = $process.ExitCode
        Output = $stdout
        Error = $stderr
    }
}

function Get-StepDeadline {
    param(
        [Parameter(Mandatory)]
        [int]$Minutes
    )

    $deadline = (Get-Date).AddMinutes($Minutes)
    if ($script:workDeadline -and $script:workDeadline -lt $deadline) {
        return $script:workDeadline
    }
    $deadline
}

function Stop-EphemeralVm {
    if (Test-Path -LiteralPath $vmxPath) {
        $running = & $vmrun -T ws list 2>$null
        if ($running -contains $vmxPath) {
            & $vmrun -T ws stop $vmxPath hard | Out-Null
        }
    }
}

if (-not (Test-Path -LiteralPath $vmrun) -or -not (Test-Path -LiteralPath $vdiskmanager) -or -not (Test-Path -LiteralPath $ssh) -or -not (Test-Path -LiteralPath $sshKeygen)) {
    throw 'VMware Workstation or OpenSSH tools were not found.'
}
if ($CleanupOnly) {
    Stop-EphemeralVm
    if (Test-Path -LiteralPath $vmDirectory) {
        Remove-Item -LiteralPath $vmDirectory -Recurse -Force
        Write-Host "Removed leftover ephemeral VM $vmName."
    }
    else {
        Write-Host "No leftover ephemeral VM $vmName found."
    }
    return
}
if (-not (Test-Path -LiteralPath $BaseVmdk) -or -not (Test-Path -LiteralPath $seedGenerator)) {
    throw 'The clean Ubuntu cloud disk or NoCloud seed generator was not found.'
}
$gitToken = if (-not [string]::IsNullOrWhiteSpace($env:CI_JOB_TOKEN)) { $env:CI_JOB_TOKEN } else { $env:GITLAB_TOKEN }
$gitUsername = if (-not [string]::IsNullOrWhiteSpace($env:CI_JOB_TOKEN)) { 'gitlab-ci-token' } else { 'oauth2' }
if ($TestFlux -and [string]::IsNullOrWhiteSpace($gitToken)) {
    throw 'TestFlux requires a GitLab token with repository read access in CI_JOB_TOKEN or GITLAB_TOKEN.'
}
if ($TestFlux -and $env:CI_COMMIT_BRANCH -and $env:CI_COMMIT_BRANCH -ne 'main') {
    throw 'Flux integration is restricted to the protected main branch.'
}
if ($TestFlux -and (-not (Test-Path -LiteralPath $fluxComponentsPath) -or -not (Test-Path -LiteralPath $fluxBootstrapPath) -or -not (Test-Path -LiteralPath $labCaPath))) {
    throw 'Flux components, the ephemeral bootstrap manifest or the lab CA certificate were not found.'
}
if ($TestSemaphore -and -not $TestFlux) {
    throw 'TestSemaphore requires TestFlux.'
}
if ($TestSemaphore -and -not (Test-Path -LiteralPath $fluxSemaphoreBootstrapPath)) {
    throw 'Ephemeral Semaphore stack bootstrap manifest was not found.'
}
if (Test-Path -LiteralPath $vmDirectory) {
    throw "Refusing to overwrite an existing ephemeral VM directory: $vmDirectory"
}

$requiredMemoryMB = $MemoryMB + 1024
$memoryWaitStart = Get-Date
$memoryDeadline = Get-StepDeadline -Minutes $MemoryWaitMinutes
$lastMemoryReport = $null
# Browser and other desktop activity can briefly reduce available memory, so wait instead of failing on one sample.
while ($true) {
    $freeMemoryMB = [math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
    if ($freeMemoryMB -ge $requiredMemoryMB) {
        Write-Host "Free host memory: $freeMemoryMB MB (required: $requiredMemoryMB MB)."
        break
    }
    if ((Get-Date) -ge $memoryDeadline) {
        $waitedSeconds = [int]((Get-Date) - $memoryWaitStart).TotalSeconds
        throw "Not enough free host memory for a $MemoryMB MB VM plus 1 GiB headroom after waiting $waitedSeconds seconds; available: $freeMemoryMB MB, required: $requiredMemoryMB MB."
    }
    if (-not $lastMemoryReport -or ((Get-Date) - $lastMemoryReport).TotalSeconds -ge 60) {
        Write-Host "Waiting for free host memory: $freeMemoryMB MB available, $requiredMemoryMB MB required (until $($memoryDeadline.ToString('HH:mm:ss')))."
        $lastMemoryReport = Get-Date
    }
    Start-Sleep -Seconds 10
}

$labRoot = Join-Path $env:USERPROFILE 'Documents\K3sLab'
$baseName = [IO.Path]::GetFileName($BaseVmdk)
$references = Get-ChildItem -LiteralPath $labRoot -Recurse -Filter '*.vmx' -ErrorAction SilentlyContinue |
    Select-String -SimpleMatch $baseName
if ($references) {
    throw 'The selected base disk is referenced by an existing VMX; refusing to copy a potentially active disk.'
}

$useUvForSeed = $false
if ($python) {
    & $python -c 'import pycdlib' 2>$null
    if ($LASTEXITCODE -ne 0) { $useUvForSeed = $true }
}
else {
    $useUvForSeed = $true
}
if ($useUvForSeed -and -not $uv) {
    throw 'Python package pycdlib (or uv) is required. Install it with: python -m pip install --user pycdlib'
}

New-Item -ItemType Directory -Path $vmDirectory | Out-Null
$createdDirectory = $true

try {
    $diskPath = Join-Path $vmDirectory 'root.vmdk'
    $seedPath = Join-Path $vmDirectory 'seed.iso'
    $privateKey = Join-Path $vmDirectory 'id_ed25519'
    $knownHosts = Join-Path $vmDirectory 'known_hosts'
    & $vdiskmanager -r $BaseVmdk -t 0 $diskPath
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not convert the base cloud disk to a writable growable VMDK.'
    }

    $keygenInfo = New-Object System.Diagnostics.ProcessStartInfo
    $keygenInfo.FileName = $sshKeygen
    $keygenInfo.Arguments = '-q -t ed25519 -N "" -f "{0}"' -f $privateKey
    $keygenInfo.UseShellExecute = $false
    $keygenProcess = [System.Diagnostics.Process]::Start($keygenInfo)
    $keygenProcess.WaitForExit()
    if ($keygenProcess.ExitCode -ne 0) {
        throw 'Could not generate an ephemeral SSH key.'
    }

    if ($useUvForSeed) {
        & $uv run --with pycdlib python $seedGenerator --output $seedPath --hostname $vmName --ssh-public-key "$privateKey.pub" --k3s-version $K3sVersion
    }
    else {
        & $python $seedGenerator --output $seedPath --hostname $vmName --ssh-public-key "$privateKey.pub" --k3s-version $K3sVersion
    }
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not generate the NoCloud seed ISO.'
    }

    $vmx = @"
.encoding = "UTF-8"
config.version = "8"
virtualHW.version = "20"
displayName = "$vmName"
guestOS = "ubuntu-64"
memsize = "$MemoryMB"
numvcpus = "$CpuCount"
scsi0.present = "TRUE"
scsi0.virtualDev = "lsilogic"
scsi0:0.present = "TRUE"
scsi0:0.fileName = "root.vmdk"
sata0.present = "TRUE"
sata0:0.present = "TRUE"
sata0:0.deviceType = "cdrom-image"
sata0:0.fileName = "seed.iso"
sata0:0.startConnected = "TRUE"
ethernet0.present = "TRUE"
ethernet0.connectionType = "nat"
ethernet0.virtualDev = "e1000"
ethernet0.pciSlotNumber = "19"
ethernet0.addressType = "generated"
ethernet0.startConnected = "TRUE"
usb.present = "FALSE"
sound.present = "FALSE"
"@
    Set-Content -LiteralPath $vmxPath -Value $vmx -Encoding ASCII

    Write-Host "Starting isolated VM $vmName ($CpuCount vCPU, $MemoryMB MB RAM)."
    & $vmrun -T ws start $vmxPath nogui
    if ($LASTEXITCODE -ne 0) {
        throw 'VMware could not start the ephemeral VM.'
    }

    $ipDeadline = Get-StepDeadline -Minutes $TimeoutMinutes
    $ip = $null
    while ((Get-Date) -lt $ipDeadline -and -not $ip) {
        $ipOutput = & $vmrun -T ws getGuestIPAddress $vmxPath 2>$null
        if ($LASTEXITCODE -eq 0) {
            $ip = $ipOutput | Where-Object { $_ -match '^(\d{1,3}\.){3}\d{1,3}$' } | Select-Object -Last 1
        }
        if (-not $ip) {
            Start-Sleep -Seconds 5
        }
    }
    if (-not $ip) {
        throw 'VMware Tools did not return an IPv4 address within the time limit.'
    }
    Write-Host "Ephemeral VM received $ip. Waiting for K3s node readiness."

    $sshArgs = @(
        '-i', $privateKey,
        '-o', 'BatchMode=yes',
        '-o', 'IdentitiesOnly=yes',
        '-o', 'StrictHostKeyChecking=accept-new',
        '-o', "UserKnownHostsFile=$knownHosts",
        '-o', 'ConnectTimeout=10',
        "kubeadmin@$ip"
    )
    $deadline = Get-StepDeadline -Minutes $TimeoutMinutes
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl get nodes --no-headers'
        if ($sshResult.ExitCode -eq 0 -and $sshResult.Output -match '\sReady\s') {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 5
    }
    if (-not $ready) {
        throw 'K3s did not report a Ready node within the time limit.'
    }

    $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl wait --for=condition=Ready node --all --timeout=60s && sudo k3s kubectl get nodes -o wide && sudo k3s kubectl get --raw=/readyz'
    if ($sshResult.ExitCode -ne 0) {
        throw 'Ephemeral K3s smoke test failed.'
    }
    $sshResult.Output | ForEach-Object { Write-Host $_ }
    Write-Host 'Ephemeral K3s smoke test passed.'

    if ($TestFlux) {
        Write-Host 'Installing Flux controllers into the isolated cluster.'
        $fluxComponents = Get-Content -LiteralPath $fluxComponentsPath -Raw
        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl apply --server-side --field-manager=flux-bootstrap -f -' -StandardInput $fluxComponents
        if ($sshResult.ExitCode -ne 0) {
            throw "Could not install Flux components: $($sshResult.Error)"
        }
        $sshResult.Output | ForEach-Object { Write-Host $_ }

        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl -n flux-system rollout status deployment/source-controller --timeout=120s && sudo k3s kubectl -n flux-system rollout status deployment/kustomize-controller --timeout=120s'
        if ($sshResult.ExitCode -ne 0) {
            throw "Flux controllers did not become ready: $($sshResult.Error)"
        }

        $gitAuthManifest = [ordered]@{
            apiVersion = 'v1'
            kind = 'Secret'
            metadata = [ordered]@{ name = 'ephemeral-git-auth'; namespace = 'flux-system' }
            type = 'Opaque'
            data = ConvertTo-SecretData -Values ([ordered]@{
                username = $gitUsername
                password = $gitToken
                'ca.crt' = [IO.File]::ReadAllText($labCaPath)
            })
        } | ConvertTo-Json -Depth 4
        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl apply --server-side --field-manager=flux-ephemeral -f -' -StandardInput $gitAuthManifest
        $gitAuthManifest = $null
        if ($sshResult.ExitCode -ne 0) {
            throw "Could not create ephemeral Flux authentication Secret: $($sshResult.Error)"
        }
        $sshResult.Output | ForEach-Object { Write-Host $_ }

        $fluxBootstrap = Get-Content -LiteralPath $fluxBootstrapPath -Raw
        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl apply --server-side --field-manager=flux-ephemeral -f -' -StandardInput $fluxBootstrap
        if ($sshResult.ExitCode -ne 0) {
            throw "Could not apply ephemeral Flux bootstrap: $($sshResult.Error)"
        }
        $sshResult.Output | ForEach-Object { Write-Host $_ }

        $fluxChecks = 'sudo k3s kubectl -n flux-system wait --for=condition=Ready gitrepository/ephemeral-source --timeout=180s && sudo k3s kubectl -n flux-system wait --for=condition=Ready kustomization/ephemeral-smoke --timeout=180s && sudo k3s kubectl -n flux-smoke rollout status deployment/hello-web --timeout=120s && sudo k3s kubectl -n flux-smoke exec deployment/hello-web -- wget -qO- http://127.0.0.1:8080/'
        $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand $fluxChecks
        if ($sshResult.ExitCode -ne 0) {
            throw "Flux reconciliation or application smoke test failed: $($sshResult.Error)"
        }
        $sshResult.Output | ForEach-Object { Write-Host $_ }
        Write-Host 'Ephemeral Flux GitOps smoke test passed.'

        if ($TestSemaphore) {
            Write-Host 'Creating random test-only Secrets for the Semaphore stack.'
            $dbAuthData = ConvertTo-SecretData -Values ([ordered]@{
                username = 'semaphore'
                password = New-RandomSecretValue
            })
            $credentialData = ConvertTo-SecretData -Values ([ordered]@{
                'admin-password' = New-RandomSecretValue
                'access-key-encryption' = New-RandomSecretValue
                'cookie-hash' = New-RandomSecretValue
                'cookie-encryption' = New-RandomSecretValue
            })
            $secretManifest = [ordered]@{
                apiVersion = 'v1'
                kind = 'List'
                items = @(
                    [ordered]@{ apiVersion = 'v1'; kind = 'Namespace'; metadata = [ordered]@{ name = 'postgres-lab' } },
                    [ordered]@{ apiVersion = 'v1'; kind = 'Namespace'; metadata = [ordered]@{ name = 'automation' } },
                    [ordered]@{ apiVersion = 'v1'; kind = 'Secret'; type = 'kubernetes.io/basic-auth'; metadata = [ordered]@{ name = 'semaphore-db-auth'; namespace = 'postgres-lab' }; data = $dbAuthData },
                    [ordered]@{ apiVersion = 'v1'; kind = 'Secret'; type = 'kubernetes.io/basic-auth'; metadata = [ordered]@{ name = 'semaphore-db-auth'; namespace = 'automation' }; data = $dbAuthData },
                    [ordered]@{ apiVersion = 'v1'; kind = 'Secret'; type = 'Opaque'; metadata = [ordered]@{ name = 'semaphore-credentials'; namespace = 'automation' }; data = $credentialData }
                )
            } | ConvertTo-Json -Depth 8
            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl apply --server-side --field-manager=ephemeral-test -f -' -StandardInput $secretManifest
            $dbAuthData = $null
            $credentialData = $null
            $secretManifest = $null
            if ($sshResult.ExitCode -ne 0) {
                throw "Could not create test-only Semaphore Secrets: $($sshResult.Error)"
            }
            $sshResult.Output | ForEach-Object { Write-Host $_ }

            $semaphoreBootstrap = Get-Content -LiteralPath $fluxSemaphoreBootstrapPath -Raw
            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl apply --server-side --field-manager=flux-ephemeral -f -' -StandardInput $semaphoreBootstrap
            if ($sshResult.ExitCode -ne 0) {
                throw "Could not apply the ephemeral Semaphore Flux stack: $($sshResult.Error)"
            }
            $sshResult.Output | ForEach-Object { Write-Host $_ }

            $stackWaits = [ordered]@{
                'ephemeral-cnpg-operator' = 600
                'ephemeral-postgres-lab' = 900
                'ephemeral-semaphore' = 600
            }
            foreach ($kustomization in $stackWaits.Keys) {
                Write-Host "Waiting for Flux Kustomization $kustomization."
                $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand "sudo k3s kubectl -n flux-system wait --for=condition=Ready kustomization/$kustomization --timeout=$($stackWaits[$kustomization])s"
                if ($sshResult.ExitCode -ne 0) {
                    throw "Flux Kustomization $kustomization did not become Ready: $($sshResult.Error)"
                }
                $sshResult.Output | ForEach-Object { Write-Host $_ }
            }

            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl -n postgres-lab wait --for=condition=Ready cluster/pg-ha-lab --timeout=120s && sudo k3s kubectl -n automation rollout status deployment/semaphore --timeout=180s'
            if ($sshResult.ExitCode -ne 0) {
                throw "PostgreSQL or Semaphore did not become ready: $($sshResult.Error)"
            }
            $sshResult.Output | ForEach-Object { Write-Host $_ }

            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl -n automation exec deployment/semaphore -c semaphore -- wget -qO- http://127.0.0.1:3000/ansible/api/ping'
            if ($sshResult.ExitCode -ne 0 -or $sshResult.Output.Trim() -ne 'pong') {
                throw "Semaphore API ping failed: $($sshResult.Error)"
            }
            Write-Host 'Semaphore API ping returned pong.'

            $loginScript = @'
set -eu
umask 077
body=$(mktemp /tmp/login.XXXXXX)
trap 'rm -f "$body"' EXIT
printf '{"auth":"admin","password":"%s"}' "$(cat /run/secrets/admin-password)" > "$body"
wget -q -O /dev/null --header='Content-Type: application/json' --post-file="$body" http://127.0.0.1:3000/ansible/api/auth/login
echo login-ok
'@ -replace "`r", ''
            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl -n automation exec -i deployment/semaphore -c semaphore -- sh -s' -StandardInput $loginScript
            if ($sshResult.ExitCode -ne 0 -or $sshResult.Output.Trim() -ne 'login-ok') {
                throw "Semaphore admin login failed: $($sshResult.Error)"
            }
            Write-Host 'Semaphore admin login with the generated test password passed.'

            $databaseQuery = @'
SELECT 'migrations=' || (SELECT count(*) FROM migrations)
    || ' admins=' || (SELECT count(*) FROM "user" WHERE admin)
    || ' sessions=' || (SELECT count(*) FROM session)
    || ' owner=' || (SELECT pg_catalog.pg_get_userbyid(datdba) FROM pg_catalog.pg_database WHERE datname = current_database());
'@ -replace "`r", ''
            $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'primary=$(sudo k3s kubectl -n postgres-lab get cluster pg-ha-lab -o jsonpath={.status.currentPrimary}) && sudo k3s kubectl -n postgres-lab exec -i $primary -c postgres -- psql -X -d semaphore -tA -v ON_ERROR_STOP=1' -StandardInput $databaseQuery
            $databaseState = $sshResult.Output.Trim()
            if ($sshResult.ExitCode -ne 0 -or $databaseState -notmatch '^migrations=(\d+) admins=(\d+) sessions=(\d+) owner=(\S+)$') {
                throw "Could not read Semaphore database state: $($sshResult.Error)"
            }
            if ([int]$Matches[1] -lt 1 -or [int]$Matches[2] -ne 1 -or [int]$Matches[3] -lt 1 -or $Matches[4] -ne 'semaphore') {
                throw "Unexpected Semaphore database state: $databaseState"
            }
            Write-Host "Semaphore database state: $databaseState"
            Write-Host 'Ephemeral Semaphore GitOps stack test passed.'
        }
    }

    $succeeded = $true
}
catch {
    Write-Warning "Test failed: $($_.Exception.Message)"
    if ($sshArgs) {
        Write-Warning 'Collecting diagnostics from the ephemeral cluster.'
        $diagnostics = 'sudo k3s kubectl get nodes -o wide; sudo k3s kubectl -n flux-system get gitrepositories,kustomizations; sudo k3s kubectl get pods -A -o wide; sudo k3s kubectl get events -A --sort-by=.lastTimestamp | tail -n 40; sudo k3s kubectl get clusters.postgresql.cnpg.io,databases.postgresql.cnpg.io,databaseroles.postgresql.cnpg.io -A; sudo k3s kubectl -n automation logs deployment/semaphore -c semaphore --tail=40; free -m'
        try {
            $diagnosticResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand $diagnostics -TimeoutSeconds 90
            $diagnosticResult.Output | ForEach-Object { Write-Host $_ }
            $diagnosticResult.Error | ForEach-Object { Write-Host $_ }
        }
        catch {
            Write-Warning "Could not collect diagnostics: $($_.Exception.Message)"
        }
    }
    throw
}
finally {
    $gitToken = $null
    $token = $null
    $dbAuthData = $null
    $credentialData = $null
    $secretManifest = $null
    Stop-EphemeralVm
    if ($createdDirectory -and (Test-Path -LiteralPath $vmDirectory)) {
        if ($KeepOnFailure -and -not $succeeded) {
            Write-Warning "Keeping failed VM files for diagnosis at $vmDirectory"
        }
        else {
            Remove-Item -LiteralPath $vmDirectory -Recurse -Force
        }
    }
    if ($transcriptPath) {
        $transcriptPath = $null
        Stop-Transcript | Out-Null
    }
}