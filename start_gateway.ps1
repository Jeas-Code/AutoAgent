$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$hermesRoot = Join-Path $projectRoot "hermes"
$hermesExe = Join-Path $hermesRoot "hermes-agent\venv\Scripts\hermes.exe"

if (-not (Test-Path -LiteralPath $hermesExe)) {
    throw "Hermes executable not found: $hermesExe"
}

$env:HERMES_HOME = $hermesRoot
# Default location for the Feishu user-access token produced by
# tools/feishu_oauth_helper.py (its documented --out ../feishu_user_token.json).
# The gateway auto-allows the token's owner via this file, so no manual
# FEISHU_ALLOWED_USERS edit is needed after OAuth.
if (-not $env:FEISHU_USER_ACCESS_TOKEN_FILE) {
    $env:FEISHU_USER_ACCESS_TOKEN_FILE = Join-Path $projectRoot "feishu_user_token.json"
}
Remove-Item Env:SSL_CERT_DIR -ErrorAction SilentlyContinue
& $hermesExe gateway run --quiet --replace
exit $LASTEXITCODE
