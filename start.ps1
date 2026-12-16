param(
    [string]$StorageRoot = (Join-Path $PSScriptRoot 'storage'),
    [string]$ArtifactRoot,
    [ValidateRange(1, 65535)]
    [int]$Port = 8765,
    [switch]$Build
)

$ErrorActionPreference = 'Stop'
$runtimePath = [IO.Path]::GetFullPath($StorageRoot)
$backendArgs = @('-m', 'backend', '--storage-root', $runtimePath, '--port', "$Port")
if ($ArtifactRoot) {
    $backendArgs += @('--artifact-root', [IO.Path]::GetFullPath($ArtifactRoot))
}

Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Build) {
        corepack pnpm --dir frontend run build
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    python @backendArgs
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
