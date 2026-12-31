param([switch]$Download,[switch]$VerifyOnly)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$base = 'https://github.com/sanctz-git/firefly-drawing-panel/releases/download/v1.3.0'
$root = $PSScriptRoot
$drive = [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($root))
if ($drive.Name -eq 'C:\' -or $drive.DriveType -notin ('Fixed','Removable')) { throw '请把安装文件放在非 C 盘的本地数据盘。' }
if ($root.Length -gt 76) { throw '解包路径太长，请移至较短的目录（支持中文与空格，最多 76 个字符）。' }
$env:TEMP = $root
$env:TMP = $root
$dest = Join-Path $root 'FireflyPortable'
if (!$VerifyOnly -and (Test-Path -LiteralPath $dest)) { throw "目标已存在，拒绝覆盖。请改用新目录 $dest" }

function Get-PortableDigest($path) {
    $alg = [Security.Cryptography.SHA256Cng]::new()
    $stream = [IO.File]::OpenRead($path)
    try { [BitConverter]::ToString($alg.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose(); $alg.Dispose() }
}

function Get-VerifiedPart($name,$bytes,$sha) {
    if ($name -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_.-]+$' -or $bytes -ge 2GB -or $bytes -lt 1) { throw "清单无效 $name" }
    $file = Join-Path $root $name
    $tmp = "$file.download"
    foreach ($item in @($file,$tmp)) {
        if ((Test-Path -LiteralPath $item) -and ((Get-Item -LiteralPath $item -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "不允许链接 $item"
        }
    }
    if (!(Test-Path -LiteralPath $file)) {
        if (!$Download) { throw "缺少 $name 。联网补齐请使用 Download.cmd。" }
        $n = if (Test-Path -LiteralPath $tmp) { (Get-Item -LiteralPath $tmp).Length } else { 0 }
        if ($n -lt $bytes) {
            & "$env:SystemRoot\System32\curl.exe" -q --proto '=https' --proto-redir '=https' -fL --retry 3 --connect-timeout 30 -C - -o $tmp "$base/$name"
            if ($LASTEXITCODE -ne 0) { throw "下载中断。保留进度，重试 Download.cmd 即可续传 $name" }
        }
        $check = $tmp
    } else { $check = $file }
    Write-Host "SHA-256  $name"
    if ((Get-Item -LiteralPath $check).Length -ne $bytes -or (Get-PortableDigest $check) -ne $sha) {
        throw "损坏或大小不符，已停止。请移走 $check 后重新下载。"
    }
    if ($check -eq $tmp) { [IO.File]::Move($tmp,$file) }
}

Get-VerifiedPart 'Portable.json' @SIZE@ '@DIGEST@'
$manifest = Get-Content -LiteralPath (Join-Path $root 'Portable.json') -Encoding UTF8 -Raw | ConvertFrom-Json
$needed = if ($VerifyOnly) { [long]0 } else { [long]$manifest.installed + 4GB }
foreach ($p in $manifest.parts) {
    $path = Join-Path $root $p.name
    if ($Download -and !(Test-Path -LiteralPath $path)) {
        $needed += $p.bytes
        if (Test-Path -LiteralPath "$path.download") { $needed -= [Math]::Min([long]$p.bytes,[long](Get-Item -LiteralPath "$path.download").Length) }
    }
}
Write-Host ('数据盘剩余 {0:N2} GiB，本次至少需要 {1:N2} GiB（含启动余量）。' -f ($drive.AvailableFreeSpace/1GB),($needed/1GB))
if ($drive.AvailableFreeSpace -lt $needed -or $drive.DriveFormat -eq 'FAT32') { throw '空间不足或不支持大文件，请使用 NTFS 或 exFAT。' }
foreach ($p in $manifest.parts) { Get-VerifiedPart $p.name $p.bytes $p.sha256 }
if ($VerifyOnly) { Write-Host '分卷全部通过。'; exit 0 }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$stage = Join-Path $root ('tmp-' + [guid]::NewGuid().ToString('N').Substring(0,10))
New-Item -ItemType Directory -Path $stage | Out-Null
Write-Host "正在解包到 $stage 。中断后可移走此临时目录。"
foreach ($p in $manifest.parts) {
    if (!$p.target) {
        [IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $root $p.name),$stage)
    }
}
foreach ($group in ($manifest.parts | Where-Object target | Group-Object target)) {
    if ($group.Name -cnotmatch '^ComfyUI/models/(checkpoints|background_removal)/[a-zA-Z0-9_.-]+\.safetensors$') { throw '模型路径无效。' }
    $path = Join-Path $stage $group.Name
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path)) | Out-Null
    $out = [IO.File]::Open($path,'CreateNew','Write','None')
    try {
        foreach ($p in $group.Group) {
            $src = [IO.File]::OpenRead((Join-Path $root $p.name))
            try { $src.CopyTo($out,4194304) } finally { $src.Dispose() }
        }
    } finally { $out.Dispose() }
}
Write-Host '正在逐文件核对内容、模型与许可…'
& (Join-Path $stage 'python_embeded\python.exe') -I -B -X utf8 (Join-Path $stage 'verify.py') --fresh
if ($LASTEXITCODE -ne 0) { throw '文件核对失败，未启用此目录。' }
[IO.Directory]::Move($stage,$dest)
Write-Host "安装完成。双击 $dest\Start_Portable.cmd 启动。"
