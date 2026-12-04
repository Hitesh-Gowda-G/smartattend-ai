# Starts the project-local MySQL 8.0 server on port 3307
$ErrorActionPreference = "Stop"
$DataDir = Join-Path $PSScriptRoot "instance\mysql_data"
$Mysqld = "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe"

if (-not (Test-Path $DataDir)) {
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    & $Mysqld --initialize-insecure --datadir="$DataDir"
}

Write-Host "Starting project-local MySQL 8.0 on 127.0.0.1:3307..."
& $Mysqld --datadir="$DataDir" --port=3307 --bind-address=127.0.0.1 --mysqlx=0 --console
