<#
.SYNOPSIS
  DropMyInfo 내부 데이터 루트 사전 검사를 단독으로 실행한다 (구현설계서 6.2).
.EXAMPLE
  .\scripts\preflight.ps1 -Path D:\DropMyInfoData
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Path,
    [switch]$SkipDocker,
    [switch]$Json
)
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'lib\DmiPreflight.psm1') -Force

$result = Invoke-DmiPreflight -Path $Path -SkipDocker:$SkipDocker
if ($Json) {
    $result | ConvertTo-Json -Depth 5
} else {
    Write-Host "검사 대상: $($result.path)"
    foreach ($c in $result.checks) {
        $mark = switch ($c.status) { 'pass' { '[통과]' } 'warn' { '[주의]' } default { '[차단]' } }
        $color = switch ($c.status) { 'pass' { 'Green' } 'warn' { 'Yellow' } default { 'Red' } }
        Write-Host ("{0} {1}: {2}" -f $mark, $c.label, $c.message) -ForegroundColor $color
    }
    if ($result.ok) { Write-Host '로컬 저장 위치로 사용할 수 있습니다.' -ForegroundColor Green }
    else { Write-Host '이 위치는 사용할 수 없습니다. OneDrive 밖의 로컬 폴더를 선택하세요.' -ForegroundColor Red }
}
if (-not $result.ok) { exit 1 }
