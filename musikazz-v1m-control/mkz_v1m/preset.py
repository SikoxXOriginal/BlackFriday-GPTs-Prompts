"""Preset (JSON) handling: ports, key overrides, macro bindings, layers."""
from __future__ import annotations

import copy
import json
from pathlib import Path

LAYERS = ("1", "2")
LED_MODES = ("flash", "toggle", "off")

EMPTY_PRESET: dict = {
    "name": "Neues Preset",
    "ports": {"ctrl_in": "", "ctrl_out": "", "daw_in": "", "daw_out": "", "extra_out": ""},
    "layer_modifier": "",        # control id that switches to layer 2 while held
    "key_overrides": {},         # control id -> learned MIDI key
    "bindings": {"1": {}, "2": {}},
}


def new_binding() -> dict:
    return {
        "label": "",
        "forward": False,        # also send original message to the DAW
        "led": "flash",
        "press": [],
        "release": [],
        "cw": [],
        "ccw": [],
        "fader_cc": {"enabled": False, "target": "extra", "channel": 0, "cc": 1},
    }


def binding_active(b: dict | None) -> bool:
    """True if the binding does something (otherwise the control is plain passthrough)."""
    if not b:
        return False
    if any(b.get(k) for k in ("press", "release", "cw", "ccw")):
        return True
    if b.get("fader_cc", {}).get("enabled"):
        return True
    return b.get("led") == "toggle"


def normalize(data: dict) -> dict:
    p = copy.deepcopy(EMPTY_PRESET)
    p.update({k: v for k, v in data.items() if k in p})
    p["ports"] = {**EMPTY_PRESET["ports"], **data.get("ports", {})}
    bindings = data.get("bindings", {})
    p["bindings"] = {}
    for layer in LAYERS:
        p["bindings"][layer] = {}
        for cid, b in bindings.get(layer, {}).items():
            nb = new_binding()
            nb.update(b)
            nb["fader_cc"] = {**new_binding()["fader_cc"], **b.get("fader_cc", {})}
            p["bindings"][layer][cid] = nb
    return p


def load(path: str | Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return normalize(json.load(f))


def save(preset: dict, path: str | Path) -> None:
    # drop empty bindings to keep files readable
    out = copy.deepcopy(preset)
    for layer in LAYERS:
        out["bindings"][layer] = {
            cid: b for cid, b in out["bindings"].get(layer, {}).items()
            if binding_active(b) or b.get("label") or b.get("forward")
        }
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
