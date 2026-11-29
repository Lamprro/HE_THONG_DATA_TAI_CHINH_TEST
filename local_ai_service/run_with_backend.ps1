param([int]$Port = 8765)
# Start the Local AI Lab with backend credentials typed by the owner. The password is read as a SecureString,
# kept only in this process environment, never written to disk or printed.
$ErrorActionPreference = 'Stop'
Write-Host 'Local AI Lab - dang nhap backend de tu bo sung du lieu (ingestion -> validation -> build)' -ForegroundColor Cyan
$user = Read-Host 'Tai khoan ADMIN backend'
$secure = Read-Host 'Mat khau' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $env:LOCAL_AI_BACKEND_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
$env:LOCAL_AI_BACKEND_USERNAME = $user
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
Set-Location $PSScriptRoot
& $python -B run.py --port $Port
