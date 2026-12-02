"""Hardware layout of the iCON V1-M in Mackie Control (MCU) mode.

Every physical control has a stable ``id`` (used for macro bindings) and a
default MIDI ``key``.  Keys can be re-learned per preset, so if iCON's
firmware sends something different for a control, one click on
"MIDI Learn" fixes it without touching code.

Key format (see ``msg_key``):
    note:<channel>:<note>   buttons / fader touch
    cc:<channel>:<number>   encoders / jog wheel
    pb:<channel>            motor faders (14-bit pitch bend)
"""
from __future__ import annotations

from dataclasses import dataclass

BUTTON = "button"
KNOB = "knob"      # relative MCU encoder (V-Pot)
FADER = "fader"    # pitch bend, 14 bit
TOUCH = "touch"    # fader touch sensor (note on/off)
JOG = "jog"        # relative jog wheel


@dataclass(frozen=True)
class Control:
    id: str
    label: str
    kind: str
    key: str
    group: str
    col: int = 0
    row: int = 0


def msg_key(msg) -> str | None:
    """Turn a mido message into a control key, or None if not addressable."""
    t = msg.type
    if t in ("note_on", "note_off"):
        return f"note:{msg.channel}:{msg.note}"
    if t == "control_change":
        return f"cc:{msg.channel}:{msg.control}"
    if t == "pitchwheel":
        return f"pb:{msg.channel}"
    return None


def is_press(msg) -> bool:
    return msg.type == "note_on" and msg.velocity > 0


def is_release(msg) -> bool:
    return msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0)


def decode_relative(value: int) -> int:
    """MCU relative encoder: 1..63 clockwise, 65..127 counter-clockwise."""
    if value & 0x40:
        return -(value & 0x3F)
    return value & 0x3F


def _strip_controls() -> list[Control]:
    out: list[Control] = []
    for i in range(8):
        n = i + 1
        out += [
            Control(f"KNOB_{n}", f"CC {16 + i}", KNOB, f"cc:0:{16 + i}", "strip", i, 0),
            Control(f"MON_{n}", f"MON {n}", BUTTON, f"note:0:{32 + i}", "strip", i, 1),
            Control(f"REC_{n}", f"REC {n}", BUTTON, f"note:0:{0 + i}", "strip", i, 2),
            Control(f"SOLO_{n}", f"SOLO {n}", BUTTON, f"note:0:{8 + i}", "strip", i, 3),
            Control(f"MUTE_{n}", f"MUTE {n}", BUTTON, f"note:0:{16 + i}", "strip", i, 4),
            Control(f"SEL_{n}", f"SEL {n}", BUTTON, f"note:0:{24 + i}", "strip", i, 5),
            Control(f"FADER_{n}", f"PB {n}", FADER, f"pb:{i}", "strip", i, 6),
            Control(f"TOUCH_{n}", f"Touch {n}", TOUCH, f"note:0:{104 + i}", "strip", i, 7),
        ]
    out += [
        Control("FADER_M", "PB 9", FADER, "pb:8", "strip", 8, 6),
        Control("TOUCH_M", "TouchM", TOUCH, "note:0:112", "strip", 8, 7),
    ]
    return out


# (group title, [(id, label, note), ...]) – standard MCU note numbers
FUNCTION_GROUPS: list[tuple[str, list[tuple[str, str, int]]]] = [
    ("Transport", [
        ("REWIND", "<<", 91), ("FFWD", ">>", 92), ("STOP", "STOP", 93),
        ("PLAY", "PLAY", 94), ("RECORD", "REC", 95), ("CYCLE", "CYCLE", 86),
    ]),
    ("Bank / Kanal", [
        ("BANK_L", "<<8", 46), ("BANK_R", "8>>", 47),
        ("CH_L", "1<", 48), ("CH_R", ">1", 49),
        ("FLIP", "FLIP", 50), ("GLOBAL", "GLOBAL", 51),
    ]),
    ("Assign", [
        ("A_TRACK", "TRACK", 40), ("A_SEND", "SENDS", 41), ("A_PAN", "PAN", 42),
        ("A_PLUGIN", "PLUGINS", 43), ("A_EQ", "EQ", 44), ("A_INSTR", "INSTR", 45),
    ]),
    ("Function F1–F8", [(f"F{i}", f"F{i}", 53 + i) for i in range(1, 9)]),
    ("Modifier", [
        ("SHIFT", "SHIFT", 70), ("OPTION", "OPTION", 71),
        ("CONTROL", "CTRL", 72), ("ALT", "ALT", 73),
    ]),
    ("Automation", [
        ("AUTO_READ", "READ", 74), ("AUTO_WRITE", "WRITE", 75), ("AUTO_TRIM", "TRIM", 76),
        ("AUTO_TOUCH", "TOUCH", 77), ("AUTO_LATCH", "LATCH", 78), ("GROUP", "GROUP", 79),
    ]),
    ("Utility", [
        ("SAVE", "SAVE", 80), ("UNDO", "UNDO", 81), ("CANCEL", "CANCEL", 82),
        ("ENTER", "ENTER", 83), ("MARKER", "MARKER", 84), ("NUDGE", "NUDGE", 85),
        ("DROP", "DROP", 87), ("REPLACE", "REPLACE", 88), ("CLICK", "CLICK", 89),
        ("SOLO_CLR", "SOLO", 90),
    ]),
    ("Navigation", [
        ("UP", "UP", 96), ("DOWN", "DOWN", 97), ("LEFT", "LEFT", 98),
        ("RIGHT", "RIGHT", 99), ("ZOOM", "ZOOM", 100), ("SCRUB", "SCRUB", 101),
    ]),
    ("User / Pedal", [("USER_A", "User A", 102), ("USER_B", "User B", 103)]),
    ("Views", [
        ("V_MIDI", "MIDI", 62), ("V_INPUTS", "INPUTS", 63), ("V_AUDIO", "AUDIO", 64),
        ("V_INST", "INST", 65), ("V_AUX", "AUX", 66), ("V_BUSSES", "BUSSES", 67),
        ("V_OUTPUTS", "OUTPUTS", 68), ("V_USER", "USER", 69),
        ("NAME_VALUE", "NAME/VAL", 52), ("SMPTE_BEATS", "SMPTE/BEAT", 53),
    ]),
]


def _function_controls() -> list[Control]:
    out: list[Control] = []
    for g_idx, (group, items) in enumerate(FUNCTION_GROUPS):
        for i, (cid, label, note) in enumerate(items):
            out.append(Control(cid, label, BUTTON, f"note:0:{note}", group, i, g_idx))
    out.append(Control("JOG", "JOG", JOG, "cc:0:60", "Navigation", 6, 7))
    return out


CONTROLS: list[Control] = _strip_controls() + _function_controls()
CONTROLS_BY_ID: dict[str, Control] = {c.id: c for c in CONTROLS}
