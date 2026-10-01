param(
    [Parameter(Mandatory=$true)][string]$PackageRoot,
    [ValidateSet('intake','final')][string]$Phase = 'final',
    [string]$Report = ''
)
$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path $PSScriptRoot -Parent
$ArgsList = @('run', 'python', (Join-Path $PSScriptRoot 'verify_package.py'), '--package-root', $PackageRoot, '--phase', $Phase)
if ($Report) { $ArgsList += @('--report', $Report) }
& uv @ArgsList
exit $LASTEXITCODE
