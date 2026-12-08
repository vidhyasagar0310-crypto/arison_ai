# Arison OS (6GB VRAM Production Edition)

Lean, local-first personal AI workstation tuned for **Intel i5 12th Gen, 16GB RAM, and NVIDIA RTX 3050 6GB Laptop GPU**.

## What's Included
- **6GB VRAM Optimization**: Full-VRAM `qwen3:8b-q4_K_M` & `qwen2.5-coder:7b-q4_K_M`, `local_token_ceiling=8000`, CPU-pinned `nomic-embed-text` (`num_gpu: 0`), and optional CUDA `float16` `faster-whisper` when paired with `qwen3:4b`.
- **Full Web Connectivity**: Zero-key DuckDuckGo `web_search` (auto-upgrades to Tavily or Brave if keys exist in `.env`) + Tier 1 `fetch_url` clean Markdown extractor.
- **All-Type File Access**: Native parsing for `.docx`, `.xlsx`, `.csv`, `.pdf`, `.zip` (with strict zip-slip protection), Markdown, JSON, YAML, and source code.
- **Controlled Host Bridge (`configs/host_access.yaml`)**: Allowlisted access to `~/Documents`, `~/Downloads`, `~/Desktop`, and approved apps (`code`, `explorer`, `chrome`)—with OS/system paths permanently blocked and all host tools auto-disabled when `restrict_index == 0`.
- **MCP Plugin Layer & External Agents**: Dynamic `configs/mcp_servers.yaml` loader (`stdio` / `sse`) + YAML `external_endpoint` agent delegation.
- **Claude + Local Ollama Bridge**: Built-in `anthropic/claude-sonnet-4-5` cloud escalation AND CLI scripts to point Claude Code directly at local Ollama.
- **Tier 2 Image & Video Tools**: Cloud (`Gemini` / `Replicate`) or local SDXL-Turbo (auto-unloads Ollama VRAM first) with inline chat previews.

## Quick Start
1. **Pull 6GB-VRAM Ollama models:**
   ```bash
   ollama pull qwen3:8b-q4_K_M
   ollama pull qwen2.5-coder:7b-q4_K_M
   ollama pull nomic-embed-text
   ```
2. **Configure `.env`** from `.env.example` with your Neon `DATABASE_URL` (`?sslmode=require`).
3. **Run Backend:**
   ```bash
   cd backend
   python -m venv .venv
   # Windows: .venv\Scripts\activate | macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn main:app --reload --port 8000
   ```
4. **Run Frontend:**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
5. **Run Quality Checks:**
   ```bash
   cd backend && ruff check . && mypy app main.py && pytest -q
   ```

## Claude Code CLI -> Local Ollama Bridge
Run Claude Code locally against your RTX 3050 6GB Ollama server without spending API credits:
- **Windows (PowerShell):** `./scripts/run_claude_ollama.ps1`
- **Linux / macOS:** `./scripts/run_claude_ollama.sh`
Both scripts set `ANTHROPIC_BASE_URL=http://localhost:11434` and `ANTHROPIC_AUTH_TOKEN=ollama` and launch `claude --model qwen2.5-coder:7b-q4_K_M`.

## Native Windows Desktop App & Silent Auto-Start (2 Commands)
Run Arison OS as a native window with a system tray icon (`Open Arison`, `Unload VRAM`, `Emergency Stop`, `Quit`) and zero Node dev server:

```powershell
# 1. Build the static React bundle into frontend/dist
cd frontend && npm install && npm run build && cd ..

# 2. Register silent Windows Task Scheduler auto-start (pythonw.exe, no black terminal)
./scripts/install_autostart.ps1
```

Launch immediately anytime with `backend\.venv\Scripts\pythonw.exe backend\desktop_app.py` (single-instance safe). To remove auto-start: `./scripts/uninstall_autostart.ps1`.
