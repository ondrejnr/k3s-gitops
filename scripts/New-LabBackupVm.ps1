param(
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,62}$')]
    [string]$Name = 'lab-backup',
    [ipaddress]$IpAddress = '192.168.93.20',
    [ValidatePattern('^00:50:56:[0-3][0-9a-fA-F](:[0-9a-fA-F]{2}){2}$')]
    [string]$MacAddress = '00:50:56:23:93:20',
    [ValidateRange(1024, 8192)]
    [int]$MemoryMB = 1536,
    [ValidateRange(1, 4)]
    [int]$CpuCount = 2,
    [ValidateRange(12, 200)]
    [int]$DiskGB = 30,
    [string]$GarageVersion = 'v2.6.0',
    [string]$Bucket = 'cnpg-backups',
    [string]$KeyName = 'cnpg',
    [string]$LabRoot = "$env:USERPROFILE\Documents\K3sLab",
    [string]$VmRoot = "$env:USERPROFILE\Documents\K3sLab\el10",
    [string]$BaseVmdk = "$env:USERPROFILE\Documents\K3sLab\el10\images\centos10-base.vmdk",
    [string]$Interface = 'ens160',
    [ValidateRange(5, 60)]
    [int]$TimeoutMinutes = 25,
    # Keep seed.iso attached for debugging cloud-init; Garage credentials are generated inside the VM.
    [switch]$KeepSeed,
    # Leave the VM out of the VMware Workstation library (it still runs headless).
    [switch]$SkipLibrary
)

# Builds the small Garage (S3) VM that holds the database backups outside the cluster.
# It is a plain CentOS Stream 10 guest without K3s: New-LabNode.ps1 installs K3s, this one does not.
# MinIO was the first choice, but the community project is archived and publishes no binaries any more.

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
$credentialFile = Join-Path $LabRoot "secrets\garage-s3-credentials"
$webuiCredentialFile = Join-Path $LabRoot "secrets\garage-webui-credentials"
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
        -RedirectStandardOutput "$env:TEMP\lab-backup-out.txt" -RedirectStandardError "$env:TEMP\lab-backup-err.txt"
    $output = (Get-Content "$env:TEMP\lab-backup-out.txt", "$env:TEMP\lab-backup-err.txt" -ErrorAction SilentlyContinue) -join "`n"
    Remove-Item "$env:TEMP\lab-backup-out.txt", "$env:TEMP\lab-backup-err.txt" -ErrorAction SilentlyContinue
    if ($process.ExitCode -ne 0) {
        throw "$([IO.Path]::GetFileName($FilePath)) failed with exit code $($process.ExitCode): $output"
    }
}

New-Item -ItemType Directory -Path $vmDirectory | Out-Null
$diskPath = Join-Path $vmDirectory 'root.vmdk'
Write-Host "Creating $DiskGB GB disk from $BaseVmdk"
Invoke-Native $vdiskmanager @('-r', $BaseVmdk, '-t', '0', $diskPath)
Invoke-Native $vdiskmanager @('-x', "${DiskGB}GB", $diskPath)

Write-Host 'Creating cloud-init seed'
Invoke-Native 'python' @(
    (Join-Path $PSScriptRoot 'New-BackupVmSeed.py'),
    '--output', (Join-Path $vmDirectory 'seed.iso'),
    '--hostname', $Name,
    '--ip', "$ip/24",
    '--mac', $MacAddress.ToLowerInvariant(),
    '--interface', $Interface,
    '--ssh-public-key', $publicKey,
    '--garage-version', $GarageVersion,
    '--bucket', $Bucket,
    '--key-name', $KeyName
)

$vmx = @"
.encoding = "UTF-8"
config.version = "8"
virtualHW.version = "20"
displayName = "$Name (Garage S3 backup)"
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
$check = "test -f /var/lib/lab-backup-provisioned && systemctl is-active --quiet garage && systemctl is-active --quiet garage-webui && echo ready"
$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
Write-Host "Waiting up to $TimeoutMinutes minutes for cloud-init and Garage (console log: $vmDirectory\console.log)"
# Connection errors are expected while the VM boots; keep them from stopping the script.
$ErrorActionPreference = 'Continue'
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 15
    $output = & $ssh @sshArgs $check 2>$null
    if ($output -eq 'ready') {
        Write-Host "$Name is provisioned; Garage and its web UI are running."
        & $ssh @sshArgs 'sudo cat /var/lib/lab-backup-garage-version; getenforce; free -m | head -2' 2>$null
        # The S3 credentials live in /root/garage-s3.txt on the VM; copy them off-Git next to the k3s token.
        $credentials = & $ssh @sshArgs 'sudo cat /root/garage-s3.txt' 2>$null
        $requiredCredentials = @('endpoint=', 'region=', 'bucket=', 'access_key=', 'secret_key=')
        foreach ($required in $requiredCredentials) {
            if (-not ($credentials | Where-Object { $_.StartsWith($required) })) {
                throw "Garage credential export is missing '$required'. Credentials were not saved."
            }
        }
        [IO.File]::WriteAllText($credentialFile, (($credentials -join "`n") + "`n"), [Text.Encoding]::ASCII)
        Write-Host "Saved S3 credentials to $credentialFile"
        $webuiCredentials = & $ssh @sshArgs 'sudo cat /root/garage-webui.txt' 2>$null
        foreach ($required in @('url=', 'username=', 'password=')) {
            if (-not ($webuiCredentials | Where-Object { $_.StartsWith($required) })) {
                throw "Garage web UI credential export is missing '$required'. Credentials were not saved."
            }
        }
        [IO.File]::WriteAllText($webuiCredentialFile, (($webuiCredentials -join "`n") + "`n"), [Text.Encoding]::ASCII)
        Write-Host "Saved web UI login to $webuiCredentialFile"
        if (-not $KeepSeed) {
            & (Join-Path $PSScriptRoot 'Remove-LabNodeSeed.ps1') -Name $Name -IpAddress $ip -LabRoot $LabRoot -VmRoot $VmRoot -Service garage
        }
        # vmrun starts the VM headless and does not add it to the Workstation library. Opening the .vmx in
        # Workstation adds it there and attaches to the running VM without restarting it.
        $workstation = Join-Path (Split-Path -Parent $vmrun) 'vmware.exe'
        if (-not $SkipLibrary -and (Test-Path -LiteralPath $workstation)) {
            Start-Process -FilePath $workstation -ArgumentList "`"$vmxPath`""
            Write-Host "Opened $Name in VMware Workstation (added to the library)."
        }
        exit 0
    }
}
throw "$Name did not become ready within $TimeoutMinutes minutes. Check $vmDirectory\console.log or ssh to $ip."