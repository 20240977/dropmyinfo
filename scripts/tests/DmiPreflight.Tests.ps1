#Requires -Modules @{ ModuleName = 'Pester'; ModuleVersion = '5.5' }
# 내부 데이터 루트 사전 검사 테스트 (구현계획서 Phase 2, LOC-001~003, AC-08 앞부분)

BeforeAll {
    Import-Module (Join-Path $PSScriptRoot '..\lib\DmiPreflight.psm1') -Force
    $script:Base = (New-Item -ItemType Directory -Force -Path (Join-Path ([IO.Path]::GetTempPath()) ("dmi-pf-" + [guid]::NewGuid().ToString('N')))).FullName
    $script:OneDrive = Join-Path $script:Base 'OneDrive'
    New-Item -ItemType Directory -Force -Path (Join-Path $script:OneDrive 'Desktop') | Out-Null
    $script:Local = Join-Path $script:Base 'Local'
    New-Item -ItemType Directory -Force -Path $script:Local | Out-Null
    $script:Common = @{ OneDriveRoots = @($script:OneDrive); KnownFolders = @(); FreeBytes = 500GB; SkipDocker = $true; SkipBitLocker = $true }
}

AfterAll {
    Get-ChildItem $script:Base -Recurse -Force -Attributes ReparsePoint -ErrorAction SilentlyContinue |
        ForEach-Object { cmd /c rmdir "$($_.FullName)" | Out-Null }
    Remove-Item -LiteralPath $script:Base -Recurse -Force -ErrorAction SilentlyContinue
}

Describe 'Test-DmiPathUnder' {
    It '같은 경로와 하위 경로를 대소문자 무시로 판정한다' {
        Test-DmiPathUnder 'C:\Users\Ming\OneDrive\a' 'c:\users\ming\onedrive' | Should -BeTrue
        Test-DmiPathUnder 'C:\Users\Ming\OneDrive' 'C:\Users\Ming\OneDrive\' | Should -BeTrue
    }
    It '이름 앞부분만 같은 형제 폴더는 하위로 보지 않는다' {
        Test-DmiPathUnder 'C:\Users\Ming\OneDrive2\a' 'C:\Users\Ming\OneDrive' | Should -BeFalse
    }
}

Describe 'Invoke-DmiPreflight 경로 형식' {
    It '상대 경로를 차단한다' {
        $r = Invoke-DmiPreflight -Path 'data\dmi' @Common
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'absolute').status | Should -Be 'block'
    }
    It 'UNC 경로를 차단한다' {
        $r = Invoke-DmiPreflight -Path '\\server\share\dmi' @Common
        $r.ok | Should -BeFalse
    }
    It '로컬 경로는 통과하고 폴더를 만든다' {
        $target = Join-Path $script:Local 'DropMyInfoData'
        $r = Invoke-DmiPreflight -Path $target @Common
        $r.ok | Should -BeTrue
        Test-Path $target | Should -BeTrue
    }
}

Describe 'Invoke-DmiPreflight OneDrive 차단' {
    It 'OneDrive 하위 경로를 차단한다' {
        $r = Invoke-DmiPreflight -Path (Join-Path $script:OneDrive 'DropMyInfoData') @Common
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'onedrive').status | Should -Be 'block'
    }
    It '대소문자를 바꾼 OneDrive 경로도 차단한다' {
        $r = Invoke-DmiPreflight -Path ((Join-Path $script:OneDrive 'Data').ToUpperInvariant()) @Common
        $r.ok | Should -BeFalse
    }
    It 'OneDrive로 향하는 junction 경유 경로를 차단한다' {
        $link = Join-Path $script:Local 'looks-local'
        New-Item -ItemType Junction -Path $link -Target $script:OneDrive | Out-Null
        $r = Invoke-DmiPreflight -Path (Join-Path $link 'DropMyInfoData') @Common
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'realpath').message | Should -BeLike "*OneDrive*"
    }
    It 'OneDrive로 리디렉션된 Known Folder의 기본 위치를 차단한다' {
        $kf = [pscustomobject]@{ Name = 'Desktop'; Default = (Join-Path $script:Local 'Desktop'); Current = (Join-Path $script:OneDrive 'Desktop') }
        $args2 = $Common.Clone(); $args2.KnownFolders = @($kf)
        $r = Invoke-DmiPreflight -Path (Join-Path $script:Local 'Desktop\DropMyInfoData') @args2
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'onedrive').message | Should -BeLike '*리디렉션*'
    }
    It '리디렉션되지 않은 Known Folder는 허용한다' {
        $kf = [pscustomobject]@{ Name = 'Personal'; Default = (Join-Path $script:Local 'Documents'); Current = (Join-Path $script:Local 'Documents') }
        $args2 = $Common.Clone(); $args2.KnownFolders = @($kf)
        $r = Invoke-DmiPreflight -Path (Join-Path $script:Local 'Documents\DropMyInfoData') @args2
        $r.ok | Should -BeTrue
    }
}

Describe 'Invoke-DmiPreflight 공간·Docker·기존 설치' {
    It '여유 공간 20GB 미만은 차단한다' {
        $args2 = $Common.Clone(); $args2.FreeBytes = 10GB
        $r = Invoke-DmiPreflight -Path (Join-Path $script:Local 'small') @args2
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'space').status | Should -Be 'block'
    }
    It '여유 공간 100GB 미만은 경고만 한다' {
        $args2 = $Common.Clone(); $args2.FreeBytes = 50GB
        $r = Invoke-DmiPreflight -Path (Join-Path $script:Local 'medium') @args2
        $r.ok | Should -BeTrue
        ($r.checks | Where-Object id -eq 'space').status | Should -Be 'warn'
    }
    It 'Docker 탐침이 실패하면 차단한다' {
        $args2 = $Common.Clone(); $args2.Remove('SkipDocker'); $args2.DockerProbe = { param($p, $m) $false }
        $r = Invoke-DmiPreflight -Path (Join-Path $script:Local 'docker-fail') @args2
        $r.ok | Should -BeFalse
        ($r.checks | Where-Object id -eq 'docker').status | Should -Be 'block'
    }
    It 'Docker 탐침이 성공하면 통과하고 마커 파일을 남기지 않는다' {
        $dir = Join-Path $script:Local 'docker-ok'
        $args2 = $Common.Clone(); $args2.Remove('SkipDocker'); $args2.DockerProbe = { param($p, $m) Test-Path (Join-Path $p $m) }
        $r = Invoke-DmiPreflight -Path $dir @args2
        $r.ok | Should -BeTrue
        @(Get-ChildItem $dir -Force -Filter '.dmi-docker-probe-*').Count | Should -Be 0
    }
    It '기존 install.json이 있으면 설치 ID를 돌려준다' {
        $dir = Join-Path $script:Local 'existing'
        New-Item -ItemType Directory -Force -Path (Join-Path $dir 'config') | Out-Null
        '{"installation_id":"abc-123","created_at":"2026-11-25T00:00:00Z","schema_version":0}' |
            Set-Content -LiteralPath (Join-Path $dir 'config\install.json') -Encoding utf8
        (Invoke-DmiPreflight -Path $dir @Common).existing_installation_id | Should -Be 'abc-123'
    }
}
