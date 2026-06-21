#!/usr/bin/env bash
# One-click setup + launch for the desktop agent on Mac/Linux.
# Free by default: uses Ollama (local, open-source, $0 forever).
# Run with: ./setup_and_run.sh

set -e
cd "$(dirname "$0")"

if [ ! -d venv ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

source venv/bin/activate
pip install -r requirements.txt -q

if [ ! -f .env ]; then
    echo ""
    echo "First-time setup. Get the login token by logging into the mobile app first."
    read -p "Login token (from /auth/login): " AGENT_TOKEN
    read -p "Backend WebSocket URL (e.g. wss://your-backend.example.com/ws): " BACKEND_WS_URL
    echo ""
    echo "AI provider — press Enter for the FREE option (Ollama, runs locally, no cost ever)."
    read -p "AI provider [ollama]: " AI_PROVIDER
    AI_PROVIDER=${AI_PROVIDER:-ollama}

    ANTHROPIC_API_KEY=""
    if [ "$AI_PROVIDER" = "anthropic" ]; then
        read -p "Anthropic API key (paid): " ANTHROPIC_API_KEY
    fi

    cat > .env <<ENV
AGENT_TOKEN=$AGENT_TOKEN
BACKEND_WS_URL=$BACKEND_WS_URL
AI_PROVIDER=$AI_PROVIDER
ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3.2-vision
ENV
fi

source .env
if [ "$AI_PROVIDER" = "ollama" ] || [ -z "$AI_PROVIDER" ]; then
    if ! command -v ollama >/dev/null 2>&1; then
        echo ""
        echo "[!] Ollama isn't installed yet. It's free — install it from:"
        echo "    https://ollama.com/download"
        echo "    Then run: ollama pull llama3.2-vision"
        echo ""
    fi
fi

python agent.py
