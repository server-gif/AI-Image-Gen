# AI Image Generator: one command to set up (first time) and run.
#   .\run.bat            set up if needed, start, open the browser
#   .\run.bat -Stop      stop AI Image Generator
#   .\run.bat -Restart   stop, then start again
param([switch]$Stop, [switch]$Restart, [switch]$NoBrowser)

$ErrorActionPreference = "Stop"
$Root    = $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Py      = Join-Path $Backend ".venv\Scripts\python.exe"
$Data    = Join-Path $Root "data"
$Url     = "http://127.0.0.1:8420"

function Say($msg)  { Write-Host "[AI Image Generator] $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "[AI Image Generator] $msg" -ForegroundColor Red; exit 1 }

function Test-Running {
    try { Invoke-RestMethod "$Url/api/system" -TimeoutSec 2 | Out-Null; return $true } catch { return $false }
}

function Stop-ImageGen {
    $procs = Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -eq "python.exe" -and $_.CommandLine -match "run\.py" -and $_.CommandLine -match [regex]::Escape($Backend)) -or
        ($_.Name -in "sd-cli.exe", "llama-server.exe", "whisper-cli.exe" -and $_.CommandLine -match [regex]::Escape($Data))
    }
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    if ($procs) { Say "Stopped." } else { Say "AI Image Generator was not running." }
}

function Get-Download($url, $dest) {
    if (Test-Path $dest) { return }
    Say "Downloading $(Split-Path $dest -Leaf)..."
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    & curl.exe -L --retry 10 --retry-all-errors -C - -s -S -o "$dest.part" $url
    if ($LASTEXITCODE -ne 0) { Fail "Download failed (check the internet) and run again: $url" }
    Move-Item "$dest.part" $dest -Force
}

if ($Stop)    { Stop-ImageGen; exit 0 }
if ($Restart) { Stop-ImageGen; Start-Sleep 2 }

if (Test-Running) {
    Say "Already running at $Url"
    if (-not $NoBrowser) { Start-Process $Url }
    exit 0
}

# ---- 1. Python environment (first run only) ----
if (-not (Test-Path $Py)) {
    Say "First run: creating the Python environment..."
    & py -3.12 -m venv (Join-Path $Backend ".venv")
    if ($LASTEXITCODE -ne 0) { & python -m venv (Join-Path $Backend ".venv") }
    if (-not (Test-Path $Py)) { Fail "Python 3.11+ is needed: https://www.python.org/downloads/" }
    & $Py -m pip install --upgrade pip -q
    & $Py -m pip install -r (Join-Path $Backend "requirements.txt") -q
    if ($LASTEXITCODE -ne 0) { Remove-Item -Recurse -Force (Join-Path $Backend ".venv"); Fail "Installing Python packages failed. Run again." }
}

# ---- 2. Interface (first run only) ----
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Fail "Node.js 18+ is needed: https://nodejs.org/" }
    Say "Building the interface..."
    Push-Location (Join-Path $Root "frontend")
    try {
        & npm install --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { Fail "npm install failed." }
        & npm run build
        if ($LASTEXITCODE -ne 0) { Fail "Building the interface failed." }
    } finally { Pop-Location }
}

# ---- 3. CPU fast mode files (LCM-LoRA + TAESD, ~140 MB, only when there is no NVIDIA card) ----
$hasNvidia = [bool](Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match "NVIDIA" })
if (-not $hasNvidia) {
    $fast = Join-Path $Data "models\fast"
    Get-Download "https://huggingface.co/latent-consistency/lcm-lora-sdv1-5/resolve/main/pytorch_lora_weights.safetensors" (Join-Path $fast "lcm-lora-sd15.safetensors")
    Get-Download "https://huggingface.co/madebyollin/taesd/resolve/main/diffusion_pytorch_model.safetensors" (Join-Path $fast "taesd.safetensors")
}

# ---- 3b. Face finder for Real photo mode's face detailer (YuNet, 230 KB) + OpenCV ----
Get-Download "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx" (Join-Path $Data "models\fast\face_yunet.onnx")
& $Py -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('cv2') else 1)"
if ($LASTEXITCODE -ne 0) { Say "Installing OpenCV..."; & $Py -m pip install -q "opencv-python-headless>=4.8" }

# ---- 3c. Upscaler for sharp, high-resolution pictures (Real-ESRGAN General x4v3 ONNX, 5 MB) ----
$upDir = Join-Path $Data "models\upscale"
if (-not (Test-Path (Join-Path $upDir "real_esrgan_general_x4v3.onnx"))) {
    $zip = Join-Path $env:TEMP "aiimagegen_esrgan.zip"
    Get-Download "https://qaihub-public-assets.s3.us-west-2.amazonaws.com/qai-hub-models/models/real_esrgan_general_x4v3/releases/v0.69.0/real_esrgan_general_x4v3-onnx-float.zip" $zip
    $tmp = Join-Path $env:TEMP "aiimagegen_esrgan"
    Expand-Archive $zip $tmp -Force
    New-Item -ItemType Directory -Force $upDir | Out-Null
    Get-ChildItem $tmp -Recurse -File -Include *.onnx, *.data | Copy-Item -Destination $upDir -Force
    Remove-Item $zip, $tmp -Recurse -Force
}

# ---- 4. Microsoft OpenMP runtime (vcomp140.dll) for the CPU engines if Windows doesn't have it ----
# Engines started by the app inherit this PATH, so ones downloaded later find it too.
if (-not (Test-Path "$env:SystemRoot\System32\vcomp140.dll")) {
    $runtime = Join-Path $Data "runtime"
    if (Test-Path (Join-Path $runtime "vcomp140.dll")) {
        $env:PATH = "$runtime;$env:PATH"
    } else {
        Say "Note: vcomp140.dll is missing. If pictures fail, run: winget install --id Microsoft.VCRedist.2015+.x64 -e"
    }
}

# ---- 5. Start ----
Say "Starting at $Url  (keep this window open, Ctrl+C to stop)"
Set-Location $Backend
if ($NoBrowser) { & $Py run.py --no-browser } else { & $Py run.py }
