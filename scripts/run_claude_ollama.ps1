param(
    [string]$Model = "qwen2.5-coder:7b-q4_K_M"
)
$env:ANTHROPIC_BASE_URL = "http://localhost:11434"
$env:ANTHROPIC_AUTH_TOKEN = "ollama"
$env:ANTHROPIC_API_KEY = ""
Write-Host "Launching Claude Code via local Ollama ($Model)..." -ForegroundColor Cyan
claude --model $Model @args
