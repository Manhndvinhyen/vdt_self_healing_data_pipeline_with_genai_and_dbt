$ErrorActionPreference = "Stop"

$ModelName = "qwen2.5-coder:7b"
$OllamaUrl = "http://localhost:11434"

Write-Host "Checking Ollama API at $OllamaUrl..."
try {
    $Tags = Invoke-RestMethod -Uri "$OllamaUrl/api/tags" -Method Get
} catch {
    throw "Ollama API is not reachable at $OllamaUrl. Start it with: ollama serve"
}

$Model = $Tags.models | Where-Object { $_.name -eq $ModelName -or $_.model -eq $ModelName } | Select-Object -First 1
if (-not $Model) {
    throw "Model $ModelName is not installed. Pull it with: ollama pull $ModelName"
}

Write-Host "Model installed: $($Model.name)"
Write-Host "Size: $([Math]::Round($Model.size / 1GB, 2)) GB"
Write-Host "Quantization: $($Model.details.quantization_level)"
Write-Host "Parameter size: $($Model.details.parameter_size)"

$OllamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
if ($OllamaCommand) {
    Write-Host ""
    Write-Host "Running: ollama ps"
    & $OllamaCommand.Source ps
    Write-Host ""
    Write-Host "Check the PROCESSOR column. CPU/GPU means the model is using GPU offload."
} else {
    Write-Host ""
    Write-Host "Ollama CLI is not on PATH in this shell."
    Write-Host "Run this manually from your Ollama PowerShell window:"
    Write-Host "  ollama ps"
    Write-Host "Your shown output '16%/84% CPU/GPU' means qwen2.5-coder:7b is using GPU offload."
}
