#Requires -Version 5.1
<# 데이터 루트 초기화와 .env 작성 (구현설계서 4.3, 6.1) #>
Set-StrictMode -Version Latest

$script:DataDirs = 'config', 'originals', 'normalized', 'previews', 'uploads', 'postgres', 'redis', 'models', 'auth', 'backups', 'logs'

function Initialize-DmiDataRoot {
    <# 하위 폴더, install.json, 비밀키를 만든다. 이미 있으면 그대로 둔다. #>
    param([Parameter(Mandatory)][string]$Root)
    foreach ($d in $script:DataDirs) { New-Item -ItemType Directory -Force -Path (Join-Path $Root $d) | Out-Null }

    $install = Join-Path $Root 'config\install.json'
    if (-not (Test-Path -LiteralPath $install)) {
        $obj = [ordered]@{ installation_id = [guid]::NewGuid().ToString(); created_at = (Get-Date).ToUniversalTime().ToString('o'); schema_version = 0 }
        [IO.File]::WriteAllText($install, ($obj | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    }

    foreach ($keyFile in @((Join-Path $Root 'config\app-secret.key'), (Join-Path $Root 'auth\bridge-secret.key'))) {
        if (-not (Test-Path -LiteralPath $keyFile)) {
            $bytes = New-Object byte[] 32
            [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
            [IO.File]::WriteAllText($keyFile, [Convert]::ToBase64String($bytes), [Text.UTF8Encoding]::new($false))
            # DropMyInfo가 만든 키 파일만 현재 사용자 전용으로 바꾼다
            & icacls $keyFile /inheritance:r /grant:r "$($env:USERNAME):(R,W)" | Out-Null
        }
    }
    $dbPassword = Join-Path $Root 'config\db-password'
    if (-not (Test-Path -LiteralPath $dbPassword)) {
        $bytes = New-Object byte[] 24
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $pw = ([Convert]::ToBase64String($bytes) -replace '[+/=]', 'x')
        [IO.File]::WriteAllText($dbPassword, $pw, [Text.UTF8Encoding]::new($false))
    }
    return (Get-Content -LiteralPath $install -Raw -Encoding utf8 | ConvertFrom-Json)
}

function Read-DmiEnvFile {
    param([Parameter(Mandatory)][string]$File)
    $map = [ordered]@{}
    if (Test-Path -LiteralPath $File) {
        foreach ($line in Get-Content -LiteralPath $File -Encoding utf8) {
            if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*)$') { $map[$Matches[1]] = $Matches[2].Trim('"') }
        }
    }
    return $map
}

function Write-DmiEnvFile {
    param([Parameter(Mandatory)][string]$File, [Parameter(Mandatory)][System.Collections.IDictionary]$Values)
    $lines = foreach ($k in $Values.Keys) { "$k=$($Values[$k])" }
    [IO.File]::WriteAllText($File, (($lines -join "`n") + "`n"), [Text.UTF8Encoding]::new($false))
}

function ConvertTo-DmiComposePath {
    <# compose bind mount 소스용: 'D:\Data' → 'D:/Data' #>
    param([Parameter(Mandatory)][string]$Path)
    return ($Path -replace '\\', '/').TrimEnd('/')
}

Export-ModuleMember -Function Initialize-DmiDataRoot, Read-DmiEnvFile, Write-DmiEnvFile, ConvertTo-DmiComposePath
