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
    # 호스트 에이전트 페어링 토큰 (Phase 41): api 컨테이너만 이 값으로 에이전트를 부른다
    $agentToken = Join-Path $Root 'config\agent-token'
    if (-not (Test-Path -LiteralPath $agentToken)) {
        $bytes = New-Object byte[] 32
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $tok = -join ($bytes | ForEach-Object { $_.ToString('x2') })
        [IO.File]::WriteAllText($agentToken, $tok, [Text.UTF8Encoding]::new($false))
    }
    return (Get-Content -LiteralPath $install -Raw -Encoding utf8 | ConvertFrom-Json)
}

function Start-DmiHostAgent {
    <# 호스트 에이전트를 창 없이 띄운다. 이미 응답하면 그대로 둔다. 실행 파일이 없으면 건너뛴다(PC 실측 없이 동작). #>
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][string]$Repo)
    $token = Join-Path $Root 'config\agent-token'
    $exe = @((Join-Path $Root 'agent\dmi-host-agent.exe'), (Join-Path $Repo 'services\host-agent\dist\dmi-host-agent.exe'), (Join-Path $Repo 'dmi-host-agent.exe')) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $exe) { return 'missing' }
    try {
        $h = @{ Authorization = 'Bearer ' + (Get-Content -LiteralPath $token -Raw).Trim() }
        $null = Invoke-RestMethod -Uri 'http://127.0.0.1:17833/v1/health' -Headers $h -TimeoutSec 2
        return 'running'
    } catch { }
    # 다른 데이터 루트의 토큰으로 떠 있는 옛 에이전트는 멈추고 새로 띄운다
    Get-Process -Name 'dmi-host-agent' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Process -FilePath $exe -ArgumentList @('--token-file', "`"$token`"", '--data-root', "`"$Root`"") -WindowStyle Hidden | Out-Null
    return 'started'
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

$script:AgentTaskName = 'DropMyInfo 호스트 에이전트'

function Register-DmiHostAgent {
    <# 로그온할 때 에이전트를 지금 사용자 권한으로 창 없이 시작하는 작업을 등록한다(관리자 권한 불필요).
       실행 파일은 데이터 루트 agent\ 폴더로 복사해 쓴다(저장소를 지워도 동작, 업데이트는 다시 등록).
       %LOCALAPPDATA%는 일부 앱의 명령 실행 환경에서 가상화되어 작업 스케줄러가 파일을 못 찾은 적이 있어 쓰지 않는다. #>
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][string]$Repo)
    $src = Join-Path $Repo 'services\host-agent\dist\dmi-host-agent.exe'
    if (-not (Test-Path -LiteralPath $src)) { throw "에이전트 실행 파일이 없습니다: $src" }
    $dir = Join-Path $Root 'agent'
    New-Item -ItemType Directory -Force $dir | Out-Null
    Get-Process -Name 'dmi-host-agent' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    $exe = Join-Path $dir 'dmi-host-agent.exe'
    Copy-Item -LiteralPath $src -Destination $exe -Force
    $token = Join-Path $Root 'config\agent-token'
    $action = New-ScheduledTaskAction -Execute $exe -Argument ("--token-file `"$token`" --data-root `"$Root`"")
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $script:AgentTaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'DropMyInfo: PC 실측값과 원본 열기(127.0.0.1 전용)' -Force | Out-Null
    Start-ScheduledTask -TaskName $script:AgentTaskName
    return $exe
}

function Unregister-DmiHostAgent {
    <# 자동 실행 등록을 지우고 에이전트를 멈춘다. 복사한 실행 파일도 지운다. 자료는 건드리지 않는다. #>
    param([string]$Root)
    Unregister-ScheduledTask -TaskName $script:AgentTaskName -Confirm:$false -ErrorAction SilentlyContinue
    Get-Process -Name 'dmi-host-agent' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    if ($Root) { Remove-Item -LiteralPath (Join-Path $Root 'agent\dmi-host-agent.exe') -Force -ErrorAction SilentlyContinue }
}

Export-ModuleMember -Function Initialize-DmiDataRoot, Read-DmiEnvFile, Write-DmiEnvFile, ConvertTo-DmiComposePath, Start-DmiHostAgent, Register-DmiHostAgent, Unregister-DmiHostAgent
