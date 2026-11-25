#Requires -Version 5.1
<#
  DropMyInfo 내부 데이터 루트 사전 검사 모듈 (구현설계서 6.2, LOC-001~003).

  이 검사는 DropMyInfo가 직접 관리하는 내부 데이터 루트와 내부 백업 경로에만 적용한다.
  사용자가 고른 원본·내보내기·정리 결과 폴더(OneDrive·바탕화면 포함)에는 적용하지 않는다(LOC-009).

  테스트를 위해 OneDrive 정보·Known Folder 정보·여유 공간·Docker 탐침을 매개변수로 주입할 수 있다.
#>

Set-StrictMode -Version Latest

$script:MinFreeBytes = 20GB
$script:RecommendedFreeBytes = 100GB
$script:CloudAttributeMask = 0x00400000 -bor 0x00040000 -bor 0x00001000  # RecallOnDataAccess | RecallOnOpen | Offline

function ConvertTo-DmiNormalizedPath {
    <# 비교용 정규화: 전체 경로, 구분자 통일, 끝 구분자 제거 #>
    param([Parameter(Mandatory)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path.Trim())
    $full = $full -replace '/', '\'
    if ($full.Length -gt 3) { $full = $full.TrimEnd('\') }
    return $full
}

function Test-DmiPathUnder {
    <# Path가 Root와 같거나 그 아래인지 대소문자 무시로 판정한다. 'C:\OneDrive2'는 'C:\OneDrive' 아래가 아니다. #>
    param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Root)
    $p = ConvertTo-DmiNormalizedPath $Path
    $r = ConvertTo-DmiNormalizedPath $Root
    if ($p.Equals($r, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    $prefix = if ($r.EndsWith('\')) { $r } else { "$r\" }
    return $p.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
}

function Resolve-DmiRealPath {
    <#
      junction·symlink를 상위 폴더부터 차례로 따라가 실제 경로를 계산한다.
      존재하지 않는 하위 경로는 그대로 이어 붙인다(새로 만들 데이터 루트).
    #>
    param([Parameter(Mandatory)][string]$Path, [int]$MaxHops = 32)
    $current = ConvertTo-DmiNormalizedPath $Path
    for ($hop = 0; $hop -lt $MaxHops; $hop++) {
        $changed = $false
        $parts = $current.Split('\')
        $acc = $parts[0] + '\'
        for ($i = 1; $i -lt $parts.Length; $i++) {
            if ($parts[$i] -eq '') { continue }
            $candidate = Join-Path $acc $parts[$i]
            $item = Get-Item -LiteralPath $candidate -Force -ErrorAction SilentlyContinue
            if (-not $item) {
                $rest = ($parts[$i..($parts.Length - 1)] -join '\')
                return ConvertTo-DmiNormalizedPath (Join-Path $acc $rest)
            }
            $isReparse = ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
            $target = $null
            if ($isReparse -and $item.PSObject.Properties['Target'] -and $item.Target) {
                $target = @($item.Target)[0]
            }
            if ($target) {
                if (-not [System.IO.Path]::IsPathRooted($target)) { $target = Join-Path (Split-Path $candidate) $target }
                $rest = if ($i -lt $parts.Length - 1) { ($parts[($i + 1)..($parts.Length - 1)] -join '\') } else { '' }
                $current = ConvertTo-DmiNormalizedPath ($(if ($rest) { Join-Path $target $rest } else { $target }))
                $changed = $true
                break
            }
            $acc = $candidate
        }
        if (-not $changed) { return $current }
    }
    throw "링크가 너무 많이 중첩되어 실제 경로를 확인할 수 없습니다: $Path"
}

function Get-DmiOneDriveRoots {
    <# 환경 변수와 OneDrive 계정 레지스트리에서 OneDrive 루트 목록을 모은다. #>
    $roots = New-Object System.Collections.Generic.List[string]
    foreach ($name in 'OneDrive', 'OneDriveConsumer', 'OneDriveCommercial') {
        $v = [Environment]::GetEnvironmentVariable($name)
        if ($v) { $roots.Add($v) }
    }
    $accounts = 'HKCU:\Software\Microsoft\OneDrive\Accounts'
    if (Test-Path $accounts) {
        foreach ($key in Get-ChildItem $accounts -ErrorAction SilentlyContinue) {
            $props = Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction SilentlyContinue
            if ($props -and $props.PSObject.Properties['UserFolder'] -and $props.UserFolder) { $roots.Add($props.UserFolder) }
        }
    }
    return @($roots | Where-Object { $_ } | Select-Object -Unique)
}

function Get-DmiKnownFolders {
    <#
      Known Folder의 기본 위치와 현재(리디렉션된) 위치를 돌려준다.
      예: Desktop 기본 = %USERPROFILE%\Desktop, 현재 = %USERPROFILE%\OneDrive\Desktop
    #>
    $map = @{ Desktop = 'Desktop'; Personal = 'Documents'; 'My Pictures' = 'Pictures'; 'My Video' = 'Videos'; 'My Music' = 'Music' }
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders'
    $props = Get-ItemProperty -LiteralPath $key -ErrorAction SilentlyContinue
    $result = @()
    foreach ($name in $map.Keys) {
        $raw = if ($props -and $props.PSObject.Properties[$name]) { $props.$name } else { $null }
        if (-not $raw) { continue }
        $result += [pscustomobject]@{
            Name     = $name
            Default  = Join-Path $env:USERPROFILE $map[$name]
            Current  = [Environment]::ExpandEnvironmentVariables($raw)
        }
    }
    return $result
}

function New-DmiCheck {
    param([string]$Id, [string]$Label, [ValidateSet('pass', 'warn', 'block')][string]$Status, [string]$Message)
    [pscustomobject]@{ id = $Id; label = $Label; status = $Status; message = $Message }
}

function Test-DmiOneDrive {
    <# 내부 데이터 루트의 OneDrive 여부. 경로 문자열·실제 경로·Known Folder 리디렉션을 함께 본다(LOC-002). #>
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$RealPath,
        [string[]]$OneDriveRoots = @(),
        [object[]]$KnownFolders = @()
    )
    foreach ($root in $OneDriveRoots) {
        $rootReal = try { Resolve-DmiRealPath $root } catch { $root }
        foreach ($candidate in @($Path, $RealPath)) {
            if ((Test-DmiPathUnder $candidate $root) -or (Test-DmiPathUnder $candidate $rootReal)) {
                return New-DmiCheck 'onedrive' 'OneDrive 여부' 'block' "OneDrive 폴더($root) 안에 있어 DropMyInfo 내부 저장 위치로 쓸 수 없습니다."
            }
        }
    }
    foreach ($kf in $KnownFolders) {
        $redirectedToOneDrive = $false
        foreach ($root in $OneDriveRoots) { if (Test-DmiPathUnder $kf.Current $root) { $redirectedToOneDrive = $true } }
        if (-not $redirectedToOneDrive) { continue }
        foreach ($candidate in @($Path, $RealPath)) {
            if ((Test-DmiPathUnder $candidate $kf.Default) -or (Test-DmiPathUnder $candidate $kf.Current)) {
                return New-DmiCheck 'onedrive' 'OneDrive 여부' 'block' "$($kf.Name) 폴더가 OneDrive로 리디렉션되어 있어 이 위치를 쓸 수 없습니다."
            }
        }
    }
    return New-DmiCheck 'onedrive' 'OneDrive 여부' 'pass' 'OneDrive 밖의 로컬 경로입니다.'
}

function Test-DmiCloudAttributes {
    <# 선택 폴더와 존재하는 상위 폴더에 클라우드 파일 속성이 있는지 본다. #>
    param([Parameter(Mandatory)][string]$RealPath)
    $p = $RealPath
    while ($p) {
        $item = Get-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
        if ($item -and (([int]$item.Attributes) -band $script:CloudAttributeMask)) {
            return New-DmiCheck 'cloud' '클라우드 동기화 속성' 'block' "클라우드 동기화 폴더($p)입니다."
        }
        $parent = Split-Path -Parent $p
        if (-not $parent -or $parent -eq $p) { break }
        $p = $parent
    }
    return New-DmiCheck 'cloud' '클라우드 동기화 속성' 'pass' '클라우드 동기화 속성이 없습니다.'
}

function Test-DmiWritable {
    param([Parameter(Mandatory)][string]$RealPath)
    try {
        New-Item -ItemType Directory -Force -Path $RealPath -ErrorAction Stop | Out-Null
        $probe = Join-Path $RealPath (".dmi-write-probe-" + [guid]::NewGuid().ToString('N'))
        $fs = [System.IO.File]::Open($probe, 'CreateNew', 'Write')
        try { $fs.Write([byte[]](1, 2, 3), 0, 3); $fs.Flush($true) } finally { $fs.Dispose() }
        Remove-Item -LiteralPath $probe -Force
        return New-DmiCheck 'writable' '쓰기 권한' 'pass' '쓰기 권한이 있습니다.'
    } catch {
        return New-DmiCheck 'writable' '쓰기 권한' 'block' "이 폴더에 쓸 수 없습니다. 다른 폴더를 선택하세요. ($($_.Exception.Message))"
    }
}

function Get-DmiFreeBytes {
    param([Parameter(Mandatory)][string]$RealPath)
    $drive = [System.IO.Path]::GetPathRoot($RealPath)
    return ([System.IO.DriveInfo]::new($drive)).AvailableFreeSpace
}

function Test-DmiFreeSpace {
    param([Parameter(Mandatory)][long]$FreeBytes)
    $gb = [math]::Round($FreeBytes / 1GB, 1)
    if ($FreeBytes -lt $script:MinFreeBytes) {
        return New-DmiCheck 'space' '남은 용량' 'block' "남은 공간이 ${gb}GB입니다. 최소 20GB가 필요합니다."
    }
    if ($FreeBytes -lt $script:RecommendedFreeBytes) {
        return New-DmiCheck 'space' '남은 용량' 'warn' "남은 공간 ${gb}GB. 100GB 이상을 권장합니다."
    }
    return New-DmiCheck 'space' '남은 용량' 'pass' "남은 공간 ${gb}GB"
}

function Test-DmiDockerShare {
    <# Docker Desktop이 이 경로를 컨테이너에 연결할 수 있는지 마커 파일로 확인한다. #>
    param([Parameter(Mandatory)][string]$RealPath, [scriptblock]$Probe)
    $marker = ".dmi-docker-probe-" + [guid]::NewGuid().ToString('N')
    $markerPath = Join-Path $RealPath $marker
    try {
        Set-Content -LiteralPath $markerPath -Value 'ok' -Encoding ascii
        $ok = if ($Probe) { & $Probe $RealPath $marker } else {
            # docker의 stderr 안내(이미지 내려받기 등)를 오류로 취급하지 않도록 cmd를 거쳐 실행한다
            $out = & cmd /c "docker run --rm -v `"${RealPath}:/probe:ro`" alpine:3.20 cat /probe/$marker 2>nul"
            ($LASTEXITCODE -eq 0) -and ("$out".Trim() -eq 'ok')
        }
        if ($ok) { return New-DmiCheck 'docker' 'Docker 공유 상태' 'pass' 'Docker 컨테이너에서 이 폴더를 사용할 수 있습니다.' }
        return New-DmiCheck 'docker' 'Docker 공유 상태' 'block' 'Docker Desktop이 이 폴더에 접근하지 못합니다. Docker Desktop 실행 여부와 파일 공유 설정을 확인하세요.'
    } finally {
        Remove-Item -LiteralPath $markerPath -Force -ErrorAction SilentlyContinue
    }
}

function Get-DmiBitLockerNote {
    <# 정보 제공용(NFR-SEC-010). 관리자 권한이 없으면 '확인 불가'. 시작을 막지 않는다. #>
    param([Parameter(Mandatory)][string]$RealPath)
    $drive = ([System.IO.Path]::GetPathRoot($RealPath)).TrimEnd('\')
    try {
        $v = Get-BitLockerVolume -MountPoint $drive -ErrorAction Stop
        if ($v.ProtectionStatus -eq 'On') { return New-DmiCheck 'bitlocker' 'BitLocker' 'pass' "$drive 드라이브가 BitLocker로 보호됩니다." }
        return New-DmiCheck 'bitlocker' 'BitLocker' 'warn' "$drive 드라이브에 BitLocker가 켜져 있지 않습니다. 개인 자료 보호를 위해 사용을 권장합니다."
    } catch {
        return New-DmiCheck 'bitlocker' 'BitLocker' 'warn' 'BitLocker 상태를 확인할 수 없습니다(관리자 권한 필요). 개인 자료 보호를 위해 사용을 권장합니다.'
    }
}

function Get-DmiExistingInstall {
    param([Parameter(Mandatory)][string]$RealPath)
    $file = Join-Path $RealPath 'config\install.json'
    if (-not (Test-Path -LiteralPath $file)) { return $null }
    return Get-Content -LiteralPath $file -Raw -Encoding utf8 | ConvertFrom-Json
}

function Invoke-DmiPreflight {
    <#
    .SYNOPSIS
      내부 데이터 루트 후보를 검사하고 결과 객체를 돌려준다.
    .OUTPUTS
      @{ path; real_path; ok; checks = @(...); existing_installation_id }
    #>
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$Path,
        [string[]]$OneDriveRoots,
        [object[]]$KnownFolders,
        [Nullable[long]]$FreeBytes,
        [scriptblock]$DockerProbe,
        [switch]$SkipDocker,
        [switch]$SkipBitLocker
    )
    $checks = New-Object System.Collections.Generic.List[object]
    $trimmed = $Path.Trim()

    if ($trimmed.StartsWith('\\')) {
        $checks.Add((New-DmiCheck 'absolute' '절대 경로' 'block' '네트워크 경로(UNC)는 사용할 수 없습니다. 이 PC의 로컬 드라이브를 선택하세요.'))
        return [pscustomobject]@{ path = $Path; real_path = $null; ok = $false; checks = $checks.ToArray(); existing_installation_id = $null }
    }
    if (-not ($trimmed -match '^[A-Za-z]:\\')) {
        $checks.Add((New-DmiCheck 'absolute' '절대 경로' 'block' '드라이브 문자로 시작하는 절대 경로가 필요합니다. 예: D:\DropMyInfoData'))
        return [pscustomobject]@{ path = $Path; real_path = $null; ok = $false; checks = $checks.ToArray(); existing_installation_id = $null }
    }
    $checks.Add((New-DmiCheck 'absolute' '절대 경로' 'pass' (ConvertTo-DmiNormalizedPath $trimmed)))

    try { $real = Resolve-DmiRealPath $trimmed } catch {
        $checks.Add((New-DmiCheck 'realpath' '실제 경로' 'block' $_.Exception.Message))
        return [pscustomobject]@{ path = $Path; real_path = $null; ok = $false; checks = $checks.ToArray(); existing_installation_id = $null }
    }
    $checks.Add((New-DmiCheck 'realpath' '실제 경로' 'pass' $real))

    if ($null -eq $OneDriveRoots) { $OneDriveRoots = Get-DmiOneDriveRoots }
    if ($null -eq $KnownFolders) { $KnownFolders = Get-DmiKnownFolders }
    $checks.Add((Test-DmiOneDrive -Path $trimmed -RealPath $real -OneDriveRoots $OneDriveRoots -KnownFolders $KnownFolders))
    $checks.Add((Test-DmiCloudAttributes -RealPath $real))

    $blocked = @($checks | Where-Object status -eq 'block').Count -gt 0
    if (-not $blocked) {
        $writable = Test-DmiWritable -RealPath $real
        $checks.Add($writable)
        if ($null -eq $FreeBytes) { $FreeBytes = Get-DmiFreeBytes -RealPath $real }
        $checks.Add((Test-DmiFreeSpace -FreeBytes $FreeBytes))
        if (-not $SkipDocker -and $writable.status -eq 'pass') { $checks.Add((Test-DmiDockerShare -RealPath $real -Probe $DockerProbe)) }
        if (-not $SkipBitLocker) { $checks.Add((Get-DmiBitLockerNote -RealPath $real)) }
    }

    $existing = $null
    if (-not $blocked) { $existing = Get-DmiExistingInstall -RealPath $real }
    $ok = @($checks | Where-Object status -eq 'block').Count -eq 0
    return [pscustomobject]@{
        path = $Path
        real_path = $real
        ok = $ok
        checks = $checks.ToArray()
        existing_installation_id = if ($existing) { $existing.installation_id } else { $null }
    }
}

Export-ModuleMember -Function ConvertTo-DmiNormalizedPath, Test-DmiPathUnder, Resolve-DmiRealPath, Get-DmiOneDriveRoots,
    Get-DmiKnownFolders, Test-DmiOneDrive, Test-DmiCloudAttributes, Test-DmiWritable, Test-DmiFreeSpace, Test-DmiDockerShare,
    Get-DmiBitLockerNote, Get-DmiExistingInstall, Invoke-DmiPreflight
