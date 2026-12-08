#!/usr/bin/env bash
set -euo pipefail
MODEL="${1:-qwen2.5-coder:7b-q4_K_M}"
export ANTHROPIC_BASE_URL="http://localhost:11434"
export ANTHROPIC_AUTH_TOKEN="ollama"
export ANTHROPIC_API_KEY=""
echo "Launching Claude Code via local Ollama ($MODEL)..."
exec claude --model "$MODEL" "${@:2}"
