"""Engine tests with fake MIDI ports (no hardware needed):  python -m unittest"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mido  # noqa: E402

from mkz_v1m import preset as P  # noqa: E402
from mkz_v1m.engine import Engine  # noqa: E402
from mkz_v1m.macros import MacroRunner, parse_hex  # noqa: E402


class FakeOut:
    def __init__(self):
        self.sent = []

    def send(self, m):
        self.sent.append(m)

    def close(self):
        pass


class FakeBackend:
    def __init__(self):
        self.cb, self.outs = {}, {}

    def inputs(self):
        return ["V1-M", "MKZ from DAW"]

    def outputs(self):
        return ["V1-M", "MKZ to DAW", "MKZ Extra"]

    def open_input(self, name, callback):
        self.cb[name] = callback
        return FakeOut()

    def open_output(self, name):
        self.outs[name] = FakeOut()
        return self.outs[name]


class FakeKeys:
    def __init__(self):
        self.log = []

    def hotkey(self, c):
        self.log.append(("hotkey", c))

    def text(self, t):
        self.log.append(("text", t))


def note(n, v=127):
    return mido.Message("note_on", note=n, velocity=v)


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.keys = FakeKeys()
        self.be = FakeBackend()
        p = P.load(Path(__file__).resolve().parent.parent / "presets" / "fender_studio_pro.json")
        p["ports"] = {"ctrl_in": "V1-M", "ctrl_out": "V1-M", "daw_in": "MKZ from DAW",
                      "daw_out": "MKZ to DAW", "extra_out": "MKZ Extra"}
        p["layer_modifier"] = "SHIFT"
        self.events = []
        self.eng = Engine(p, on_event=lambda k, d: self.events.append((k, d)), backend=self.be,
                          runner=MacroRunner(lambda t, d: None, keyboard=self.keys))
        self.eng.runner.send_midi = self.eng._send_raw
        self.assertEqual(self.eng.connect(), [])
        self.daw = self.be.outs["MKZ to DAW"]
        self.ctrl = self.be.outs["V1-M"]
        self.extra = self.be.outs["MKZ Extra"]

    def tearDown(self):
        self.eng.runner.stop()

    def wait(self):
        time.sleep(0.15)

    def test_unbound_button_passes_through(self):
        self.eng.handle_controller(note(94))          # PLAY
        self.eng.handle_controller(note(94, 0))
        self.assertEqual([m.note for m in self.daw.sent], [94, 94])

    def test_macro_button_is_consumed_and_runs(self):
        self.eng.handle_controller(note(54))          # F1 -> ctrl+s
        self.eng.handle_controller(note(54, 0))
        self.wait()
        self.assertEqual(self.daw.sent, [])
        self.assertIn(("hotkey", "ctrl+s"), self.keys.log)
        self.assertEqual([m.velocity for m in self.ctrl.sent], [127, 0])   # flash LED

    def test_layer2_via_modifier(self):
        self.eng.handle_controller(note(70))          # SHIFT held
        self.eng.handle_controller(note(54))          # F1 layer 2 -> undo
        self.eng.handle_controller(note(54, 0))
        self.eng.handle_controller(note(70, 0))
        self.eng.handle_controller(note(55))          # F2 layer 1 -> f2
        self.wait()
        self.assertEqual(self.keys.log, [("hotkey", "ctrl+z"), ("hotkey", "f2")])
        self.assertEqual(self.daw.sent, [])           # modifier consumed

    def test_encoder_layer2(self):
        self.eng.handle_controller(note(70))
        self.eng.handle_controller(mido.Message("control_change", control=16, value=2))   # cw x2
        self.eng.handle_controller(mido.Message("control_change", control=16, value=0x41))  # ccw x1
        self.wait()
        self.assertEqual(self.keys.log, [("hotkey", "e"), ("hotkey", "e"), ("hotkey", "w")])

    def test_encoder_layer1_passthrough(self):
        self.eng.handle_controller(mido.Message("control_change", control=16, value=1))
        self.assertEqual(len(self.daw.sent), 1)

    def test_fader_to_cc_and_feedback_block(self):
        self.eng.preset["bindings"]["1"]["FADER_1"] = {**P.new_binding(),
            "fader_cc": {"enabled": True, "target": "extra", "channel": 0, "cc": 74}}
        self.eng.handle_controller(mido.Message("pitchwheel", channel=0, pitch=8191))
        self.assertEqual(self.daw.sent, [])
        self.assertEqual((self.extra.sent[0].control, self.extra.sent[0].value), (74, 127))
        # DAW tries to move fader 1 -> blocked; fader 2 -> passes
        self.eng.handle_daw(mido.Message("pitchwheel", channel=0, pitch=0))
        self.eng.handle_daw(mido.Message("pitchwheel", channel=1, pitch=0))
        self.assertEqual([m.channel for m in self.ctrl.sent], [1])

    def test_daw_feedback_passthrough_and_sysex(self):
        self.eng.handle_daw(note(94))                  # PLAY LED from DAW
        self.eng.handle_daw(mido.Message("sysex", data=[0, 0, 0x66, 0x14, 0x12, 0, 65]))
        self.assertEqual(len(self.ctrl.sent), 2)

    def test_learn_remaps_control(self):
        self.eng.learn_target = "MON_1"
        self.eng.handle_controller(note(120))
        self.assertEqual(self.eng.key_to_cid["note:0:120"], "MON_1")
        self.assertEqual(self.daw.sent, [])

    def test_toggle_led(self):
        self.eng.preset["bindings"]["1"]["USER_A"] = {**P.new_binding(), "led": "toggle"}
        for v in (127, 0, 127, 0):
            self.eng.handle_controller(note(102, v))
        self.assertEqual([m.velocity for m in self.ctrl.sent], [127, 0])

    def test_midi_macro_step(self):
        self.eng.runner.submit("t", [{"type": "midi", "target": "extra", "hex": "B0 07 64"}])
        self.wait()
        self.assertEqual(self.extra.sent[0].value, 100)

    def test_lcd_and_hardware(self):
        self.eng.lcd("HELLO", "WORLD")
        self.eng.set_fader("FADER_M", 16383)
        self.eng.set_led("PLAY", True)
        s = self.ctrl.sent
        self.assertEqual(s[0].type, "sysex")
        self.assertEqual(len(s[0].data), 6 + 112)
        self.assertEqual((s[1].channel, s[1].pitch), (8, 8191))
        self.assertEqual(s[2].note, 94)

    def test_parse_hex(self):
        self.assertEqual(parse_hex("90 5E 7F"), [0x90, 0x5E, 0x7F])
        self.assertEqual(parse_hex("0xB0,7,127"), [0xB0, 7, 127])


if __name__ == "__main__":
    unittest.main()
