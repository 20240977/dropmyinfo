<#
.SYNOPSIS
  DropMyInfo 전체 품질 검사를 한 번에 실행한다 (Phase 1).
.DESCRIPTION
  파이썬: ruff, ruff format, mypy, import-linter, pytest
  웹: tsc, eslint, vitest
  PowerShell: Pester (scripts/tests)
  하나라도 실패하면 종료 코드 1.
#>
[CmdletBinding()]
param([switch]$SkipWeb, [switch]$SkipPython, [switch]$SkipPester)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$failed = New-Object System.Collections.Generic.List[string]

function Invoke-Step([string]$Name, [string]$Dir, [scriptblock]$Body) {
    Write-Host "▶ $Name" -ForegroundColor Cyan
    Push-Location $Dir
    try {
        & $Body
        if ($LASTEXITCODE -ne 0) { $failed.Add($Name) }
    } catch {
        Write-Host $_ -ForegroundColor Red
        $failed.Add($Name)
    } finally { Pop-Location }
}

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = Join-Path $env:APPDATA 'Python\Python311\Scripts\uv.exe' }

if (-not $SkipPython) {
    $py = Join-Path $root 'services\py'
    Invoke-Step 'ruff check' $py { & $uv run ruff check . }
    Invoke-Step 'ruff format' $py { & $uv run ruff format --check . }
    Invoke-Step 'mypy' $py { & $uv run mypy }
    Invoke-Step 'import-linter' $py { & $uv run lint-imports }
    Invoke-Step 'pytest' $py { & $uv run pytest -q }
}
if (-not $SkipWeb) {
    $web = Join-Path $root 'apps\web'
    Invoke-Step 'tsc' $web { npm run --silent typecheck }
    Invoke-Step 'eslint' $web { npm run --silent lint }
    Invoke-Step 'vitest' $web { npm run --silent test }
}
if (-not $SkipPester) {
    $tests = Join-Path $root 'scripts\tests'
    if (Test-Path $tests) {
        Invoke-Step 'pester' $tests {
            $r = Invoke-Pester -Path . -PassThru -Output Minimal
            $global:LASTEXITCODE = [int]($r.FailedCount -gt 0)
        }
    }
}

if ($failed.Count) {
    Write-Host "실패: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host '모든 검사 통과' -ForegroundColor Green
