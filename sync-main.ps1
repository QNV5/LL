param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$rules = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'desktop-branch.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$branch = git branch --show-current
if ($LASTEXITCODE -ne 0 -or $branch -ne $rules.branch) {
    throw "Run this script on $($rules.branch)."
}
if (git status --porcelain) { throw 'Commit or preserve current changes before synchronizing.' }
$mainPaths = @(git -c core.quotepath=false ls-tree -r --name-only $rules.main)
if ($LASTEXITCODE -ne 0) { throw 'The local main branch is unavailable.' }
foreach ($path in $mainPaths) {
    foreach ($pattern in $rules.desktopPaths) {
        if ($path -like $pattern) { throw "Desktop-only file found on main: $path" }
    }
}
if (-not $CheckOnly) {
    git merge --no-edit $rules.main
    if ($LASTEXITCODE -ne 0) { throw 'Resolve the merge conflicts by file responsibility, then run -CheckOnly.' }
}
git merge-base --is-ancestor $rules.main HEAD
if ($LASTEXITCODE -ne 0) { throw 'Desktop is behind local main. Run sync-main.ps1 to synchronize.' }
$differences = @(git -c core.quotepath=false diff --name-only $rules.main HEAD)
foreach ($path in $differences) {
    $allowed = $false
    foreach ($pattern in @($rules.desktopPaths) + @($rules.sharedInfrastructurePaths)) {
        if ($path -like $pattern) { $allowed = $true; break }
    }
    if (-not $allowed) { throw "Shared functionality differs from main: $path" }
}
Write-Output "Verified: shared functionality matches $($rules.main); desktop files remain on $($rules.branch)."
