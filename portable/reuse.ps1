$ErrorActionPreference='Stop'
$cfg = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Workbench\.firefly-local.json')) | ConvertFrom-Json
if ($cfg.root -notmatch '^[a-zA-Z]:\\' -or $cfg.root.Substring(2) -match '[:*?"<>|/]' -or
    [IO.DriveInfo]::new($cfg.root.Substring(0,3)).DriveType -notin ('Fixed','Removable')) { throw 'Invalid local root' }
$python=Join-Path ([IO.Directory]::GetParent($cfg.root).FullName) 'python_embeded\python.exe'
foreach($path in @($cfg.root,$python)){
    for($p=$path;$p;$p=[IO.Path]::GetDirectoryName($p)){
        if([IO.File]::GetAttributes($p) -band [IO.FileAttributes]::ReparsePoint){throw 'Linked path refused'}
    }
}
$handle=[IO.File]::OpenRead($python)
try {
    $algorithm=[Security.Cryptography.SHA256Cng]::new()
    try { $hash=[BitConverter]::ToString($algorithm.ComputeHash($handle)).Replace('-','') }
    finally { $algorithm.Dispose() }
    if ($hash -ne 'ef8f51028ac5329641985112f8efb1c2d4c47c86b8011ddf7e6fae21e2b4e5a1') { throw 'Python mismatch' }
    & $python -I -B -X utf8 (Join-Path $PSScriptRoot 'launch.py') --reuse
    exit $LASTEXITCODE
} finally { $handle.Dispose() }
