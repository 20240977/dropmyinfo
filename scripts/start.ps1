<#
.SYNOPSIS
  DropMyInfo를 시작한다: 사전 검사 → 데이터 루트 준비 → docker compose up → 브라우저 열기 (구현설계서 6.1).
.PARAMETER DataRoot
  내부 데이터 루트. 생략하면 deploy\.env 값을 쓰고, 그것도 없으면 폴더 선택 창을 띄운다.
#>
[CmdletBinding()]
param(
    [string]$DataRoot,
    [switch]$NoBrowser,
    [switch]$NoBuild,
    [int]$HealthTimeoutSec = 300
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Import-Module (Join-Path $PSScriptRoot 'lib\DmiPreflight.psm1') -Force
Import-Module (Join-Path $PSScriptRoot 'lib\DmiInstall.psm1') -Force
$envFile = Join-Path $repo 'deploy\.env'
$compose = Join-Path $repo 'deploy\compose.yaml'

# 1. Docker Desktop
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Docker Desktop이 실행 중이 아닙니다. Docker Desktop을 켠 뒤 다시 실행하세요.' -ForegroundColor Red
    exit 1
}

# 2. 데이터 루트 결정
$envValues = Read-DmiEnvFile -File $envFile
if (-not $DataRoot -and $envValues.Contains('DMI_DATA_ROOT')) { $DataRoot = $envValues['DMI_DATA_ROOT'] -replace '/', '\' }
if (-not $DataRoot) {
    Add-Type -AssemblyName System.Windows.Forms
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = 'DropMyInfo 내부 데이터를 저장할 로컬 폴더를 선택하세요 (OneDrive 폴더는 사용할 수 없습니다).'
    $dlg.ShowNewFolderButton = $true
    $dlg.SelectedPath = if (Test-Path 'D:\') { 'D:\' } else { 'C:\' }
    if ($dlg.ShowDialog() -ne 'OK') { Write-Host '취소했습니다.'; exit 1 }
    $DataRoot = Join-Path $dlg.SelectedPath 'DropMyInfoData'
}

# 3. 사전 검사
$pre = Invoke-DmiPreflight -Path $DataRoot
foreach ($c in $pre.checks) {
    $color = switch ($c.status) { 'pass' { 'Green' } 'warn' { 'Yellow' } default { 'Red' } }
    Write-Host ("- {0}: {1}" -f $c.label, $c.message) -ForegroundColor $color
}
if (-not $pre.ok) {
    Write-Host 'DropMyInfo를 시작하지 않았습니다. OneDrive 밖의 로컬 폴더로 다시 실행하세요.' -ForegroundColor Red
    exit 1
}
$root = $pre.real_path

# 4. 데이터 루트 준비
$install = Initialize-DmiDataRoot -Root $root
$preJson = [ordered]@{ checked_at = (Get-Date).ToUniversalTime().ToString('o'); path = $root; ok = $pre.ok; checks = $pre.checks }
[IO.File]::WriteAllText((Join-Path $root 'config\preflight.json'), ($preJson | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))

# 5. .env 작성
$envValues['DMI_DATA_ROOT'] = ConvertTo-DmiComposePath $root
if (-not $envValues.Contains('DMI_VERSION')) { $envValues['DMI_VERSION'] = 'dev' }
Write-DmiEnvFile -File $envFile -Values $envValues
Write-Host "데이터 루트: $root (설치 ID $($install.installation_id))"
if (-not (Test-Path (Join-Path $root 'models\multilingual-e5-base\manifest.json'))) {
    # 의미 검색 모델이 없어도 앱과 키워드 검색은 동작한다. 모델은 한 번만 받으면 된다 (약 1.1GB).
    Write-Host '의미 검색 모델이 없습니다. 키워드·파일명 검색만 동작합니다. 모델 받기:' -ForegroundColor Yellow
    Write-Host "  uv run --no-project --with huggingface_hub==0.26.5 python scripts\fetch_models.py `"$root`"" -ForegroundColor Yellow
}

# 6. compose up
$composeArgs = @('compose', '-f', $compose, '--env-file', $envFile, 'up', '-d')
if (-not $NoBuild) { $composeArgs += '--build' }
& docker @composeArgs
if ($LASTEXITCODE -ne 0) { Write-Host 'docker compose 실행에 실패했습니다.' -ForegroundColor Red; exit 1 }

# 7. 준비 대기
$deadline = (Get-Date).AddSeconds($HealthTimeoutSec)
$ready = $false
while ((Get-Date) -lt $deadline) {
    try {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:17831/api/v1/system/health' -TimeoutSec 3
        if ($h.status -in 'ready', 'gate') { $ready = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ready) { Write-Host '서비스가 제시간에 준비되지 않았습니다. docker compose logs 로 확인하세요.' -ForegroundColor Red; exit 1 }
Write-Host 'DropMyInfo가 준비되었습니다: http://127.0.0.1:17831' -ForegroundColor Green
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:17831' }
