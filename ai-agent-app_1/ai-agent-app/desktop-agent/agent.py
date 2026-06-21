"""
Desktop Agent — controls mouse, keyboard, and screen like a human, guided by
an AI vision-and-reasoning loop. Reports every step live to the backend,
which relays it to the user's phone.

FREE BY DEFAULT:
  This agent runs on Ollama (https://ollama.com) by default — a free,
  open-source local AI runtime. The vision model runs entirely on your own
  PC. No API key, no per-call cost, no internet dependency once the model
  is downloaded. You can NEVER be billed for AI usage with this setup.

  One-time setup for the free option:
    1. Install Ollama: https://ollama.com/download
    2. Pull a free vision model:  ollama pull llama3.2-vision
       (or the smaller "llava" model on weaker machines: ollama pull llava)
    3. Leave AI_PROVIDER=ollama (the default) — that's it, $0 forever.

  If you ever WANT to use Claude instead (faster/smarter, but paid),
  set AI_PROVIDER=anthropic and ANTHROPIC_API_KEY in .env. Entirely optional.

HOW IT WORKS (the "easy to teach" part):
  1. You type a plain-English task into the mobile app, e.g.
     "Open Notepad, write 'hello world', save it to Desktop."
  2. The agent takes a screenshot, sends it + the goal to the AI model.
  3. The model returns ONE action (click, type, key, scroll, done, ask_user).
  4. The agent executes that action with pyautogui, takes a new screenshot,
     and repeats — sending a live status update after every step.
  5. No scripting required. (For repetitive jobs, "Record mode" — see
     record_replay.py — lets you demonstrate it once by hand and replay it
     later, using zero AI calls at all.)

SAFETY:
  - Global hotkey (Ctrl+Alt+Q) lets the user abort instantly — the agent's
    loop checks an abort flag before each step.
  - The agent refuses actions outside an allow-listed set returned by the model.
  - Every action is logged and streamed, so the user can see exactly what
    happened on their phone in real time.

Run:
    pip install -r requirements.txt
    # Free option (default) — just make sure Ollama is running:
    set AGENT_TOKEN=<jwt from /auth/login>
    set BACKEND_WS_URL=ws://YOUR_SERVER:8000/ws
    python agent.py
"""

import os
import io
import json
import time
import base64
import threading
import asyncio
import websockets
import pyautogui
import keyboard  # global hotkey for abort
import requests
from dotenv import load_dotenv

import record_replay

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
AGENT_TOKEN = os.environ["AGENT_TOKEN"]
BACKEND_WS_URL = os.environ.get("BACKEND_WS_URL", "ws://localhost:8000/ws")
MAX_STEPS_PER_TASK = 40
STEP_DELAY_SECONDS = 0.6  # let the UI settle between actions

# AI_PROVIDER: "ollama" (free, local, default) or "anthropic" (paid, optional)
AI_PROVIDER = os.environ.get("AI_PROVIDER", "ollama").strip().lower()

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "llama3.2-vision")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = "claude-sonnet-4-6"

pyautogui.FAILSAFE = True  # moving mouse to a screen corner aborts pyautogui

ABORT = threading.Event()


def _global_abort_listener():
    keyboard.add_hotkey("ctrl+alt+q", lambda: ABORT.set())
    keyboard.wait()


threading.Thread(target=_global_abort_listener, daemon=True).start()


# ---------------------------------------------------------------------------
# Screen + action helpers
# ---------------------------------------------------------------------------
def take_screenshot_b64() -> str:
    img = pyautogui.screenshot()
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("utf-8")


ALLOWED_ACTIONS = {"click", "double_click", "type", "key", "scroll", "wait", "done", "ask_user"}


def execute_action(action: dict):
    kind = action.get("action")
    if kind not in ALLOWED_ACTIONS:
        raise ValueError(f"Disallowed action: {kind}")

    if kind == "click":
        pyautogui.click(action["x"], action["y"])
    elif kind == "double_click":
        pyautogui.doubleClick(action["x"], action["y"])
    elif kind == "type":
        pyautogui.typewrite(action["text"], interval=0.02)
    elif kind == "key":
        # e.g. "enter", "ctrl+s", "esc"
        keys = action["keys"].split("+")
        pyautogui.hotkey(*keys)
    elif kind == "scroll":
        pyautogui.scroll(action.get("amount", -300))
    elif kind == "wait":
        time.sleep(min(action.get("seconds", 1), 5))
    # "done" and "ask_user" are terminal — handled by caller


SYSTEM_PROMPT = """You control a computer desktop by seeing a screenshot and choosing ONE next action.
Respond with ONLY a JSON object, no prose, no markdown fences, matching one of:
{"action":"click","x":int,"y":int,"reason":"why"}
{"action":"double_click","x":int,"y":int,"reason":"why"}
{"action":"type","text":"string to type","reason":"why"}
{"action":"key","keys":"ctrl+s","reason":"why"}
{"action":"scroll","amount":-300,"reason":"why"}
{"action":"wait","seconds":1,"reason":"why"}
{"action":"done","message":"summary of what was accomplished"}
{"action":"ask_user","question":"clarifying question if you are stuck or risk doing something destructive"}

Coordinates are pixel coordinates on the screenshot you are given.
Be conservative: if an action could delete data, send money, or post publicly, use ask_user first.
"""


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = text.replace("```json", "").replace("```", "").strip()
    # Some local models add stray prose before/after the JSON object — grab
    # the first {...} block to stay robust.
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"No JSON object found in model output: {text[:200]}")
    return json.loads(text[start:end + 1])


def ask_ollama_for_next_action(goal: str, screenshot_b64: str, history: list) -> dict:
    """Free, local, open-source inference via Ollama. No API key, no cost."""
    history_text = "\n".join(f"- {h}" for h in history[-10:]) or "(no actions yet)"
    prompt = (
        f"{SYSTEM_PROMPT}\n\nGOAL: {goal}\n\nRecent actions taken:\n{history_text}\n\n"
        "Current screenshot is attached. What is the next single action?"
    )
    resp = requests.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "images": [screenshot_b64],
            "stream": False,
            "format": "json",
        },
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()
    return _extract_json(data.get("response", ""))


def ask_anthropic_for_next_action(goal: str, screenshot_b64: str, history: list) -> dict:
    """Optional paid alternative — only used if AI_PROVIDER=anthropic."""
    from anthropic import Anthropic
    client = Anthropic(api_key=ANTHROPIC_API_KEY)
    history_text = "\n".join(f"- {h}" for h in history[-10:]) or "(no actions yet)"
    response = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=300,
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": f"GOAL: {goal}\n\nRecent actions taken:\n{history_text}\n\nCurrent screenshot is attached. What is the next single action?"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": screenshot_b64}},
            ],
        }],
    )
    return _extract_json(response.content[0].text)


def ask_ai_for_next_action(goal: str, screenshot_b64: str, history: list) -> dict:
    if AI_PROVIDER == "anthropic":
        return ask_anthropic_for_next_action(goal, screenshot_b64, history)
    return ask_ollama_for_next_action(goal, screenshot_b64, history)


def check_ollama_ready():
    """Friendly check so a missing local model fails with a clear message,
    not a confusing stack trace, the very first time someone runs this."""
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        resp.raise_for_status()
        models = [m["name"].split(":")[0] for m in resp.json().get("models", [])]
        if OLLAMA_MODEL.split(":")[0] not in models:
            print(
                f"\n[!] Ollama is running but model '{OLLAMA_MODEL}' isn't pulled yet.\n"
                f"    Run:  ollama pull {OLLAMA_MODEL}\n"
            )
    except Exception:
        print(
            "\n[!] Couldn't reach Ollama at " + OLLAMA_URL + ".\n"
            "    Install it free from https://ollama.com/download, then run:\n"
            f"    ollama pull {OLLAMA_MODEL}\n"
            "    and make sure 'ollama serve' is running before starting this agent.\n"
        )


# ---------------------------------------------------------------------------
# Main task loop
# ---------------------------------------------------------------------------
async def run_task(task_id: str, instruction: str, send_event):
    ABORT.clear()

    # "replay:macro_name" -> use the cheap, deterministic recorded macro instead
    # of calling the AI for every step. Great for repetitive jobs.
    if instruction.strip().lower().startswith("replay:"):
        macro_name = instruction.split(":", 1)[1].strip()
        await send_event({"type": "started", "task_id": task_id, "message": f"Replaying macro '{macro_name}'"})
        try:
            record_replay.replay(macro_name)
            await send_event({"type": "done", "task_id": task_id, "message": f"Replayed macro '{macro_name}'."})
        except Exception as e:
            await send_event({"type": "error", "task_id": task_id, "message": f"Replay failed: {e}"})
        return

    history = []
    await send_event({"type": "started", "task_id": task_id, "message": f"Starting: {instruction}"})

    for step_num in range(1, MAX_STEPS_PER_TASK + 1):
        if ABORT.is_set():
            await send_event({"type": "error", "task_id": task_id, "message": "Aborted by user (Ctrl+Alt+Q)."})
            return

        screenshot = take_screenshot_b64()
        try:
            action = ask_ai_for_next_action(instruction, screenshot, history)
        except Exception as e:
            await send_event({"type": "error", "task_id": task_id, "message": f"AI decision error: {e}"})
            return

        kind = action.get("action")

        if kind == "ask_user":
            await send_event({"type": "ask_user", "task_id": task_id, "message": action["question"]})
            return  # wait for the human to respond via the mobile app / next instruction

        if kind == "done":
            await send_event({"type": "done", "task_id": task_id, "message": action.get("message", "Task complete.")})
            return

        try:
            execute_action(action)
            history.append(f"Step {step_num}: {kind} — {action.get('reason', '')}")
            await send_event({
                "type": "step",
                "task_id": task_id,
                "step": step_num,
                "action": kind,
                "message": action.get("reason", ""),
            })
        except Exception as e:
            await send_event({"type": "error", "task_id": task_id, "message": f"Action failed: {e}"})
            return

        time.sleep(STEP_DELAY_SECONDS)

    await send_event({"type": "error", "task_id": task_id, "message": "Stopped: max steps reached."})


# ---------------------------------------------------------------------------
# WebSocket connection to backend (receives tasks, sends live status)
# ---------------------------------------------------------------------------
async def main():
    print(f"AI provider: {AI_PROVIDER}" + (" (free, local)" if AI_PROVIDER == "ollama" else " (paid API)"))
    if AI_PROVIDER == "ollama":
        check_ollama_ready()
    elif AI_PROVIDER == "anthropic" and not ANTHROPIC_API_KEY:
        print("[!] AI_PROVIDER=anthropic but ANTHROPIC_API_KEY is not set in .env")

    uri = f"{BACKEND_WS_URL}?token={AGENT_TOKEN}&role=desktop"
    async with websockets.connect(uri) as ws:
        print("Desktop agent connected. Waiting for tasks...")

        async def send_event(event: dict):
            await ws.send(json.dumps(event))

        async for raw in ws:
            data = json.loads(raw)
            if data.get("type") == "new_task":
                await run_task(data["task_id"], data["instruction"], send_event)
            elif data.get("type") == "resume_task":
                # User answered a clarifying question from their phone — continue
                # the task by folding their answer into a fresh instruction.
                follow_up = f"(Continuing previous task. User answered: {data['answer']})"
                await run_task(data["task_id"], follow_up, send_event)


if __name__ == "__main__":
    asyncio.run(main())

