#requires -Version 5.1
# Clipss Pro — Windows başlatıcı
# Kullanım:  .\run.ps1
# Takılırsa: powershell -NoProfile -ExecutionPolicy Bypass -File .\run.ps1

$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

$BindHost = if ($env:CLIPSS_HOST) { $env:CLIPSS_HOST } else { "127.0.0.1" }
$Port = if ($env:CLIPSS_PORT) { $env:CLIPSS_PORT } else { "8000" }
$Model = if ($env:CLIPSS_WHISPER_MODEL) { $env:CLIPSS_WHISPER_MODEL } else { "small" }

function Fail([string]$Message) {
    Write-Host ""
    Write-Host $Message -ForegroundColor Red
    Write-Host ""
    exit 1
}

# Türkçe loglar konsolda hata vermesin.
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }

# ---------------------------------------------------------------- Python
$Python = $null
foreach ($candidate in @("py", "python", "python3")) {
    if (-not (Get-Command $candidate -ErrorAction SilentlyContinue)) { continue }
    & $candidate -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Python = $candidate; break }
}
if (-not $Python) {
    Fail ("Python 3.10+ bulunamadı.`n" +
        "  winget install --id Python.Python.3.12 -e`n" +
        "Kurduktan sonra terminali kapatıp yeniden açın.")
}

# ---------------------------------------------------------------- FFmpeg
foreach ($tool in @("ffmpeg", "ffprobe")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Fail ("$tool bulunamadı.`n" +
            "  winget install --id Gyan.FFmpeg -e`n" +
            "veya https://www.gyan.dev/ffmpeg/builds/ adresinden `"full`" sürümü indirip PATH'e ekleyin.`n" +
            "Kurduktan sonra terminali kapatıp yeniden açın.")
    }
}

$filterList = & ffmpeg -hide_banner -filters 2>$null
if (-not ($filterList -match "subtitles")) {
    Fail ("Bu FFmpeg libass desteği olmadan derlenmiş; altyazı yakılamaz.`n" +
        "  winget install --id Gyan.FFmpeg -e")
}

# ---------------------------------------------------------------- sanal ortam
if (-not (Test-Path ".venv")) {
    Write-Host "→ Sanal ortam oluşturuluyor…"
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "Sanal ortam oluşturulamadı." }
}

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) { Fail ".venv\Scripts\python.exe bulunamadı; .venv klasörünü silip tekrar deneyin." }

Write-Host "→ Bağımlılıklar kontrol ediliyor…"
$ReqFile = Join-Path $PSScriptRoot "backend\requirements.txt"
$Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $ReqFile).Hash.Substring(0, 16).ToLower()
$Stamp = Join-Path $PSScriptRoot ".venv\.deps-$Hash"
if (-not (Test-Path $Stamp)) {
    & $VenvPython -m pip install -q --upgrade pip
    & $VenvPython -m pip install -q -r $ReqFile
    if ($LASTEXITCODE -ne 0) { Fail "Bağımlılıklar kurulamadı. İnternet bağlantısını kontrol edin." }
    Get-ChildItem (Join-Path $PSScriptRoot ".venv") -Filter ".deps-*" -Force |
        Remove-Item -Force -ErrorAction SilentlyContinue
    New-Item -ItemType File -Path $Stamp -Force | Out-Null
}

# ---------------------------------------------------------------- başlat
Write-Host ""
Write-Host "  Clipss Pro  →  http://${BindHost}:${Port}" -ForegroundColor Green
Write-Host "  Model: ${Model} · İlk çalıştırmada model indirilir, sonra önbellekten okunur."
Write-Host "  Durdurmak için Ctrl+C"
Write-Host ""

Push-Location (Join-Path $PSScriptRoot "backend")
try {
    & $VenvPython -m uvicorn app.main:app --host $BindHost --port $Port
} finally {
    Pop-Location
}
