# Copies Lua Bridge (Userdata Edition) into Transport Fever 3's staging_area, as <staging_area>\lua_bridge_ud\.
# Usage: powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1 [staging_area]
# The default staging area is <Steam>\userdata\<id>\3493540\local\staging_area for the Steam account whose local
# folder changed last. Copies mod.json, strings.json, _metadata\ and content\, plus LICENSE as license.txt;
# re-running replaces the copy. Close the game first: it only finds mod files that existed when it started.
param([string]$Staging = '')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Staging) {
  $steam = Join-Path ${env:ProgramFiles(x86)} 'Steam'
  $locals = Get-ChildItem -Path (Join-Path $steam 'userdata') -Directory -ErrorAction SilentlyContinue |
    ForEach-Object { Join-Path $_.FullName '3493540\local' } | Where-Object { Test-Path -LiteralPath $_ } |
    Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } -Descending
  if (-not $locals) { throw 'Transport Fever 3 userdata folder not found; pass the staging_area folder as an argument' }
  $Staging = Join-Path @($locals)[0] 'staging_area'
}
New-Item -ItemType Directory -Force -Path $Staging | Out-Null
$dest = Join-Path $Staging 'lua_bridge_ud'
if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
New-Item -ItemType Directory -Force -Path $dest | Out-Null
foreach ($f in @('mod.json', 'strings.json')) { Copy-Item -LiteralPath (Join-Path $root $f) -Destination $dest }
foreach ($d in @('_metadata', 'content')) { Copy-Item -LiteralPath (Join-Path $root $d) -Destination $dest -Recurse }
Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination (Join-Path $dest 'license.txt')
Write-Host "installed lua_bridge_ud -> $dest"
Write-Host 'Start the game, enable "Lua Bridge (Userdata Edition)" for your save and load it.'
