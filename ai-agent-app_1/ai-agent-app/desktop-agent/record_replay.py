"""
Record & Replay — for repetitive tasks, this is cheaper and more reliable
than the AI loop in agent.py. You demonstrate the task once by hand; the
agent remembers every click, keystroke, and scroll; later you (or your
phone, via the "instruction" field "replay:<name>") trigger it to redo
the exact same steps. No coding, no AI calls per run.

USAGE
  Record a new macro:
      python record_replay.py record my_macro_name
      ... do the task on screen ...
      press Ctrl+Alt+S to stop recording

  Replay it:
      python record_replay.py replay my_macro_name

  List saved macros:
      python record_replay.py list

Macros are stored as JSON in ./macros/<name>.json so they're easy to
inspect, edit, or share between machines doing the same repetitive job.
"""

import sys
import json
import time
import os
from pathlib import Path

from pynput import mouse, keyboard
import pyautogui

MACROS_DIR = Path(__file__).parent / "macros"
MACROS_DIR.mkdir(exist_ok=True)

STOP_RECORDING = False


def _on_stop_hotkey():
    global STOP_RECORDING
    STOP_RECORDING = True


def record(name: str):
    print(f"Recording '{name}'. Do the task now. Press Ctrl+Alt+S to stop.")
    events = []
    start_time = time.time()

    def add_event(ev):
        ev["t"] = round(time.time() - start_time, 3)
        events.append(ev)

    def on_click(x, y, button, pressed):
        if pressed:
            add_event({"type": "click", "x": x, "y": y, "button": str(button)})

    def on_scroll(x, y, dx, dy):
        add_event({"type": "scroll", "x": x, "y": y, "dx": dx, "dy": dy})

    pressed_keys_buffer = []

    def on_press(key):
        try:
            k = key.char
        except AttributeError:
            k = f"<{key.name}>"
        add_event({"type": "keydown", "key": k})

    mouse_listener = mouse.Listener(on_click=on_click, on_scroll=on_scroll)
    keyboard_listener = keyboard.Listener(on_press=on_press)
    mouse_listener.start()
    keyboard_listener.start()

    hotkey_listener = keyboard.GlobalHotKeys({"<ctrl>+<alt>+s": _on_stop_hotkey})
    hotkey_listener.start()

    global STOP_RECORDING
    STOP_RECORDING = False
    while not STOP_RECORDING:
        time.sleep(0.1)

    mouse_listener.stop()
    keyboard_listener.stop()
    hotkey_listener.stop()

    out_path = MACROS_DIR / f"{name}.json"
    with open(out_path, "w") as f:
        json.dump(events, f, indent=2)
    print(f"Saved {len(events)} events to {out_path}")


def replay(name: str, speed: float = 1.0):
    path = MACROS_DIR / f"{name}.json"
    if not path.exists():
        print(f"No macro named '{name}' found in {MACROS_DIR}")
        return
    with open(path) as f:
        events = json.load(f)

    print(f"Replaying '{name}' ({len(events)} steps)...")
    last_t = 0
    for ev in events:
        wait = (ev["t"] - last_t) / speed
        if wait > 0:
            time.sleep(min(wait, 3))  # cap waits so a paused recording doesn't stall replay
        last_t = ev["t"]

        if ev["type"] == "click":
            pyautogui.click(ev["x"], ev["y"])
        elif ev["type"] == "scroll":
            pyautogui.scroll(ev["dy"] * 10, x=ev["x"], y=ev["y"])
        elif ev["type"] == "keydown":
            k = ev["key"]
            if k.startswith("<") and k.endswith(">"):
                special = k[1:-1]
                pyautogui.press(special)
            else:
                pyautogui.typewrite(k, interval=0.01)
    print("Replay complete.")


def list_macros():
    macros = sorted(p.stem for p in MACROS_DIR.glob("*.json"))
    if not macros:
        print("No macros recorded yet.")
    for m in macros:
        print(" -", m)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    cmd = sys.argv[1]
    if cmd == "record" and len(sys.argv) >= 3:
        record(sys.argv[2])
    elif cmd == "replay" and len(sys.argv) >= 3:
        replay(sys.argv[2])
    elif cmd == "list":
        list_macros()
    else:
        print(__doc__)
