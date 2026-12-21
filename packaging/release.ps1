$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
& (Join-Path $PSScriptRoot "build.ps1")
$Iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
if (-not (Test-Path -LiteralPath $Iscc)) { throw "Inno Setup 6 não encontrado." }
& $Iscc (Join-Path $PSScriptRoot "installer.iss")
if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar instalador." }
$Portable = Join-Path $Root "dist\portable"
if (Test-Path -LiteralPath $Portable) { Remove-Item -LiteralPath $Portable -Recurse -Force }
New-Item -ItemType Directory -Path $Portable | Out-Null
Copy-Item -LiteralPath (Join-Path $Root "dist\CodexControl.exe") -Destination $Portable
foreach ($File in @("README.md", "LICENSE", "PRIVACY.md", "SECURITY.md", "THIRD_PARTY_NOTICES.md")) {
    Copy-Item -LiteralPath (Join-Path $Root $File) -Destination $Portable
}
Copy-Item -LiteralPath (Join-Path $Root "licenses") -Destination $Portable -Recurse
$Zip = Join-Path $Root "dist\CodexControl-Portable-0.1.0-beta.1.zip"
if (Test-Path -LiteralPath $Zip) { Remove-Item -LiteralPath $Zip }
Compress-Archive -Path (Join-Path $Portable "*") -DestinationPath $Zip -CompressionLevel Optimal
$Artifacts = Get-ChildItem -LiteralPath (Join-Path $Root "dist") -File | Where-Object { $_.Extension -in ".exe", ".zip" }
$Lines = foreach ($Artifact in $Artifacts) {
    "$((Get-FileHash -LiteralPath $Artifact.FullName -Algorithm SHA256).Hash.ToLowerInvariant())  $($Artifact.Name)"
}
Set-Content -LiteralPath (Join-Path $Root "dist\SHA256SUMS.txt") -Value $Lines -Encoding ascii
