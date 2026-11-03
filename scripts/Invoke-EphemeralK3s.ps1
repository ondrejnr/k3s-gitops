[CmdletBinding()]
param(
    [ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,40}$')]
    [string]$RunId = $(if ($env:CI_PIPELINE_ID) { "$($env:CI_PIPELINE_ID)-$($env:CI_JOB_ID)" } else { Get-Date -Format 'yyyyMMddHHmmss' }),
    [string]$BaseVmdk = "$env:USERPROFILE\Documents\K3sLab\noble-server-cloudimg-amd64.vmdk",
    [ValidateRange(1, 4)]
    [int]$CpuCount = 1,
    [ValidateRange(1024, 4096)]
    [int]$MemoryMB = 1536,
    [ValidateRange(5, 30)]
    [int]$TimeoutMinutes = 20,
    [string]$K3sVersion = 'v1.36.5+k3s1',
    [switch]$KeepOnFailure
)

$ErrorActionPreference = 'Stop'
$vmrun = 'C:\Program Files\VMware\VMware Workstation\vmrun.exe'
$vdiskmanager = 'C:\Program Files\VMware\VMware Workstation\vmware-vdiskmanager.exe'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$sshKeygen = "$env:WINDIR\System32\OpenSSH\ssh-keygen.exe"
$python = (Get-Command python.exe -ErrorAction Stop).Source
$seedGenerator = Join-Path $PSScriptRoot 'New-NoCloudSeed.py'
$vmRoot = Join-Path $env:TEMP 'k3s-ephemeral'
$vmName = "k3s-ci-$RunId".ToLowerInvariant()
$vmDirectory = Join-Path $vmRoot $vmName
$vmxPath = Join-Path $vmDirectory "$vmName.vmx"
$createdDirectory = $false
$succeeded = $false

function Invoke-OpenSsh {
    param(
        [Parameter(Mandatory)]
        [string]$Executable,
        [Parameter(Mandatory)]
        [string[]]$BaseArguments,
        [Parameter(Mandatory)]
        [string]$RemoteCommand
    )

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
    $process = [System.Diagnostics.Process]::Start($startInfo)
    $stdout = $process.StandardOutput.ReadToEnd()
    $stderr = $process.StandardError.ReadToEnd()
    $process.WaitForExit()

    [pscustomobject]@{
        ExitCode = $process.ExitCode
        Output = $stdout
        Error = $stderr
    }
}

if (-not (Test-Path -LiteralPath $vmrun) -or -not (Test-Path -LiteralPath $vdiskmanager) -or -not (Test-Path -LiteralPath $ssh) -or -not (Test-Path -LiteralPath $sshKeygen)) {
    throw 'VMware Workstation or OpenSSH tools were not found.'
}
if (-not (Test-Path -LiteralPath $BaseVmdk) -or -not (Test-Path -LiteralPath $seedGenerator)) {
    throw 'The clean Ubuntu cloud disk or NoCloud seed generator was not found.'
}
if (Test-Path -LiteralPath $vmDirectory) {
    throw "Refusing to overwrite an existing ephemeral VM directory: $vmDirectory"
}

$freeMemoryMB = [math]::Floor((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024)
if ($freeMemoryMB -lt ($MemoryMB + 1024)) {
    throw "Not enough free host memory for a $MemoryMB MB VM plus 1 GiB headroom; available: $freeMemoryMB MB."
}

$labRoot = Join-Path $env:USERPROFILE 'Documents\K3sLab'
$baseName = [IO.Path]::GetFileName($BaseVmdk)
$references = Get-ChildItem -LiteralPath $labRoot -Recurse -Filter '*.vmx' -ErrorAction SilentlyContinue |
    Select-String -SimpleMatch $baseName
if ($references) {
    throw 'The selected base disk is referenced by an existing VMX; refusing to copy a potentially active disk.'
}

& $python -c 'import pycdlib' 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'Python package pycdlib is required. Install it with: python -m pip install --user pycdlib'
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

    & $python $seedGenerator --output $seedPath --hostname $vmName --ssh-public-key "$privateKey.pub" --k3s-version $K3sVersion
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

    $ipDeadline = (Get-Date).AddMinutes($TimeoutMinutes)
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
        throw "VMware Tools did not return an IPv4 address within $TimeoutMinutes minutes."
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
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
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
        throw "K3s did not report a Ready node within $TimeoutMinutes minutes."
    }

    $sshResult = Invoke-OpenSsh -Executable $ssh -BaseArguments $sshArgs -RemoteCommand 'sudo k3s kubectl wait --for=condition=Ready node --all --timeout=60s && sudo k3s kubectl get nodes -o wide && sudo k3s kubectl get --raw=/readyz'
    if ($sshResult.ExitCode -ne 0) {
        throw 'Ephemeral K3s smoke test failed.'
    }
    $sshResult.Output | ForEach-Object { Write-Host $_ }
    Write-Host 'Ephemeral K3s smoke test passed.'
    $succeeded = $true
}
finally {
    if (Test-Path -LiteralPath $vmxPath) {
        $running = & $vmrun -T ws list 2>$null
        if ($running -contains $vmxPath) {
            & $vmrun -T ws stop $vmxPath hard | Out-Null
        }
    }
    if ($createdDirectory -and (Test-Path -LiteralPath $vmDirectory)) {
        if ($KeepOnFailure -and -not $succeeded) {
            Write-Warning "Keeping failed VM files for diagnosis at $vmDirectory"
        }
        else {
            Remove-Item -LiteralPath $vmDirectory -Recurse -Force
        }
    }
}