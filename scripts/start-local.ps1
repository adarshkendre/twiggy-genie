# Start this workspace's existing Windows PostgreSQL cluster and Twiggy API.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $python = '.\.venv\Scripts\python.exe'
    $ctl = '.\.venv\Lib\site-packages\pgserver\pginstall\bin\pg_ctl.exe'
    if (!(Test-Path -LiteralPath $ctl) -or !(Test-Path -LiteralPath '.\.pgdata\PG_VERSION')) {
        throw 'This shortcut requires an existing .pgdata cluster and the pgserver Windows binaries.'
    }
    & $python -c "from app.config import settings; from sqlalchemy.engine import make_url; u=make_url(settings.database_url.get_secret_value()); raise SystemExit(0 if settings.app_env=='local' and u.host=='127.0.0.1' and u.port==55439 else 1)"
    if ($LASTEXITCODE -ne 0) { throw 'This shortcut is for local PostgreSQL at 127.0.0.1:55439 only.' }
    & $ctl -D .pgdata status | Out-Null
    if ($LASTEXITCODE -eq 3) {
        & $ctl -D .pgdata -o '-p 55439 -h 127.0.0.1' -l postgres.log -w start
    }
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL is unavailable. Check postgres.log.' }
    & $python -c "from app.database import engine; engine.connect().exec_driver_sql('SELECT 1')"
    if ($LASTEXITCODE -ne 0) { throw 'Cannot connect to the local database.' }
    if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
        Write-Host 'PostgreSQL is ready. Port 8000 is already in use. Check http://127.0.0.1:8000/'
        return
    }
    & $python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
} finally {
    Pop-Location
}
