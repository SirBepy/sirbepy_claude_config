# Tests for quick-scan.ps1 (drill and idle modes, path guard). Read-only except a scratch dir under $env:TEMP.
# Run: pwsh -NoProfile -File test_quick_scan.ps1   (exit 0 = all pass)
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'quick-scan.ps1'
$fail = 0
function Check($name, $ok) { if ($ok) { "PASS $name" } else { "FAIL $name"; $script:fail++ } }

$root = Join-Path $env:TEMP ("dd-quick-test-" + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path "$root\old", "$root\new" | Out-Null
try {
  [IO.File]::WriteAllBytes("$root\old\a.bin", [byte[]]::new(2MB))
  [IO.File]::WriteAllBytes("$root\new\b.bin", [byte[]]::new(1MB))
  (Get-Item "$root\old\a.bin").LastWriteTime = (Get-Date).AddDays(-90)
  (Get-Item "$root\old").LastWriteTime = (Get-Date).AddDays(-90)

  # path guard: D: and NEVER-TOUCH dirs are refused in both modes
  Check 'drill refuses D:' ((pwsh -NoProfile -File $script -Mode drill -Path 'D:\' | Out-String) -match 'ERR refused')
  Check 'idle refuses ~/.claude' ((pwsh -NoProfile -File $script -Mode idle -Path (Join-Path $env:USERPROFILE '.claude') | Out-String) -match 'ERR refused')

  # idle: old dir has nothing in the last 21 days, new dir does
  Check 'idle NONE on old dir' ((pwsh -NoProfile -File $script -Mode idle -Path "$root\old" -Days 21 | Out-String) -match '^NONE')
  Check 'idle NEWER on new dir' ((pwsh -NoProfile -File $script -Mode idle -Path "$root\new" -Days 21 | Out-String) -match 'NEWER .*b\.bin')

  # a trailing backslash must not break robocopy's quoting, and a missing path is reported, not silently "0 tasks"
  Check 'idle works with trailing backslash' ((pwsh -NoProfile -File $script -Mode idle -Path "$root\new\" -Days 21 | Out-String) -match 'NEWER .*b\.bin')
  Check 'drill reports a missing path' ((pwsh -NoProfile -File $script -Mode drill -Path "$root\nope" | Out-String) -match 'ERR no such path')

  # drill: sizes the two children (GB column is rounded, so check the TSV rows exist and status is ok)
  $tsv = Join-Path $root 'out.tsv'
  [void](pwsh -NoProfile -File $script -Mode drill -Path $root -OutFile $tsv)
  $rows = @(Get-Content $tsv)
  Check 'drill writes one row per child' ($rows.Count -eq 2)
  Check 'drill rows are ok' (@($rows | Where-Object { ($_ -split "`t")[1] -eq 'ok' }).Count -eq 2)
}
finally { Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue }
if ($fail) { "$fail failed"; exit 1 } else { 'all passed'; exit 0 }
