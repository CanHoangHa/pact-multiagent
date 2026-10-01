param(
    [Parameter(Mandatory=$true)][string]$PackageRoot,
    [Parameter(Mandatory=$true)][string]$OutputRoot,
    [string]$SourceRoot = '',
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$ArgsList = @('run', 'python', (Join-Path $PSScriptRoot 'reproduce_analysis.py'), '--package-root', $PackageRoot, '--output-root', $OutputRoot)
if ($SourceRoot) { $ArgsList += @('--source-root', $SourceRoot) }
if ($DryRun) { $ArgsList += '--dry-run' }
& uv @ArgsList
exit $LASTEXITCODE
