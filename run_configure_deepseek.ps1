$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectRoot "hermes\hermes-agent\venv\Scripts\python.exe"
$scriptPath = Join-Path $projectRoot "configure_deepseek.py"

& $pythonPath $scriptPath
$result = $LASTEXITCODE

Write-Host ""
if ($result -eq 0) {
    Write-Host "Configuration completed successfully." -ForegroundColor Green
} else {
    Write-Host "Configuration was not changed. Exit code: $result" -ForegroundColor Yellow
}
Read-Host "Press Enter to close"
exit $result
