<#
.SYNOPSIS
  DropMyInfo를 시작한다: 사전 검사 → 데이터 루트 준비 → docker compose up → 브라우저 열기 (구현설계서 6.1).
.PARAMETER DataRoot
  내부 데이터 루트. 생략하면 deploy\.env 값을 쓰고, 그것도 없으면 폴더 선택 창을 띄운다.
.PARAMETER ChangeDataRoot
  내부 데이터를 새 로컬 폴더로 옮긴다(LOC-007). 새 경로 사전 검사 → 서비스 정지 → 복사 → 원본 해시·파일 수 확인 →
  .env 전환 → 시작. 지금 위치는 지우지 않고 그대로 남긴다. 새 폴더는 비어 있어야 한다.
.PARAMETER RegisterAgent
  호스트 에이전트를 로그온 시 자동 시작하도록 작업 스케줄러에 등록한다(지금 사용자, 관리자 권한 불필요).
.PARAMETER UnregisterAgent
  자동 시작 등록을 지운다.
.PARAMETER Restore
  데이터 루트의 backups 안 백업 이름(예: 20261126-174810). 서비스를 멈추고 지금 DB 폴더를 postgres.bak-<시각>으로
  옮겨 보존한 뒤, 빈 DB에 백업을 복원하고 빠진 원본을 채운다(구현설계서 18.2). 지금 데이터는 지우지 않는다.
#>
[CmdletBinding()]
param(
    [string]$DataRoot,
    [switch]$NoBrowser,
    [switch]$NoBuild,
    [string]$Restore,
    [string]$ChangeDataRoot,
    [switch]$RegisterAgent,
    [switch]$UnregisterAgent,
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

# 2-1. 데이터 루트 이전: 지금 위치를 기억하고 새 위치를 검사 대상으로 한다
$moveFrom = $null
if ($ChangeDataRoot) {
    if (-not $DataRoot -or -not (Test-Path -LiteralPath (Join-Path $DataRoot 'config\install.json'))) {
        Write-Host '옮길 지금 데이터 루트를 찾지 못했습니다. -DataRoot로 지금 위치를 알려 주세요.' -ForegroundColor Red; exit 1
    }
    $moveFrom = (Resolve-Path -LiteralPath $DataRoot).Path.TrimEnd('\')
    $target = [IO.Path]::GetFullPath($ChangeDataRoot).TrimEnd('\')
    if ($target -ieq $moveFrom -or $target.StartsWith($moveFrom + '\', [StringComparison]::OrdinalIgnoreCase)) {
        Write-Host '새 위치는 지금 위치와 같거나 그 안에 있을 수 없습니다.' -ForegroundColor Red; exit 1
    }
    if ((Test-Path -LiteralPath $target) -and (Get-ChildItem -LiteralPath $target -Force | Select-Object -First 1)) {
        Write-Host "새 위치가 비어 있지 않습니다: $target" -ForegroundColor Red; exit 1
    }
    $DataRoot = $target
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

# 3-1. 이전: 서비스 정지 → 복사 → 확인 (사전 검사를 통과한 새 위치에만)
if ($moveFrom) {
    $ErrorActionPreference = 'Continue'  # PowerShell 5.1: docker·robocopy의 stderr를 오류로 바꾸지 않게
    Write-Host "데이터를 옮깁니다: $moveFrom → $root" -ForegroundColor Cyan
    & docker compose -f $compose --env-file $envFile stop
    New-Item -ItemType Directory -Force $root | Out-Null
    # postgres.bak-* (복원 때 보존한 옛 DB)는 옛 위치에만 남긴다
    & robocopy $moveFrom $root /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /NFL /NDL /NJH /NP /XD 'postgres.bak-*' | Out-Null
    if ($LASTEXITCODE -ge 8) { Write-Host "복사에 실패했습니다(robocopy $LASTEXITCODE). 지금 위치는 그대로입니다." -ForegroundColor Red; exit 1 }
    $count = { param($r) Get-ChildItem -LiteralPath $r -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object { $_.FullName -notmatch '\\postgres\.bak-' } }
    $a = & $count $moveFrom | Measure-Object -Property Length -Sum
    $b = & $count $root | Measure-Object -Property Length -Sum
    if ($a.Count -ne $b.Count -or $a.Sum -ne $b.Sum) {
        Write-Host "복사한 파일 수·크기가 다릅니다($($a.Count)/$($b.Count)개). 지금 위치는 그대로입니다." -ForegroundColor Red; exit 1
    }
    $bad = 0
    Get-ChildItem -LiteralPath (Join-Path $root 'originals') -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^[0-9a-f]{64}$' } | ForEach-Object {
        if ((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower() -ne $_.Name) { $bad++ }
    }
    if ($bad -gt 0) { Write-Host "해시가 맞지 않는 원본이 $bad 개 있습니다. 지금 위치는 그대로입니다." -ForegroundColor Red; exit 1 }
    Write-Host "복사·확인 완료: 파일 $($b.Count)개, 원본 해시 모두 일치. 옛 위치는 지우지 않았습니다: $moveFrom" -ForegroundColor Green
    $ErrorActionPreference = 'Stop'
}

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

# 6. 백업에서 복원 (선택)
$dc = @('compose', '-f', $compose, '--env-file', $envFile)
if ($Restore) {
    if ($Restore -notmatch '^\d{8}-\d{6}(-[a-z0-9-]{1,30})?$' -or -not (Test-Path (Join-Path $root "backups\$Restore\db.dump"))) {
        Write-Host "백업을 찾을 수 없습니다: $root\backups\$Restore" -ForegroundColor Red; exit 1
    }
    Write-Host "백업 $Restore 에서 복원합니다. 지금 데이터는 지우지 않고 옆에 남겨 둡니다." -ForegroundColor Cyan
    # PowerShell 5.1은 Stop 모드에서 docker의 stderr 출력을 오류로 바꾼다. 이 구간은 종료 코드로 판단한다
    $ErrorActionPreference = 'Continue'
    & docker @dc stop web api worker postgres *> $null
    $pg = Join-Path $root 'postgres'
    if (Test-Path $pg) {
        $bak = Join-Path $root ("postgres.bak-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
        Move-Item -LiteralPath $pg -Destination $bak
        Write-Host "기존 DB를 보존했습니다: $bak"
    }
    New-Item -ItemType Directory -Force $pg | Out-Null
    if (-not $NoBuild) {
        & docker @dc build api
        if ($LASTEXITCODE -ne 0) { Write-Host '이미지를 만들지 못했습니다.' -ForegroundColor Red; exit 1 }
    }
    & docker @dc up -d postgres redis
    if ($LASTEXITCODE -ne 0) { Write-Host 'DB를 시작하지 못했습니다.' -ForegroundColor Red; exit 1 }
    $pgReady = $false
    for ($i = 0; $i -lt 60; $i++) {
        # 첫 초기화 중 임시 서버는 소켓만 연다. TCP로 확인해야 실제 기동을 기다린다
        & docker @dc exec -T postgres pg_isready -h 127.0.0.1 -U dropmyinfo -d dropmyinfo *> $null
        if ($LASTEXITCODE -eq 0) { $pgReady = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $pgReady) { Write-Host 'DB가 준비되지 않았습니다.' -ForegroundColor Red; exit 1 }
    & docker @dc run --rm --no-deps api dropmyinfo restore-db $Restore
    if ($LASTEXITCODE -ne 0) { Write-Host '복원에 실패했습니다. 보존한 postgres.bak-* 폴더로 되돌릴 수 있습니다.' -ForegroundColor Red; exit 1 }
    $NoBuild = $true
    $ErrorActionPreference = 'Stop'
}

# 7. compose up
$composeArgs = @('compose', '-f', $compose, '--env-file', $envFile, 'up', '-d')
if (-not $NoBuild) { $composeArgs += '--build' }
& docker @composeArgs
if ($LASTEXITCODE -ne 0) { Write-Host 'docker compose 실행에 실패했습니다.' -ForegroundColor Red; exit 1 }

# 8. 준비 대기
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
# 9. 호스트 에이전트 (PC 실측값). 없거나 멈춰도 앱은 그대로 동작한다
if ($UnregisterAgent) { Unregister-DmiHostAgent -Root $root; Write-Host '에이전트 자동 실행 등록을 지웠습니다.' }
if ($RegisterAgent) {
    $exe = Register-DmiHostAgent -Root $root -Repo $repo
    Write-Host "로그온할 때 에이전트가 자동으로 시작되도록 등록했습니다: $exe" -ForegroundColor Green
    Write-Host '처음 실행할 때 Windows SmartScreen이 경고하면, 직접 빌드한 DropMyInfo 에이전트가 맞는지 확인한 뒤 [추가 정보] → [실행]을 누르세요.'
}
$agent = Start-DmiHostAgent -Root $root -Repo $repo
if ($agent -eq 'missing') { Write-Host 'PC 실측 에이전트가 없습니다(PC 상태 카드는 브라우저 정보만 보입니다).' -ForegroundColor Yellow }
Write-Host 'DropMyInfo가 준비되었습니다: http://127.0.0.1:17831' -ForegroundColor Green
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:17831' }
