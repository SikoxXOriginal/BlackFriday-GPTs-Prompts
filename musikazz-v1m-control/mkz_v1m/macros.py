"""Macro steps and the background runner that executes them.

A macro is a list of steps (plain dicts, JSON friendly):

    {"type": "hotkey", "value": "ctrl+shift+s"}   key combo
    {"type": "text",   "value": "Musikazz"}       type text
    {"type": "delay",  "ms": 150}                  wait
    {"type": "midi",   "target": "daw", "hex": "90 5E 7F"}   raw MIDI
                       target: daw | controller | extra
    {"type": "run",    "value": "notepad.exe"}     start program / command
    {"type": "url",    "value": "https://musikazz.com"}
"""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Callable

STEP_TYPES = ["hotkey", "text", "delay", "midi", "run", "url"]
STEP_LABELS = {
    "hotkey": "Tastenkombi",
    "text": "Text tippen",
    "delay": "Pause (ms)",
    "midi": "MIDI senden",
    "run": "Programm starten",
    "url": "URL öffnen",
}
MIDI_TARGETS = ["daw", "controller", "extra"]


def describe(step: dict) -> str:
    t = step.get("type", "?")
    if t == "delay":
        return f"[WAIT] {step.get('ms', 0)} ms"
    if t == "midi":
        return f"[MIDI] -> {step.get('target', 'daw')}: {step.get('hex', '')}"
    tag = {"hotkey": "[KEY] ", "text": "[TEXT]", "run": "[RUN] ", "url": "[URL] "}.get(t, "[?]")
    return f"{tag} {step.get('value', '')}"


def parse_hex(text: str) -> list[int]:
    """'90 5E 7F' / '0x90,0x5e,127' -> [144, 94, 127]."""
    out: list[int] = []
    for tok in text.replace(",", " ").split():
        tok = tok.strip()
        if not tok:
            continue
        if tok.lower().startswith("0x"):
            v = int(tok, 16)
        elif tok.isdigit() and len(tok) == 3:
            v = int(tok)          # decimal like 127
        else:
            v = int(tok, 16)
        if not 0 <= v <= 255:
            raise ValueError(f"Byte außerhalb 0–255: {tok}")
        out.append(v)
    return out


# --------------------------------------------------------------------------
# Keyboard output (pynput, imported lazily so the engine runs without it)
# --------------------------------------------------------------------------
_MOD_ALIASES = {
    "ctrl": "ctrl", "strg": "ctrl", "control": "ctrl",
    "shift": "shift", "umschalt": "shift",
    "alt": "alt", "altgr": "alt_gr",
    "win": "cmd", "cmd": "cmd", "super": "cmd", "meta": "cmd",
}
_KEY_ALIASES = {
    "return": "enter", "eingabe": "enter", "escape": "esc", "entf": "delete",
    "del": "delete", "einfg": "insert", "ins": "insert", "pos1": "home",
    "bildauf": "page_up", "pgup": "page_up", "pageup": "page_up",
    "bildab": "page_down", "pgdn": "page_down", "pagedown": "page_down",
    "leertaste": "space", "rueck": "backspace", "back": "backspace",
    "plus": "+", "minus": "-",
}


class KeyboardOut:
    def __init__(self) -> None:
        self._ctrl = None
        self._Key = None

    def _ensure(self):
        if self._ctrl is None:
            from pynput.keyboard import Controller, Key  # type: ignore
            self._ctrl, self._Key = Controller(), Key
        return self._ctrl, self._Key

    def _resolve(self, name: str):
        _, Key = self._ensure()
        n = name.strip().lower()
        n = _MOD_ALIASES.get(n, _KEY_ALIASES.get(n, n))
        if len(n) == 1:
            return n
        if hasattr(Key, n):
            return getattr(Key, n)
        raise ValueError(f"Unbekannte Taste: {name}")

    def hotkey(self, combo: str) -> None:
        ctrl, _ = self._ensure()
        # "ctrl+plus" style is supported via alias; a literal "+" key is "plus"
        parts = [p for p in combo.split("+") if p.strip()]
        keys = [self._resolve(p) for p in parts]
        for k in keys:
            ctrl.press(k)
        for k in reversed(keys):
            ctrl.release(k)

    def text(self, text: str) -> None:
        ctrl, _ = self._ensure()
        ctrl.type(text)


# --------------------------------------------------------------------------
class MacroRunner:
    """Executes macros sequentially on a worker thread (never blocks MIDI)."""

    def __init__(self, send_midi: Callable[[str, list[int]], None],
                 log: Callable[[str], None] = print,
                 keyboard: KeyboardOut | None = None) -> None:
        self.send_midi = send_midi
        self.log = log
        self.keyboard = keyboard or KeyboardOut()
        self._q: "queue.Queue[tuple[str, list[dict]] | None]" = queue.Queue()
        self._t = threading.Thread(target=self._loop, name="macro-runner", daemon=True)
        self._t.start()

    def submit(self, name: str, steps: list[dict]) -> None:
        if steps:
            self._q.put((name, list(steps)))

    def stop(self) -> None:
        self._q.put(None)

    def _loop(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                return
            name, steps = item
            for step in steps:
                try:
                    self.run_step(step)
                except Exception as e:  # keep the runner alive no matter what
                    self.log(f"[Macro {name}] Fehler in '{describe(step)}': {e}")
                    break

    def run_step(self, step: dict) -> None:
        t = step.get("type")
        if t == "hotkey":
            self.keyboard.hotkey(step["value"])
        elif t == "text":
            self.keyboard.text(step["value"])
        elif t == "delay":
            time.sleep(max(0, int(step.get("ms", 0))) / 1000.0)
        elif t == "midi":
            self.send_midi(step.get("target", "daw"), parse_hex(step.get("hex", "")))
        elif t == "run":
            if sys.platform == "win32":
                subprocess.Popen(step["value"], shell=True,
                                 creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
            else:
                subprocess.Popen(step["value"], shell=True)
        elif t == "url":
            webbrowser.open(step["value"])
        else:
            raise ValueError(f"Unbekannter Step-Typ: {t}")
