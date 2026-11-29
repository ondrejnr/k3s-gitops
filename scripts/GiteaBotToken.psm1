# Shared helpers for Set-FluxGiteaToken.ps1 and Set-RegistryCredential.ps1.
# Bot tokens are created inside the Gitea pod with kubectl and are never printed.
$ErrorActionPreference = 'Stop'
$script:GiteaApi = 'https://192.168.93.10/git/api/v1'

function Invoke-Sops {
    param(
        [Parameter(Mandatory)][string]$SopsExe,
        [Parameter(Mandatory)][string]$RepoRoot,
        [string]$AgeKeyFile,
        [Parameter(Mandatory)][string[]]$Arguments,
        [string]$InputText
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $SopsExe
    $psi.WorkingDirectory = $RepoRoot
    $psi.Arguments = (@('--disable-version-check') + $Arguments) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [Text.Encoding]::UTF8
    if ($AgeKeyFile) {
        $psi.EnvironmentVariables['SOPS_AGE_KEY_FILE'] = $AgeKeyFile
    }
    $process = [Diagnostics.Process]::Start($psi)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if ($InputText) {
        $process.StandardInput.Write($InputText)
    }
    $process.StandardInput.Close()
    $process.WaitForExit()
    $null = $stderr.Result
    if ($process.ExitCode -ne 0) {
        throw "sops $($Arguments[0]) failed for $($Arguments[-1]). No credentials were printed."
    }
    $stdout.Result
}

function Read-SopsDocuments {
    param(
        [Parameter(Mandatory)][string]$SopsExe,
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][string]$AgeKeyFile,
        [Parameter(Mandatory)][string]$Path
    )
    $text = Invoke-Sops -SopsExe $SopsExe -RepoRoot $RepoRoot -AgeKeyFile $AgeKeyFile -Arguments @('decrypt', $Path)
    @([regex]::Split($text.Replace("`r", ''), '(?m)^---[ \t]*\n') | Where-Object { $_.Trim() })
}

function Write-SopsFile {
    param(
        [Parameter(Mandatory)][string]$SopsExe,
        [Parameter(Mandatory)][string]$RepoRoot,
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string[]]$Documents
    )
    $content = ($Documents | ForEach-Object { $_.TrimEnd("`n") + "`n" }) -join "---`n"
    $arguments = @('encrypt', '--filename-override', $Path, '--input-type', 'yaml', '--output-type', 'yaml', '--output', $Path)
    $null = Invoke-Sops -SopsExe $SopsExe -RepoRoot $RepoRoot -Arguments $arguments -InputText $content
    Write-Host "Encrypted $Path."
}

function New-SecretDocument {
    param(
        [Parameter(Mandatory)][string]$Namespace,
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][System.Collections.IDictionary]$StringData,
        [string]$Type = 'Opaque'
    )
    $lines = @('apiVersion: v1', 'kind: Secret', 'metadata:', "  name: $Name", "  namespace: $Namespace", "type: $Type", 'stringData:')
    foreach ($key in $StringData.Keys) {
        # A JSON string is a valid double-quoted YAML scalar.
        $lines += "  ${key}: " + (ConvertTo-Json -InputObject ([string]$StringData[$key]) -Compress)
    }
    ($lines -join "`n") + "`n"
}

function New-GiteaBotToken {
    param(
        [Parameter(Mandatory)][string]$User,
        [Parameter(Mandatory)][string]$Prefix,
        [Parameter(Mandatory)][string]$Scopes
    )
    $name = '{0}-{1}' -f $Prefix, (Get-Date -Format 'yyyyMMddHHmmss')
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & kubectl -n gitea exec deploy/gitea -c gitea -- gitea admin user generate-access-token --username $User --token-name $name --scopes $Scopes --raw 2>$null
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($exitCode -ne 0) {
        throw "Gitea could not create the token $name for $User."
    }
    $value = ([string](@($output) | Select-Object -Last 1)).Trim()
    if ($value -notmatch '^[0-9a-f]{40}$') {
        throw "Gitea returned an unexpected value for the token $name."
    }
    Write-Host "Created the Gitea token $name for $User."
    [pscustomobject]@{ Name = $name; Value = $value }
}

function Get-LiveSecretValue {
    param(
        [Parameter(Mandatory)][string]$Namespace,
        [Parameter(Mandatory)][string]$Name,
        [Parameter(Mandatory)][string]$Key
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $json = & kubectl -n $Namespace get secret $Name -o json 2>$null
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($exitCode -ne 0) {
        throw "The Secret $Namespace/$Name was not found."
    }
    $encoded = (($json -join "`n") | ConvertFrom-Json).data.$Key
    if (-not $encoded) {
        throw "The Secret $Namespace/$Name has no key $Key."
    }
    [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encoded))
}

function Get-GiteaAdminHeader {
    $user = Get-LiveSecretValue -Namespace gitea -Name gitea-admin -Key username
    $password = Get-LiveSecretValue -Namespace gitea -Name gitea-admin -Key password
    # Gitea manages access tokens only with basic authentication.
    @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${user}:$password")) }
}

function Remove-StaleGiteaBotTokens {
    param(
        [Parameter(Mandatory)][string]$User,
        [Parameter(Mandatory)][string]$Prefix,
        [Parameter(Mandatory)][string[]]$LiveValues
    )
    $suffixes = @($LiveValues | ForEach-Object { $_.Substring($_.Length - 8) } | Select-Object -Unique)
    if ($suffixes.Count -ne 1) {
        throw 'The live Secrets do not use the same token yet. Wait until Flux applies the merged change, then retry.'
    }
    $headers = Get-GiteaAdminHeader
    $tokens = Invoke-RestMethod -Uri "$script:GiteaApi/users/$User/tokens?limit=50" -Headers $headers -UseBasicParsing
    $matching = @($tokens | Where-Object { $_.name -eq $Prefix -or $_.name -like "$Prefix-*" })
    $current = @($matching | Where-Object { $_.token_last_eight -eq $suffixes[0] })
    if ($current.Count -ne 1) {
        throw "No $Prefix token of $User matches the live Secrets; nothing was deleted."
    }
    foreach ($token in $matching) {
        if ($token.id -ne $current[0].id) {
            $null = Invoke-RestMethod -Method Delete -Uri "$script:GiteaApi/users/$User/tokens/$($token.id)" -Headers $headers -UseBasicParsing
            Write-Host "Deleted the old token $($token.name)."
        }
    }
    Write-Host "Kept the token $($current[0].name), which the cluster uses."
}

Export-ModuleMember -Function Read-SopsDocuments, Write-SopsFile, New-SecretDocument, New-GiteaBotToken, Get-LiveSecretValue, Remove-StaleGiteaBotTokens
