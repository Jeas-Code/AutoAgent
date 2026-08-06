$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$hermesRoot = Join-Path $projectRoot "hermes"
$hermesExe = Join-Path $hermesRoot "hermes-agent\venv\Scripts\hermes.exe"

if (-not (Test-Path -LiteralPath $hermesExe)) {
    throw "Hermes executable not found: $hermesExe"
}

$env:HERMES_HOME = $hermesRoot
Remove-Item Env:SSL_CERT_DIR -ErrorAction SilentlyContinue
& $hermesExe gateway run --quiet --replace
exit $LASTEXITCODE
