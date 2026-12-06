param(
    [string]$BackupRoot = "$env:USERPROFILE\Documents\K3sLab\backups\gitea",
    [ValidateRange(1, 365)]
    [int]$Keep = 7,
    [ValidateRange(0, 168)]
    [int]$MinimumAgeHours = 0,
    [switch]$Register
)

# Backs up Gitea (database, repositories, registry packages and configuration) with
# gitea dump and stores the archive on this host. Restore steps are in docs/gitea.md.
# -Register adds an hourly Scheduled Task for the current user (while signed in) that
# keeps one backup per day while the cluster is running; it skips when the cluster is off.
$ErrorActionPreference = 'Stop'
$selector = 'app.kubernetes.io/name=gitea,app.kubernetes.io/instance=gitea'
$remoteFile = '/tmp/gitea-backup.tar.gz'
$taskName = 'K3sLab Gitea backup'
$gcsBucket = 'k3s-lab-backups-907165679331'
$gcsCredentials = "$env:USERPROFILE\Documents\K3sLab\secrets\gcs-backups\gitea-backup-writer.json"
$gcsPrefix = 'gitea'

if ($Register) {
    # Interactive tasks need no administrator rights; conhost --headless hides the console.
    $arguments = '--headless "{0}" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{1}" -BackupRoot "{2}" -Keep {3} -MinimumAgeHours 20' -f "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe", $PSCommandPath, $BackupRoot, $Keep
    $action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\conhost.exe" -Argument $arguments
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 1)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Daily gitea dump of the K3s lab (scripts/Backup-Gitea.ps1).' -Force | Out-Null
    Write-Host "Registered the Scheduled Task '$taskName'."
    return
}

$null = New-Item -ItemType Directory -Force -Path $BackupRoot
$logFile = Join-Path $BackupRoot 'backup.log'
function Write-Log([string]$Message) {
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Message
    Add-Content -LiteralPath $logFile -Value $line
    Write-Host $line
}

function Invoke-Kubectl {
    param([string[]]$Arguments, [string]$OutFile)
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = 'kubectl'
    $startInfo.Arguments = $Arguments -join ' '
    $startInfo.UseShellExecute = $false
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $process = [Diagnostics.Process]::Start($startInfo)
    $stderr = $process.StandardError.ReadToEndAsync()
    if ($OutFile) {
        $stream = [IO.File]::Create($OutFile)
        try {
            $process.StandardOutput.BaseStream.CopyTo($stream)
        }
        finally {
            $stream.Dispose()
        }
        $stdout = ''
    }
    else {
        $stdout = $process.StandardOutput.ReadToEnd()
    }
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) {
        throw "kubectl $($Arguments[0..2] -join ' ') failed: $($stderr.Result.Trim())"
    }
    $stdout.Trim()
}

function Invoke-GcsUpload([string]$Archive) {
    $uploader = Join-Path $PSScriptRoot 'Upload-Gcs.py'
    if (-not (Test-Path -LiteralPath $uploader)) {
        throw "GCS uploader was not found: $uploader"
    }
    if (-not (Test-Path -LiteralPath $gcsCredentials)) {
        throw "GCS service account key was not found: $gcsCredentials"
    }
    & python $uploader --credentials $gcsCredentials --bucket $gcsBucket --prefix $gcsPrefix $Archive
    if ($LASTEXITCODE -ne 0) {
        throw "GCS upload failed for $(Split-Path -Leaf $Archive)."
    }
}

$archives = Get-ChildItem -LiteralPath $BackupRoot -Filter 'gitea-*.tar.gz' -File | Sort-Object LastWriteTime
foreach ($archive in $archives) {
    $marker = "$($archive.FullName).gcs-uploaded"
    if (-not (Test-Path -LiteralPath $marker)) {
        try {
            Invoke-GcsUpload -Archive $archive.FullName
            [IO.File]::WriteAllText($marker, "gs://$gcsBucket/$gcsPrefix/$($archive.Name)")
            Write-Log "Uploaded $($archive.Name) to gs://$gcsBucket/$gcsPrefix/"
        }
        catch {
            Write-Log "FAILED to upload $($archive.Name): $($_.Exception.Message)"
            throw
        }
    }
}

$newest = Get-ChildItem -LiteralPath $BackupRoot -Filter 'gitea-*.tar.gz' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($MinimumAgeHours -gt 0 -and $newest -and $newest.LastWriteTime -gt (Get-Date).AddHours(-$MinimumAgeHours)) {
    return
}

try {
    $pod = Invoke-Kubectl -Arguments @('-n', 'gitea', 'get', 'pod', '-l', $selector, '--field-selector=status.phase=Running', '-o', 'jsonpath={.items[0].metadata.name}', '--request-timeout=15s')
}
catch {
    if ($MinimumAgeHours -gt 0) {
        # Scheduled run while the lab is off.
        return
    }
    throw
}
if (-not $pod) {
    throw 'No running Gitea pod was found.'
}

$target = Join-Path $BackupRoot ('gitea-{0:yyyyMMdd-HHmmss}.tar.gz' -f (Get-Date))
$partial = "$target.partial"
$exec = @('-n', 'gitea', 'exec', $pod, '-c', 'gitea', '--')
try {
    $null = Invoke-Kubectl -Arguments ($exec + @('sh', '-c', "`"rm -f $remoteFile && gitea dump --type tar.gz --file $remoteFile --tempdir /tmp --skip-log --quiet`""))
    $size = [long](Invoke-Kubectl -Arguments ($exec + @('stat', '-c', '%s', $remoteFile)))
    $null = Invoke-Kubectl -Arguments ($exec + @('cat', $remoteFile)) -OutFile $partial
    if ((Get-Item -LiteralPath $partial).Length -ne $size) {
        throw "The copied archive has $((Get-Item -LiteralPath $partial).Length) bytes instead of $size."
    }
    $entries = & "$env:WINDIR\System32\tar.exe" -tzf $partial
    if ($LASTEXITCODE -ne 0 -or -not ($entries -match '^(\./)?gitea-db\.sql$')) {
        throw 'The archive is unreadable or has no gitea-db.sql.'
    }
    Move-Item -LiteralPath $partial -Destination $target
    Invoke-GcsUpload -Archive $target
    [IO.File]::WriteAllText("$target.gcs-uploaded", "gs://$gcsBucket/$gcsPrefix/$(Split-Path -Leaf $target)")
    Write-Log ('OK {0} ({1:N1} MB, pod {2})' -f (Split-Path -Leaf $target), ($size / 1MB), $pod)
}
catch {
    Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue
    Write-Log "FAILED: $($_.Exception.Message)"
    throw
}
finally {
    try {
        $null = Invoke-Kubectl -Arguments ($exec + @('rm', '-f', $remoteFile))
    }
    catch {
        Write-Log "Could not remove ${remoteFile} in ${pod}: $($_.Exception.Message)"
    }
}

Get-ChildItem -LiteralPath $BackupRoot -Filter 'gitea-*.tar.gz' | Sort-Object LastWriteTime -Descending |
    Select-Object -Skip $Keep | ForEach-Object {
        $marker = "$($_.FullName).gcs-uploaded"
        if (-not (Test-Path -LiteralPath $marker)) {
            throw "Refusing to delete backup without a verified GCS upload: $($_.Name)"
        }
        Remove-Item -LiteralPath $_.FullName
        Remove-Item -LiteralPath $marker
        Write-Log "Removed the old backup $($_.Name)"
    }
