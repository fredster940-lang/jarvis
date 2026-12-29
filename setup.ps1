$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot
function Invoke-Step { param([scriptblock]$Do) & $Do; if ($LASTEXITCODE) { throw "Step failed: $Do" } }
function Update-Path { $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User') }

if (-not (Get-Command hermes -ErrorAction SilentlyContinue)) {
    Start-Process https://hermes-agent.nousresearch.com/docs/getting-started/installation
    throw 'Install Hermes first (page opened), open it once, then run setup.bat again.'
}
if (-not (Get-Command py -ErrorAction SilentlyContinue) -or -not (py -0 | Select-String '3\.12')) {
    Invoke-Step { winget install -e --id Python.Python.3.12 }; Update-Path
}
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Invoke-Step { winget install -e --id Ollama.Ollama }; Update-Path }

if (-not (Test-Path .venv)) { Invoke-Step { py -3.12 -m venv .venv } }
Invoke-Step { .\.venv\Scripts\python -m pip install -r requirements.txt }
Invoke-Step { .\.venv\Scripts\python -c "import openwakeword.utils as u; u.download_models()" }
foreach ($name in 'kokoro-v1.0.onnx', 'voices-v1.0.bin') {
    if (-not (Test-Path "voice\$name")) {
        Invoke-WebRequest "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$name" -OutFile "voice\$name.part"
        Move-Item "voice\$name.part" "voice\$name"
    }
}
Invoke-Step { ollama pull qwen3.5:9b }
Invoke-Step { ollama create hermes-qwen -f Modelfile }
Invoke-Step { .\.venv\Scripts\python enable_api.py }
Invoke-Step { .\.venv\Scripts\python configure.py }
Write-Host 'Done. Double-click Jarvis.vbs.'
