param([switch]$VerifyOnly, [switch]$Interactive, [switch]$Update,
      [string]$PartsDir, [string]$UpstreamDir, [string]$ReuseRoot, [int]$ReusePort,
      [string]$FetchPart, [switch]$Offline)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
trap { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
$root = $PSScriptRoot
$manifestHash = '@DIGEST@'
$release = 'https://github.com/sanctz-git/firefly-drawing-panel/releases/download/v1.3.0'
$system = Join-Path $env:SystemRoot 'System32'
$cache = Join-Path $root '.public-cache-1.3.1'
$dest = Join-Path $root 'FireflyPublic'

function Assert-LocalEntry([string]$path) {
    try {
        $attrs = [IO.File]::GetAttributes($path)
    } catch [IO.FileNotFoundException] { return } catch [IO.DirectoryNotFoundException] { return }
    if ($attrs -band [IO.FileAttributes]::ReparsePoint) {
        throw "拒绝链接或联接点 $path"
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
    if ([IO.File]::Exists($part) -and (Get-Item -LiteralPath $part -Force).LinkType) { throw "拒绝链接进度文件 $part" }
    Write-Host "SHA-256  $($pin.name)"
    if (Test-FilePin $file $pin) { return }
    if (!$url -or $Offline) { throw "缺失或校验失败 $file" }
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
        if ($code -ne 0) { throw "下载中断（curl $code），保留进度，请用相同参数重试。" }
        if (Test-FilePin $part $pin) { [IO.File]::Move($part,$file); return }
        if ([IO.File]::Exists($part) -and [IO.FileInfo]::new($part).Length -lt $pin.bytes) {
            throw '响应不完整，已保留下载进度。请重新运行安装。'
        }
        Move-Damaged $part
    }
    throw "来源内容不匹配，不会执行 $($pin.name)"
}

function Get-LocalFolder([string]$path) {
    if ($path -notmatch '^[a-zA-Z]:\\' -or $path.Substring(2) -match '[:*?"<>|/]' -or $path -match '[. ](\\|$)') {
        throw "请输入本机绝对目录，拒绝网络路径和相对路径 $path"
    }
    $disk = [IO.DriveInfo]::new($path.Substring(0,3))
    if ($disk.DriveType -notin ('Fixed','Removable')) { throw '只允许本机数据盘。' }
    for ($d = [IO.DirectoryInfo]::new($path); $null -ne $d; $d = $d.Parent) { Assert-LocalEntry $d.FullName }
    if (![IO.Directory]::Exists($path)) { throw "目录不存在 $path" }
    return [IO.Path]::GetFullPath($path)
}
function Find-PinnedFile($pin, $folders) {
    foreach ($folder in $folders) {
        if (!$folder) { continue }
        $path = Join-Path $folder $pin.name
        if (Test-FilePin $path $pin) { return $path }
        if ([IO.File]::Exists($path)) { Write-Warning "校验不符，跳过 $path" }
    }
}

if ($root -notmatch '^[A-Za-z]:\\' -or $root.Length -gt 72) { throw '请在本地数据盘使用不超过 72 个字符的短目录，可含中文和空格。' }
$root = Get-LocalFolder $root
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($root))
if ($drive.Name -eq 'C:\' -or $drive.DriveFormat -notin ('NTFS','exFAT')) { throw '需要非 C 盘的 NTFS 或 exFAT 本地数据盘。' }
$env:TMP = $env:TEMP = $root
$index = Join-Path $root 'Public-Portable.json'
if (!(Test-FilePin $index @{bytes=@SIZE@; sha256=$manifestHash})) { throw 'Public-Portable.json 长度或摘要错误，请恢复原文件。' }
$m = [IO.File]::ReadAllText($index) | ConvertFrom-Json
foreach ($item in @($m.notices)+@($m.app)) { Receive-PinnedFile $item $root '' }
Assert-LocalEntry $dest
Assert-LocalEntry $cache
if (!$VerifyOnly -and !$FetchPart -and (Test-Path -LiteralPath $dest)) { throw 'FireflyPublic 已存在。为保护数据不覆盖，请使用其中的 Start_Portable.cmd 或改用新目录。' }
if ($Update -and !$ReuseRoot) { $ReuseRoot = (Read-Host '请输入已信任的 FireflyPublic 或 ComfyUI_windows_portable 根目录').Trim('"') }
if ($Update -and !$ReuseRoot) { throw '未指定要复用的目录，取消更新。' }
if ($ReuseRoot) {
    if ($FetchPart -or $PartsDir -or $UpstreamDir) { throw '只更新应用时不可同时指定分卷或下载。' }
    $ReuseRoot = Get-LocalFolder $ReuseRoot
    $runtime = Get-LocalFolder (Join-Path $ReuseRoot 'python_embeded')
    $comfy = Get-LocalFolder (Join-Path $ReuseRoot 'ComfyUI')
    $python = Join-Path $runtime 'python.exe'
    if (!(Test-FilePin $python $m.python)) { throw '旧版 Python 与锁定版本不符，请使用 Lite 或完整安装。' }
    foreach ($leaf in 'main.py','folder_paths.py') {
        $file = Join-Path $comfy $leaf
        Assert-LocalEntry $file
        if (![IO.File]::Exists($file)) { throw "缺少 $file" }
    }
    if (!$ReusePort) { $ReusePort = if ([IO.File]::Exists((Join-Path $ReuseRoot 'Start_Portable.cmd'))) {18188} else {8188} }
    if ($ReusePort -lt 1 -or $ReusePort -gt 65535) { throw '复用端口无效。' }
    Write-Host "仅安装工作台。请先启动已信任的原服务 $comfy ，端口 $ReusePort。历史和参数独立保存。"
    if ($VerifyOnly) { exit 0 }
} elseif ($Interactive) {
    $PartsDir = (Read-Host '可填 v1.3.0 分卷目录，直接回车只查当前目录和新版缓存').Trim('"')
    if (!$VerifyOnly) { $UpstreamDir = (Read-Host '可填原 .public-cache-1.3.0 目录，没有请回车').Trim('"') }
}
if ($PartsDir) { $PartsDir = Get-LocalFolder $PartsDir }
if ($UpstreamDir) { $UpstreamDir = Get-LocalFolder $UpstreamDir }
$inputs = @{}
$missing = @()
$needed = [long]0
if (!$ReuseRoot) {
    $pins = @($m.parts)
    if ($FetchPart) {
        $pins = @($pins | Where-Object { $_.name -ceq $FetchPart })
        if ($pins.Count -ne 1) { throw '补卷只接受清单内的原始卷名。' }
    } elseif (!$VerifyOnly -or $UpstreamDir) {
        $pins += @($m.upstream)
    }
    foreach ($pin in $pins) {
        $isModel = $pin.name -cin @($m.parts.name)
        if ($isModel -and $pin.url -cne "$release/$($pin.name)") { throw '模型下载来源不符。' }
        $folders = if ($isModel) { @($PartsDir,$root,$cache) } else { @($UpstreamDir,$cache) }
        Write-Host "核对 $($pin.name)"
        $found = Find-PinnedFile $pin $folders
        if ($found) { $inputs[$pin.name]=$found; continue }
        $missing += $pin
        $needed += $pin.bytes
        Write-Host "缺失或损坏 $($pin.name)"
    }
    if ($missing.Count -and ($Offline -or $VerifyOnly)) { throw "缺少 $($missing.Count) 个有效文件。已禁止联网，请核对来源目录。" }
    if ($VerifyOnly) { Write-Host '已通过离线核验。'; exit 0 }
    if (!$FetchPart) {
        $needed += 36GB
        foreach ($tool in 'tar.exe','nvidia-smi.exe') {
            if (![IO.File]::Exists((Join-Path $system $tool))) { throw "缺少 $tool，请核对 Windows 和 NVIDIA 驱动。" }
        }
        & "$system\nvidia-smi.exe" --query-gpu=name,driver_version,memory.total,memory.free --format=csv
        if ($LASTEXITCODE -ne 0) { throw '无法读取 NVIDIA 显存。' }
    }
}
if ($drive.AvailableFreeSpace -lt $needed) { throw "磁盘空间不足，需预留 $needed 字节。" }
Write-Host ([IO.File]::ReadAllText((Join-Path $root 'PUBLIC-NOTICE.md')))
Write-Host "待下载 $($missing.Count) 项。请阅读上述链接与随附 OpenRAIL.md 全文。"
foreach ($pin in $missing) { Write-Host "$($pin.bytes) 字节  $($pin.url)" }
$answer = Read-Host '仅当你有资格并已阅读、同意适用条款（含第 5 段与附件 A）时输入 YES 继续，其余输入退出'
if ($answer -cne 'YES') { Write-Host '未确认许可，已退出，未下载或解包。'; exit 2 }
[IO.Directory]::CreateDirectory($cache) | Out-Null
Assert-LocalEntry $cache
$lockFile = Join-Path $cache 'install.lock'
Assert-LocalEntry $lockFile
try { $lock = [IO.File]::Open($lockFile,'OpenOrCreate','ReadWrite','None') }
catch { throw '无法独占安装锁，请检查是否已有安装器运行或当前目录不可写。' }
$handles = @()
try {
    if (!$FetchPart -and (Test-Path -LiteralPath $dest)) { throw '目标已存在，停止。' }
    foreach ($pin in $missing) {
        Receive-PinnedFile $pin $cache $pin.url
        $inputs[$pin.name] = Join-Path $cache $pin.name
    }
    if ($FetchPart) { Write-Host "分卷就绪 $($inputs[$FetchPart])"; exit 0 }
    $app = Join-Path $root $m.app.name
    $handles += [IO.File]::OpenRead($app)
    if (!(Test-FilePin $app $m.app)) { throw '应用包已变化。' }
    $work = Join-Path $root ('setup-' + [Guid]::NewGuid().ToString('N').Substring(0,12))
    New-Item -ItemType Directory -Path $work -ErrorAction Stop | Out-Null
    $env:TEMP = $env:TMP = $work
    if (!$ReuseRoot) {
        $archive = $inputs[$m.upstream[0].name]
        $handles += [IO.File]::OpenRead($archive)
        if (!(Test-FilePin $archive $m.upstream[0])) { throw '官方归档已变化。' }
        [IO.File]::WriteAllText((Join-Path $work 'inputs.json'), ($inputs | ConvertTo-Json -Compress))
        Write-Host "解包已校验的官方运行环境，临时目录 $work"
        & "$system\tar.exe" -xf $archive -C $work --exclude '*/.git' --exclude '*/.git/*' --exclude '*/__pycache__' --exclude '*/__pycache__/*' 'ComfyUI_windows_portable/python_embeded' 'ComfyUI_windows_portable/ComfyUI'
        if ($LASTEXITCODE -ne 0) { throw '官方 7z 解包失败，请核对系统 tar.exe 和磁盘空间。' }
        $python = Join-Path $work 'ComfyUI_windows_portable\python_embeded\python.exe'
    }
    $handles += [IO.File]::OpenRead($python)
    if (!(Test-FilePin $python $m.python)) { throw '嵌入式解释器校验失败。' }
    if ($ReuseRoot) {
        & $python -I -B -X utf8 $app $root $work $manifestHash $ReuseRoot $ReusePort
    } else {
        & $python -I -B -X utf8 $app $root $work $manifestHash
    }
    if ($LASTEXITCODE -ne 0) { throw '组装失败，未启用半成品。重试可复用已校验缓存。' }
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
