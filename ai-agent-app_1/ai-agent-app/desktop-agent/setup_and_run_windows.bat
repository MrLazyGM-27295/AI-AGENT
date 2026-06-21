@echo off
REM One-click setup + launch for the desktop agent on Windows.
REM Free by default: uses Ollama (local, open-source, $0 forever).
REM Double-click this file.

cd /d "%~dp0"

if not exist venv (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat
pip install -r requirements.txt -q

if not exist .env (
    echo First-time setup. Get the login token by logging into the mobile app first.
    set /p AGENT_TOKEN="Login token (from /auth/login): "
    set /p BACKEND_WS_URL="Backend WebSocket URL (e.g. wss://your-backend.example.com/ws): "
    echo.
    echo AI provider - press Enter for the FREE option (Ollama, runs locally, no cost ever).
    set /p AI_PROVIDER="AI provider [ollama]: "
    if "%AI_PROVIDER%"=="" set AI_PROVIDER=ollama

    set ANTHROPIC_API_KEY=
    if "%AI_PROVIDER%"=="anthropic" (
        set /p ANTHROPIC_API_KEY="Anthropic API key (paid): "
    )

    (
        echo AGENT_TOKEN=%AGENT_TOKEN%
        echo BACKEND_WS_URL=%BACKEND_WS_URL%
        echo AI_PROVIDER=%AI_PROVIDER%
        echo ANTHROPIC_API_KEY=%ANTHROPIC_API_KEY%
        echo OLLAMA_URL=http://localhost:11434
        echo OLLAMA_MODEL=llama3.2-vision
    ) > .env
)

echo.
echo If you chose the free option and haven't installed Ollama yet:
echo   1. Download free from https://ollama.com/download
echo   2. Run: ollama pull llama3.2-vision
echo.

python agent.py
pause
