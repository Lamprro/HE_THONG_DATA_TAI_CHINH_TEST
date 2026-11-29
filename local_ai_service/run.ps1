param([int]$Port = 8765)
# Starts the Local AI Lab with the project virtualenv. Set backend credentials in this shell first if you want
# automatic data filling:  $env:LOCAL_AI_BACKEND_USERNAME = '...'; $env:LOCAL_AI_BACKEND_PASSWORD = '...'
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
Set-Location $PSScriptRoot
& $python -B run.py --port $Port
