param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,62}$')]
    [string]$Name,
    [Parameter(Mandatory)]
    [ValidateSet('server', 'agent')]
    [string]$Role,
    [Parameter(Mandatory)]
    [ipaddress]$IpAddress,
    [Parameter(Mandatory)]
    [ValidatePattern('^00:50:56:[0-3][0-9a-fA-F](:[0-9a-fA-F]{2}){2}$')]
    [string]$MacAddress,
    [ValidateRange(1024, 16384)]
    [int]$MemoryMB = 2048,
    [ValidateRange(1, 8)]
    [int]$CpuCount = 2,
    [ValidateRange(12, 200)]
    [int]$DiskGB = 25,
    [string]$ServerIp = '192.168.93.10',
    [string]$K3sVersion = 'v1.36.5+k3s1',
    [string]$LabRoot = "$env:USERPROFILE\Documents\K3sLab",
    [string]$VmRoot = "$env:USERPROFILE\Documents\K3sLab\el10",
    [string]$BaseVmdk = "$env:USERPROFILE\Documents\K3sLab\el10\images\centos10-base.vmdk",
    [string]$TokenFile = "$env:USERPROFILE\Documents\K3sLab\secrets\k3s-token",
    [string]$Interface = 'ens160',
    [ValidateRange(5, 60)]
    [int]$TimeoutMinutes = 25,
    # Keep seed.iso attached for debugging. It contains the K3s token.
    [switch]$KeepSeed
)

$ErrorActionPreference = 'Stop'
$vmrun = 'C:\Program Files\VMware\VMware Workstation\vmrun.exe'
$vdiskmanager = 'C:\Program Files\VMware\VMware Workstation\vmware-vdiskmanager.exe'
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$sshKeygen = "$env:WINDIR\System32\OpenSSH\ssh-keygen.exe"
$keyFile = Join-Path $LabRoot 'k3s-admin'
$publicKey = "$keyFile.pub"
$knownHosts = Join-Path $VmRoot 'known_hosts'
$vmDirectory = Join-Path $VmRoot $Name
$vmxPath = Join-Path $vmDirectory "$Name.vmx"
$ip = $IpAddress.IPAddressToString

foreach ($path in @($vmrun, $vdiskmanager, $ssh, $sshKeygen, $keyFile, $publicKey, $BaseVmdk)) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required file was not found: $path"
    }
}
if (Test-Path -LiteralPath $vmDirectory) {
    throw "$vmDirectory already exists. Remove the old VM first."
}
if (Test-Connection -ComputerName $ip -Count 1 -Quiet) {
    throw "$ip already answers ping. Stop the machine that uses it first."
}

function Invoke-Native {
    param([string]$FilePath, [string[]]$Arguments)
    $quoted = foreach ($argument in $Arguments) { '"' + $argument.Replace('"', '\"') + '"' }
    $process = Start-Process -FilePath $FilePath -ArgumentList ($quoted -join ' ') -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput "$env:TEMP\lab-node-out.txt" -RedirectStandardError "$env:TEMP\lab-node-err.txt"
    $output = (Get-Content "$env:TEMP\lab-node-out.txt", "$env:TEMP\lab-node-err.txt" -ErrorAction SilentlyContinue) -join "`n"
    Remove-Item "$env:TEMP\lab-node-out.txt", "$env:TEMP\lab-node-err.txt" -ErrorAction SilentlyContinue
    if ($process.ExitCode -ne 0) {
        throw "$([IO.Path]::GetFileName($FilePath)) failed with exit code $($process.ExitCode): $output"
    }
}

if (-not (Test-Path -LiteralPath $TokenFile)) {
    if ($Role -ne 'server') {
        throw "Token file $TokenFile was not found. Create the server first."
    }
    $alphabet = [char[]]'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    $token = -join ($bytes | ForEach-Object { $alphabet[$_ % $alphabet.Length] })
    [IO.File]::WriteAllText($TokenFile, $token, [Text.Encoding]::ASCII)
    $token = $null
    Write-Host "Created K3s token file $TokenFile."
}

New-Item -ItemType Directory -Path $vmDirectory | Out-Null
$diskPath = Join-Path $vmDirectory 'root.vmdk'
Write-Host "Creating $DiskGB GB disk from $BaseVmdk"
Invoke-Native $vdiskmanager @('-r', $BaseVmdk, '-t', '0', $diskPath)
Invoke-Native $vdiskmanager @('-x', "${DiskGB}GB", $diskPath)

Write-Host 'Creating cloud-init seed'
$prefix = 24
Invoke-Native 'python' @(
    (Join-Path $PSScriptRoot 'New-LabNodeSeed.py'),
    '--output', (Join-Path $vmDirectory 'seed.iso'),
    '--hostname', $Name,
    '--role', $Role,
    '--ip', "$ip/$prefix",
    '--mac', $MacAddress.ToLowerInvariant(),
    '--interface', $Interface,
    '--server-ip', $ServerIp,
    '--ssh-public-key', $publicKey,
    '--token-file', $TokenFile,
    '--k3s-version', $K3sVersion
)

$vmx = @"
.encoding = "UTF-8"
config.version = "8"
virtualHW.version = "20"
displayName = "$Name (CentOS 10)"
guestOS = "rhel9-64"
firmware = "efi"
uefi.secureBoot.enabled = "FALSE"
memsize = "$MemoryMB"
numvcpus = "$CpuCount"
cpuid.coresPerSocket = "$CpuCount"
pciBridge0.present = "TRUE"
pciBridge4.present = "TRUE"
pciBridge4.virtualDev = "pcieRootPort"
pciBridge4.functions = "8"
pciBridge5.present = "TRUE"
pciBridge5.virtualDev = "pcieRootPort"
pciBridge5.functions = "8"
pciBridge6.present = "TRUE"
pciBridge6.virtualDev = "pcieRootPort"
pciBridge6.functions = "8"
pciBridge7.present = "TRUE"
pciBridge7.virtualDev = "pcieRootPort"
pciBridge7.functions = "8"
vmci0.present = "TRUE"
hpet0.present = "TRUE"
nvme0.present = "TRUE"
nvme0.pciSlotNumber = "224"
nvme0:0.present = "TRUE"
nvme0:0.fileName = "root.vmdk"
sata0.present = "TRUE"
sata0.pciSlotNumber = "33"
sata0:0.present = "TRUE"
sata0:0.deviceType = "cdrom-image"
sata0:0.fileName = "seed.iso"
sata0:0.startConnected = "TRUE"
ethernet0.present = "TRUE"
ethernet0.connectionType = "nat"
ethernet0.virtualDev = "vmxnet3"
ethernet0.pciSlotNumber = "160"
ethernet0.addressType = "static"
ethernet0.address = "$($MacAddress.ToUpperInvariant())"
ethernet0.startConnected = "TRUE"
serial0.present = "TRUE"
serial0.fileType = "file"
serial0.fileName = "console.log"
usb.present = "FALSE"
sound.present = "FALSE"
tools.syncTime = "FALSE"
"@
[IO.File]::WriteAllText($vmxPath, $vmx, [Text.UTF8Encoding]::new($false))

if (Test-Path -LiteralPath $knownHosts) {
    Invoke-Native $sshKeygen @('-R', $ip, '-f', $knownHosts)
}

Write-Host "Starting $vmxPath"
Invoke-Native $vmrun @('-T', 'ws', 'start', $vmxPath, 'nogui')

$sshArgs = @(
    '-i', $keyFile, '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'ConnectTimeout=5',
    '-o', 'StrictHostKeyChecking=accept-new', '-o', "UserKnownHostsFile=$knownHosts", "kubeadmin@$ip"
)
$service = if ($Role -eq 'server') { 'k3s' } else { 'k3s-agent' }
$check = "test -f /var/lib/k3s-lab-provisioned && systemctl is-active --quiet $service && echo ready"
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
Write-Host "Waiting up to $TimeoutMinutes minutes for cloud-init, the reboot, and $service (console log: $vmDirectory\console.log)"
# Connection errors are expected while the VM boots; keep them from stopping the script.
$ErrorActionPreference = 'Continue'
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 15
    $output = & $ssh @sshArgs $check 2>$null
    if ($output -eq 'ready') {
        Write-Host "$Name is provisioned and $service is running."
        & $ssh @sshArgs 'sudo cloud-init status --long | head -5; getenforce; uname -r' 2>$null
        if (-not $KeepSeed) {
            & (Join-Path $PSScriptRoot 'Remove-LabNodeSeed.ps1') -Name $Name -IpAddress $ip -LabRoot $LabRoot -VmRoot $VmRoot
        }
        exit 0
    }
}
throw "$Name did not become ready within $TimeoutMinutes minutes. Check $vmDirectory\console.log or ssh to $ip."
