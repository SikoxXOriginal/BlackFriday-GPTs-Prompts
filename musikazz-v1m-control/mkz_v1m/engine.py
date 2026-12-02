"""MIDI bridge between the V1-M and the DAW, with macro interception.

Signal flow (Windows ports are exclusive, so the DAW talks to virtual ports):

    V1-M ──► [ctrl_in]  Engine ──► [daw_out]  loopMIDI "MKZ to DAW"   ──► Fender Studio Pro
    V1-M ◄── [ctrl_out] Engine ◄── [daw_in]   loopMIDI "MKZ from DAW" ◄── Fender Studio Pro

Controls with an active macro binding are executed here and (unless
"forward" is set) never reach the DAW. Everything else passes through
untouched, so Mackie Control in the DAW keeps working 1:1.
"""
from __future__ import annotations

import threading
from typing import Callable

from . import layout as L
from .macros import MacroRunner
from .preset import EMPTY_PRESET, binding_active, normalize

EventFn = Callable[[str, object], None]

MCU_SYSEX_HEADER = [0x00, 0x00, 0x66, 0x14]  # Mackie Control main unit


class MidoBackend:
    """Thin wrapper so tests can swap in fake ports."""

    def __init__(self) -> None:
        import mido  # noqa: F401  (fail early with a clear error)
        self.mido = mido

    def inputs(self) -> list[str]:
        return list(dict.fromkeys(self.mido.get_input_names()))

    def outputs(self) -> list[str]:
        return list(dict.fromkeys(self.mido.get_output_names()))

    def open_input(self, name: str, callback):
        return self.mido.open_input(self._match(name, self.inputs()), callback=callback)

    def open_output(self, name: str):
        return self.mido.open_output(self._match(name, self.outputs()))

    @staticmethod
    def _match(name: str, available: list[str]) -> str:
        """Exact name, otherwise first port starting with it (Windows appends ' 1', ' 2' ...)."""
        if name in available:
            return name
        base = name.rsplit(" ", 1)[0] if name[-1:].isdigit() else name
        for a in available:
            if a.startswith(base):
                return a
        raise IOError(f"MIDI-Port nicht gefunden: {name}")


class Engine:
    def __init__(self, preset: dict | None = None, on_event: EventFn | None = None,
                 backend=None, runner: MacroRunner | None = None) -> None:
        self.on_event = on_event or (lambda kind, data: None)
        self.backend = backend
        self.preset = normalize(preset or EMPTY_PRESET)
        self._lock = threading.Lock()
        self.inputs: dict[str, object] = {}
        self.outputs: dict[str, object] = {}
        self.runner = runner or MacroRunner(self._send_raw, log=self.log)
        self.learn_target: str | None = None
        self.monitor_only = False             # True: forward nothing, run nothing
        self._mod_held = False
        self._active: dict[str, tuple[dict | None, bool]] = {}   # key -> (binding, forward)
        self._toggle_state: dict[str, bool] = {}
        self.key_to_cid: dict[str, str] = {}
        self.cid_to_key: dict[str, str] = {}
        self.rebuild_map()

    # ------------------------------------------------------------------ util
    def log(self, text: str) -> None:
        self.on_event("log", text)

    def rebuild_map(self) -> None:
        ov = self.preset.get("key_overrides", {})
        self.cid_to_key = {c.id: ov.get(c.id, c.key) for c in L.CONTROLS}
        self.key_to_cid = {}
        for cid, key in self.cid_to_key.items():
            self.key_to_cid.setdefault(key, cid)

    def set_preset(self, preset: dict) -> None:
        self.preset = normalize(preset)
        self._toggle_state.clear()
        self.rebuild_map()

    def binding(self, cid: str, layer: str = "1") -> dict | None:
        return self.preset["bindings"].get(layer, {}).get(cid)

    # ----------------------------------------------------------------- ports
    def connect(self) -> list[str]:
        """Open all configured ports. Returns list of error strings."""
        self.disconnect()
        if self.backend is None:
            self.backend = MidoBackend()
        ports = self.preset["ports"]
        errors: list[str] = []
        spec_in = {"ctrl_in": self.handle_controller, "daw_in": self.handle_daw}
        for role, cb in spec_in.items():
            if ports.get(role):
                try:
                    self.inputs[role] = self.backend.open_input(ports[role], cb)
                except Exception as e:
                    errors.append(f"{role}: {e}")
        for role in ("ctrl_out", "daw_out", "extra_out"):
            if ports.get(role):
                try:
                    self.outputs[role] = self.backend.open_output(ports[role])
                except Exception as e:
                    errors.append(f"{role}: {e}")
        if "ctrl_in" not in self.inputs:
            errors.append("Kein Controller-Eingang offen – V1-M wird nicht gelesen.")
        self.on_event("status", self.connected)
        return errors

    def disconnect(self) -> None:
        for p in list(self.inputs.values()) + list(self.outputs.values()):
            try:
                p.close()
            except Exception:
                pass
        self.inputs.clear()
        self.outputs.clear()
        self.on_event("status", False)

    @property
    def connected(self) -> bool:
        return "ctrl_in" in self.inputs

    def send(self, target: str, msg) -> None:
        role = {"daw": "daw_out", "controller": "ctrl_out", "extra": "extra_out"}[target]
        port = self.outputs.get(role)
        if port is None:
            return
        with self._lock:
            port.send(msg)
        self.on_event("out_" + target, msg)

    def _send_raw(self, target: str, data: list[int]) -> None:
        import mido
        if data and data[0] == 0xF0:
            msg = mido.Message("sysex", data=[b for b in data if b not in (0xF0, 0xF7)])
        else:
            msg = mido.Message.from_bytes(data)
        self.send(target, msg)

    # --------------------------------------------------------- controller in
    def handle_controller(self, msg) -> None:
        key = L.msg_key(msg)
        cid = self.key_to_cid.get(key) if key else None
        self.on_event("in", (msg, cid, key))

        if self.learn_target and key and msg.type != "note_off" and not L.is_release(msg):
            target, self.learn_target = self.learn_target, None
            self.preset["key_overrides"][target] = key
            self.rebuild_map()
            self.on_event("learned", (target, key))
            return

        if self.monitor_only or key is None:
            if not self.monitor_only:
                self.send("daw", msg)          # sysex etc. always passes
            return

        # Layer modifier (e.g. SHIFT or User A) is consumed by the engine
        mod = self.preset.get("layer_modifier")
        if mod and cid == mod and msg.type in ("note_on", "note_off"):
            self._mod_held = L.is_press(msg)
            self.on_event("layer", "2" if self._mod_held else "1")
            return

        if msg.type in ("note_on", "note_off"):
            self._handle_button(msg, key, cid)
        elif msg.type == "control_change":
            self._handle_encoder(msg, cid)
        elif msg.type == "pitchwheel":
            self._handle_fader(msg, cid)
        else:
            self.send("daw", msg)

    def _resolve(self, cid: str | None) -> dict | None:
        if cid is None:
            return None
        if self._mod_held:
            b = self.binding(cid, "2")
            if binding_active(b):
                return b
        b = self.binding(cid, "1")
        return b if binding_active(b) else None

    def _handle_button(self, msg, key: str, cid: str | None) -> None:
        if L.is_press(msg):
            b = self._resolve(cid)
            forward = b is None or b.get("forward", False)
            self._active[key] = (b, forward)
            if forward:
                self.send("daw", msg)
            if b:
                name = b.get("label") or cid
                self.runner.submit(name, b.get("press", []))
                self._led_press(msg, cid, b, forward)
                self.on_event("macro", (cid, name))
        else:
            b, forward = self._active.pop(key, (self._resolve(cid), None))
            if forward is None:
                forward = b is None or b.get("forward", False)
            if forward:
                self.send("daw", msg)
            if b:
                self.runner.submit(b.get("label") or cid, b.get("release", []))
                if b.get("led") == "flash" and not forward:
                    self._led(msg.channel, msg.note, False)

    def _led_press(self, msg, cid, b, forward) -> None:
        if forward:
            return
        mode = b.get("led", "flash")
        if mode == "flash":
            self._led(msg.channel, msg.note, True)
        elif mode == "toggle":
            state = not self._toggle_state.get(cid, False)
            self._toggle_state[cid] = state
            self._led(msg.channel, msg.note, state)

    def _led(self, channel: int, note: int, on: bool) -> None:
        import mido
        self.send("controller", mido.Message("note_on", channel=channel, note=note,
                                             velocity=127 if on else 0))

    def _handle_encoder(self, msg, cid: str | None) -> None:
        b = self._resolve(cid)
        if b is None or b.get("forward"):
            self.send("daw", msg)
        if b is None:
            return
        delta = L.decode_relative(msg.value)
        steps = b.get("cw" if delta > 0 else "ccw", [])
        for _ in range(min(abs(delta), 8)):
            self.runner.submit(b.get("label") or cid, steps)

    def _handle_fader(self, msg, cid: str | None) -> None:
        b = self._resolve(cid)
        if b is None or b.get("forward"):
            self.send("daw", msg)
        if b is None:
            return
        fc = b.get("fader_cc", {})
        if fc.get("enabled"):
            import mido
            value = max(0, min(127, (msg.pitch + 8192) >> 7))
            self.send(fc.get("target", "extra"),
                      mido.Message("control_change", channel=int(fc.get("channel", 0)),
                                   control=int(fc.get("cc", 1)), value=value))

    # ---------------------------------------------------------------- DAW in
    def handle_daw(self, msg) -> None:
        self.on_event("from_daw", msg)
        if self.monitor_only:
            return
        key = L.msg_key(msg)
        if key:
            cid = self.key_to_cid.get(key)
            b = self.binding(cid, "1") if cid else None
            # DAW must not fight our macro LEDs / remapped motor faders
            if binding_active(b) and not b.get("forward"):
                return
        self.send("controller", msg)

    # ------------------------------------------------- direct hardware access
    def set_led(self, cid: str, on: bool) -> None:
        key = self.cid_to_key.get(cid, "")
        if key.startswith("note:"):
            _, ch, note = key.split(":")
            self._led(int(ch), int(note), on)

    def all_leds(self, on: bool) -> None:
        for c in L.CONTROLS:
            if c.kind == L.BUTTON:
                self.set_led(c.id, on)

    def set_fader(self, cid: str, value14: int) -> None:
        """Move a motor fader. value14: 0..16383"""
        import mido
        key = self.cid_to_key.get(cid, "")
        if key.startswith("pb:"):
            ch = int(key.split(":")[1])
            self.send("controller", mido.Message("pitchwheel", channel=ch,
                                                 pitch=max(-8192, min(8191, value14 - 8192))))

    def set_ring(self, strip: int, position: int) -> None:
        """V-Pot LED ring (MCU CC 48-55), position 0..11."""
        import mido
        self.send("controller", mido.Message("control_change", channel=0, control=48 + strip,
                                             value=0x10 | max(0, min(11, position))))

    def lcd(self, line1: str, line2: str = "") -> None:
        """Write the 2x56 MCU scribble strip text."""
        import mido
        text = line1[:56].ljust(56) + line2[:56].ljust(56)
        data = MCU_SYSEX_HEADER + [0x12, 0x00] + [min(ord(c), 0x7F) for c in text]
        self.send("controller", mido.Message("sysex", data=data))
