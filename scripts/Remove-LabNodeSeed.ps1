param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,62}$')]
    [string]$Name,
    [Parameter(Mandatory)]
    [ipaddress]$IpAddress,
    [string]$LabRoot = "$env:USERPROFILE\Documents\K3sLab",
    [string]$VmRoot = "$env:USERPROFILE\Documents\K3sLab\el10",
    # Wait for this unit instead of the K3s server or agent ones (the Garage backup VM runs neither).
    [string]$Service,
    [ValidateRange(2, 30)]
    [int]$TimeoutMinutes = 10
)

# The NoCloud seed ISO contains the K3s token in plain text. After provisioning, disable cloud-init,
# power the VM off, remove the CD-ROM from the VMX, delete the ISO, and boot the node again.
$ErrorActionPreference = 'Stop'
$vmrun = 'C:\Program Files\VMware\VMware Workstation\vmrun.exe'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$vmDirectory = Join-Path $VmRoot $Name
$vmxPath = Join-Path $vmDirectory "$Name.vmx"
$seedPath = Join-Path $vmDirectory 'seed.iso'
$ip = $IpAddress.IPAddressToString
foreach ($path in @($vmrun, $ssh, $vmxPath, (Join-Path $LabRoot 'k3s-admin'))) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file was not found: $path"
    }
}

$sshArgs = @(
    '-i', (Join-Path $LabRoot 'k3s-admin'), '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=5',
    '-o', 'StrictHostKeyChecking=yes', '-o', "UserKnownHostsFile=$(Join-Path $VmRoot 'known_hosts')", "kubeadmin@$ip"
)
$readyCheck = if ($Service) {
    "systemctl is-active --quiet $Service && echo ready"
} else {
    '(systemctl is-active --quiet k3s || systemctl is-active --quiet k3s-agent) && echo ready'
}

function Test-VmRunning {
    (& $vmrun -T ws list) -contains $vmxPath
}

function Wait-NodeReady {
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 10
        if ((& $ssh @sshArgs $readyCheck 2>$null) -eq 'ready') {
            return
        }
    }
    throw "$Name did not come back within $TimeoutMinutes minutes. Check $vmDirectory\console.log."
}

# ssh and vmrun write expected errors to stderr while the VM is booting or stopping.
$ErrorActionPreference = 'Continue'
if (Test-VmRunning) {
    $output = & $ssh @sshArgs 'sudo touch /etc/cloud/cloud-init.disabled && echo disabled' 2>&1
    if ($output -ne 'disabled') {
        throw "Could not disable cloud-init on ${Name}: $output"
    }
    Write-Host "Stopping $Name"
    & $vmrun -T ws stop $vmxPath soft | Out-Null
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    while ((Test-VmRunning) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 5
    }
    if (Test-VmRunning) {
        throw "$Name did not shut down within $TimeoutMinutes minutes."
    }
}

$lines = [IO.File]::ReadAllLines($vmxPath) | Where-Object { $_ -notmatch '^sata0:0\.' }
$lines += 'sata0:0.present = "FALSE"'
[IO.File]::WriteAllLines($vmxPath, $lines, (New-Object Text.UTF8Encoding($false)))
Remove-Item -LiteralPath $seedPath -Force -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $seedPath) {
    throw "Could not delete $seedPath."
}

Write-Host "Starting $Name without the seed ISO"
& $vmrun -T ws start $vmxPath nogui | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "vmrun could not start $vmxPath."
}
Wait-NodeReady
Write-Host "$Name is running without the seed ISO."
