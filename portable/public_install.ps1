param([switch]$VerifyOnly)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
trap { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
$root = $PSScriptRoot
$manifestHash = '@DIGEST@'
$release = 'https://github.com/sanctz-git/firefly-drawing-panel/releases/download/v1.3.0'
$system = Join-Path $env:SystemRoot 'System32'
$cache = Join-Path $root '.public-cache-1.3.0'
$dest = Join-Path $root 'FireflyPublic'

function Assert-LocalEntry([string]$path) {
    if ([IO.File]::Exists($path) -or [IO.Directory]::Exists($path)) {
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { throw "拒绝链接或联接点 $path" }
    }
}
function Get-Digest([string]$path) {
    $stream = [IO.File]::OpenRead($path)
    $alg = [Security.Cryptography.SHA256Cng]::new()
    try { [BitConverter]::ToString($alg.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose(); $alg.Dispose() }
}
function Test-FilePin($file, $pin) {
    Assert-LocalEntry $file
    return ([IO.File]::Exists($file) -and [IO.FileInfo]::new($file).Length -eq $pin.bytes -and
            (Get-Digest $file) -eq $pin.sha256)
}
function Move-Damaged([string]$path) {
    $other = $path + '.bad-' + [Guid]::NewGuid().ToString('N').Substring(0,8)
    [IO.File]::Move($path, $other)
    Write-Host "损坏文件已隔离 $other"
}
function Receive-PinnedFile($pin, [string]$folder, [string]$url) {
    if ($pin.name -cnotmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]+$' -or $pin.bytes -lt 1 -or $pin.bytes -ge 2GB) {
        throw '文件名或长度不符合分卷约束。'
    }
    $file = Join-Path $folder $pin.name
    $part = "$file.download"
    Assert-LocalEntry $folder
    Assert-LocalEntry $file
    Assert-LocalEntry $part
    Write-Host "SHA-256  $($pin.name)"
    if (Test-FilePin $file $pin) { return }
    if (!$url) { throw "缺失或校验失败 $file" }
    if ([IO.File]::Exists($file)) { Move-Damaged $file }
    for ($attempt=0; $attempt -lt 2; $attempt++) {
        if ([IO.File]::Exists($part) -and [IO.FileInfo]::new($part).Length -ge $pin.bytes) {
            if (Test-FilePin $part $pin) { [IO.File]::Move($part,$file); return }
            Move-Damaged $part
        }
        $offset = if ([IO.File]::Exists($part)) { [IO.FileInfo]::new($part).Length } else { 0 }
        Write-Host "下载 $($pin.name)  起点 $offset / $($pin.bytes) 字节"
        & "$system\curl.exe" -q --proto '=https' --proto-redir '=https' -fL --progress-bar --retry 3 --connect-timeout 30 --speed-time 90 --speed-limit 1024 --max-filesize $pin.bytes -C - -o $part $url
        $code = $LASTEXITCODE
        if ($code -eq 33 -and $offset -gt 0) { Move-Damaged $part; continue }
        if ($code -ne 0) { throw "下载中断（curl $code），保留进度，请重试 Install-Public.cmd。" }
        if (Test-FilePin $part $pin) { [IO.File]::Move($part,$file); return }
        if ([IO.File]::Exists($part) -and [IO.FileInfo]::new($part).Length -lt $pin.bytes) {
            throw '响应不完整，已保留下载进度。请重新运行安装。'
        }
        Move-Damaged $part
    }
    throw "来源内容不匹配，不会执行 $($pin.name)"
}

if ($root -notmatch '^[A-Za-z]:\\' -or $root.Length -gt 72) { throw '请在本地数据盘使用不超过 72 个字符的短目录，可含中文和空格。' }
for ($d = [IO.DirectoryInfo]::new($root); $null -ne $d; $d = $d.Parent) { Assert-LocalEntry $d.FullName }
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($root))
if ($drive.Name -eq 'C:\' -or $drive.DriveType -notin ('Fixed','Removable') -or $drive.DriveFormat -notin ('NTFS','exFAT')) {
    throw '需要非 C 盘的 NTFS 或 exFAT 本地数据盘。'
}
$env:TMP = $env:TEMP = $root
$index = Join-Path $root 'Public-Portable.json'
if (!(Test-FilePin $index @{bytes=@SIZE@; sha256=$manifestHash})) { throw 'Public-Portable.json 长度或摘要错误，请恢复原文件。' }
$m = [IO.File]::ReadAllText($index) | ConvertFrom-Json
foreach ($item in $m.notices) { Receive-PinnedFile $item $root '' }
$public = @($m.app) + @($m.parts)
if ($VerifyOnly) {
    foreach ($p in $public) { Receive-PinnedFile $p $root '' }
    Write-Host '应用、公开声明和 13 个模型卷均通过。未联网或安装。'
    exit 0
}
Assert-LocalEntry $dest
Assert-LocalEntry $cache
if (Test-Path -LiteralPath $dest) { throw 'FireflyPublic 已存在。为保护数据不覆盖，请使用其中的 Start_Portable.cmd 或改用新目录。' }
foreach ($tool in 'tar.exe','curl.exe','nvidia-smi.exe') {
    if (![IO.File]::Exists((Join-Path $system $tool))) { throw "缺少 $tool，请核对 Windows 和 NVIDIA 驱动。" }
}
& "$system\nvidia-smi.exe" --query-gpu=name,driver_version,memory.total,memory.free --format=csv
if ($LASTEXITCODE -ne 0) { throw '无法读取 NVIDIA 显存。' }
$needed = [long]36GB
foreach ($p in $public) {
    $f = Join-Path $root $p.name
    if (![IO.File]::Exists($f) -or [IO.FileInfo]::new($f).Length -ne $p.bytes) { $needed += $p.bytes }
}
Write-Host ('数据盘可用 {0:N2} GiB，本次预留 {1:N2} GiB，含上游缓存、临时解包和启动余量。' -f ($drive.AvailableFreeSpace/1GB), ($needed/1GB))
if ($drive.AvailableFreeSpace -lt $needed) { throw '可用空间不足。' }
Write-Host ([IO.File]::ReadAllText((Join-Path $root 'PUBLIC-NOTICE.md')))
Write-Host '首次联网下载以下固定版本，使用前请阅读上述链接与随附 OpenRAIL.md 全文。'
foreach ($p in $m.upstream) { Write-Host "$($p.version)  $($p.bytes) bytes  $($p.url)" }
$answer = Read-Host '仅当你有资格并已阅读、同意适用条款（含第 5 段与附件 A）时输入 YES 继续，其余输入退出'
if ($answer -cne 'YES') { Write-Host '未确认许可，已退出，未下载或解包。'; exit 2 }
[IO.Directory]::CreateDirectory($cache) | Out-Null
$lockFile = Join-Path $cache 'install.lock'
Assert-LocalEntry $lockFile
$lock = [IO.File]::Open($lockFile,'OpenOrCreate','ReadWrite','None')
$handles = @()
try {
    if (Test-Path -LiteralPath $dest) { throw '目标已存在，停止。' }
    foreach ($p in $public) {
        Receive-PinnedFile $p $root "$release/$($p.name)"
    }
    foreach ($p in $m.upstream) {
        Receive-PinnedFile $p $cache $p.url
    }
    # Keep both archives read-only until the installer and interpreter finish.
    $archive = Join-Path $cache $m.upstream[0].name
    $app = Join-Path $root $m.app.name
    $handles += [IO.File]::OpenRead($archive)
    $handles += [IO.File]::OpenRead($app)
    if (!(Test-FilePin $archive $m.upstream[0]) -or !(Test-FilePin $app $m.app)) { throw '归档被修改。' }
    $work = Join-Path $root ('setup-' + [Guid]::NewGuid().ToString('N').Substring(0,12))
    New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
    $env:TEMP = $env:TMP = $work
    Write-Host "只解开已验证官方归档中的 ComfyUI 和 Python。临时目录 $work"
    & "$system\tar.exe" -xf $archive -C $work --exclude '*/.git' --exclude '*/.git/*' --exclude '*/__pycache__' --exclude '*/__pycache__/*' 'ComfyUI_windows_portable/python_embeded' 'ComfyUI_windows_portable/ComfyUI'
    if ($LASTEXITCODE -ne 0) { throw '官方 7z 解包失败，请核对系统 tar.exe 和磁盘空间。' }
    $python = Join-Path $work 'ComfyUI_windows_portable\python_embeded\python.exe'
    if (!(Test-FilePin $python $m.python)) { throw '嵌入式解释器校验失败。' }
    & $python -I -B -X utf8 $app $root $cache $work $manifestHash
    if ($LASTEXITCODE -ne 0) { throw '组装失败，未启用半成品。重试可复用已校验下载。' }
    $stage = Join-Path $work 'assembled'
    Assert-LocalEntry $stage
    [IO.Directory]::Move($stage,$dest)
    Write-Host "已安装到 $dest"
} finally {
    foreach ($handle in $handles) { $handle.Dispose() }
    $lock.Dispose()
    $env:TEMP = $env:TMP = $root
}
if ([IO.Path]::GetDirectoryName($work) -eq $root -and [IO.Path]::GetFileName($work) -cmatch '^setup-[a-f0-9]{12}$') {
    Assert-LocalEntry $work
    try { [IO.Directory]::Delete($work,$true) } catch { Write-Warning "临时文件仍在 $work，可在关闭程序后移走。" }
}
