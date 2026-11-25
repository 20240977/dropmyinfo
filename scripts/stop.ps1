<# DropMyInfo 컨테이너를 멈춘다. 데이터 루트의 파일은 그대로 둔다. #>
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
& docker compose -f (Join-Path $repo 'deploy\compose.yaml') --env-file (Join-Path $repo 'deploy\.env') down
