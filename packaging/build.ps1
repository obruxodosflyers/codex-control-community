$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) { throw "Crie .venv e instale .[dev] antes de empacotar." }
& $Python -m pytest -q
& $Python -m PyInstaller --noconfirm --clean --onefile --name CodexControl --icon (Join-Path $Root "src\codex_control\app.ico") --paths (Join-Path $Root "src") --collect-data codex_control (Join-Path $PSScriptRoot "entry.py")
if ($LASTEXITCODE -ne 0) { throw "Falha no PyInstaller." }
$Artifact = Join-Path $Root "dist\CodexControl.exe"
$Hash = (Get-FileHash -LiteralPath $Artifact -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath (Join-Path $Root "dist\SHA256SUMS.txt") -Value "$Hash  CodexControl.exe" -Encoding ascii
