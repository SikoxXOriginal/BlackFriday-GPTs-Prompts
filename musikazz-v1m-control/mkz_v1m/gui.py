"""Tkinter GUI – iMap-style editor for the iCON V1-M (Musikazz edition)."""
from __future__ import annotations

import json
import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import layout as L
from . import preset as P
from .engine import Engine
from .macros import MIDI_TARGETS, STEP_LABELS, STEP_TYPES, describe, parse_hex

APP_TITLE = "Musikazz V1-M Control"
BG = "#16181d"
PANEL = "#23262d"
PANEL2 = "#2c3038"
BTN = "#4a4f59"
BTN_FG = "#e6e6e6"
BOUND = "#f0a830"        # orange like iMap "Button Functions"
BOUND_FG = "#1a1a1a"
HIT = "#30d5ff"          # live press
SEL = "#ff3d6e"          # Musikazz accent / selected
LED_ON = "#ff4d4d"
MUTED = "#8a8f99"

SETTINGS_FILE = Path.home() / ".musikazz_v1m_control.json"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):            # PyInstaller
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


# =========================================================================
class StepEditor(tk.Toplevel):
    """Dialog to create / edit one macro step."""

    def __init__(self, master, step: dict | None = None):
        super().__init__(master)
        self.title("Macro-Step")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        self.transient(master)
        self.result: dict | None = None
        step = dict(step or {"type": "hotkey", "value": ""})

        self.type_var = tk.StringVar(value=step.get("type", "hotkey"))
        self.value_var = tk.StringVar(value=step.get("value", ""))
        self.ms_var = tk.IntVar(value=int(step.get("ms", 100)))
        self.target_var = tk.StringVar(value=step.get("target", "daw"))
        self.hex_var = tk.StringVar(value=step.get("hex", ""))
        self._capturing = False

        frm = tk.Frame(self, bg=PANEL, padx=14, pady=12)
        frm.pack(fill="both", expand=True)
        tk.Label(frm, text="Typ", bg=PANEL, fg=BTN_FG).grid(row=0, column=0, sticky="w")
        cb = ttk.Combobox(frm, state="readonly", width=28,
                          values=[f"{t} – {STEP_LABELS[t]}" for t in STEP_TYPES])
        cb.set(f"{self.type_var.get()} – {STEP_LABELS[self.type_var.get()]}")
        cb.grid(row=0, column=1, columnspan=2, sticky="we", pady=4)
        cb.bind("<<ComboboxSelected>>",
                lambda e: (self.type_var.set(cb.get().split(" ")[0]), self._layout()))

        self.body = tk.Frame(frm, bg=PANEL)
        self.body.grid(row=1, column=0, columnspan=3, sticky="we", pady=6)
        self.hint = tk.Label(frm, text="", bg=PANEL, fg=MUTED, justify="left", wraplength=360)
        self.hint.grid(row=2, column=0, columnspan=3, sticky="w")

        btns = tk.Frame(frm, bg=PANEL)
        btns.grid(row=3, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="Abbrechen", command=self.destroy).pack(side="right", padx=4)
        ttk.Button(btns, text="OK", command=self._ok).pack(side="right")
        self.bind("<KeyPress>", self._on_key)
        self._layout()
        self.grab_set()

    def _layout(self):
        for w in self.body.winfo_children():
            w.destroy()
        t = self.type_var.get()
        if t in ("hotkey", "text", "run", "url"):
            tk.Label(self.body, text="Wert", bg=PANEL, fg=BTN_FG).grid(row=0, column=0, sticky="w")
            self.entry = ttk.Entry(self.body, textvariable=self.value_var, width=34)
            self.entry.grid(row=0, column=1, sticky="we", padx=4)
            self.entry.focus_set()
            if t == "hotkey":
                self.cap_btn = ttk.Button(self.body, text="⏺ Aufnehmen", command=self._capture)
                self.cap_btn.grid(row=0, column=2)
        elif t == "delay":
            tk.Label(self.body, text="Millisekunden", bg=PANEL, fg=BTN_FG).grid(row=0, column=0)
            ttk.Spinbox(self.body, from_=0, to=60000, increment=10, width=10,
                        textvariable=self.ms_var).grid(row=0, column=1, sticky="w", padx=4)
        elif t == "midi":
            tk.Label(self.body, text="Ziel", bg=PANEL, fg=BTN_FG).grid(row=0, column=0, sticky="w")
            ttk.Combobox(self.body, state="readonly", values=MIDI_TARGETS, width=12,
                         textvariable=self.target_var).grid(row=0, column=1, sticky="w", padx=4)
            tk.Label(self.body, text="Bytes (hex)", bg=PANEL, fg=BTN_FG).grid(row=1, column=0, sticky="w")
            ttk.Entry(self.body, textvariable=self.hex_var, width=34).grid(row=1, column=1, padx=4, pady=4)
        hints = {
            "hotkey": "Beispiele: ctrl+s · ctrl+shift+e · alt+x · f3 · space · ctrl+plus\n"
                      "Oder 'Aufnehmen' klicken und die Kombi drücken. Geht an das aktive Fenster.",
            "text": "Wird Zeichen für Zeichen ins aktive Fenster getippt (z. B. Track-Namen).",
            "run": "Programm/Befehl, z. B.  notepad.exe  oder  \"C:\\Tools\\loudness.bat\"",
            "url": "z. B. https://musikazz.com",
            "delay": "Pause zwischen Steps – nötig, wenn Fenster/Dialoge erst aufgehen müssen.",
            "midi": "daw = an Fender Studio Pro · controller = an den V1-M · extra = 3. Port\n"
                    "Beispiel Note: 90 3C 7F · CC: B0 07 64 · SysEx: F0 ... F7",
        }
        self.hint.config(text=hints.get(t, ""))

    def _capture(self):
        self._capturing = True
        self.value_var.set("… Kombi drücken …")
        self.cap_btn.focus_set()

    def _on_key(self, e):
        if not self._capturing:
            if e.keysym == "Return":
                self._ok()
            elif e.keysym == "Escape":
                self.destroy()
            return
        ks = e.keysym
        if ks in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
                  "Meta_L", "Meta_R", "Super_L", "Super_R", "ISO_Level3_Shift"):
            return "break"
        mods = []
        if e.state & 0x4:
            mods.append("ctrl")
        if e.state & 0x20000 or (sys.platform != "win32" and e.state & 0x8):
            mods.append("alt")
        if e.state & 0x1:
            mods.append("shift")
        special = {"Return": "enter", "Escape": "esc", "Prior": "page_up", "Next": "page_down",
                   "BackSpace": "backspace", "Delete": "delete", "Insert": "insert",
                   "Home": "home", "End": "end", "Tab": "tab", "space": "space",
                   "Up": "up", "Down": "down", "Left": "left", "Right": "right",
                   "plus": "plus", "minus": "minus", "KP_Add": "plus", "KP_Subtract": "minus"}
        if ks in special:
            key = special[ks]
        elif len(ks) == 1:
            key = ks.lower()
        elif ks.startswith("F") and ks[1:].isdigit():
            key = ks.lower()
        elif e.char and e.char.isprintable():
            key = e.char
        else:
            key = ks.lower()
        self.value_var.set("+".join(mods + [key]))
        self._capturing = False
        return "break"

    def _ok(self):
        t = self.type_var.get()
        if t == "delay":
            step = {"type": t, "ms": int(self.ms_var.get())}
        elif t == "midi":
            try:
                parse_hex(self.hex_var.get())
            except ValueError as e:
                messagebox.showerror("MIDI", str(e), parent=self)
                return
            step = {"type": t, "target": self.target_var.get(), "hex": self.hex_var.get().strip()}
        else:
            v = self.value_var.get().strip()
            if not v or v.startswith("…"):
                messagebox.showerror("Step", "Wert fehlt.", parent=self)
                return
            step = {"type": t, "value": v}
        self.result = step
        self.destroy()


# =========================================================================
class StepList(tk.Frame):
    """Listbox + toolbar that edits a list of steps in place."""

    def __init__(self, master, title: str, on_change):
        super().__init__(master, bg=PANEL)
        self.steps: list[dict] = []
        self.on_change = on_change
        tk.Label(self, text=title, bg=PANEL, fg=BOUND, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self.lb = tk.Listbox(self, height=6, bg=PANEL2, fg=BTN_FG, selectbackground=SEL,
                             highlightthickness=0, relief="flat", activestyle="none",
                             font=("Consolas", 9))
        self.lb.pack(fill="both", expand=True, pady=2)
        self.lb.bind("<Double-Button-1>", lambda e: self.edit())
        bar = tk.Frame(self, bg=PANEL)
        bar.pack(fill="x")
        for txt, cmd in (("+ Step", self.add), ("Bearb.", self.edit), ("Löschen", self.delete),
                         ("▲", lambda: self.move(-1)), ("▼", lambda: self.move(1))):
            ttk.Button(bar, text=txt, command=cmd, width=7 if len(txt) > 1 else 3).pack(side="left", padx=1)

    def load(self, steps: list[dict]):
        self.steps = steps            # same list object as in the preset → edits apply live
        self.refresh()

    def refresh(self):
        self.lb.delete(0, "end")
        for s in self.steps:
            self.lb.insert("end", describe(s))

    def _sel(self) -> int | None:
        s = self.lb.curselection()
        return s[0] if s else None

    def add(self):
        d = StepEditor(self.winfo_toplevel())
        self.wait_window(d)
        if d.result:
            i = self._sel()
            self.steps.insert(len(self.steps) if i is None else i + 1, d.result)
            self.refresh()
            self.on_change()

    def edit(self):
        i = self._sel()
        if i is None:
            return
        d = StepEditor(self.winfo_toplevel(), self.steps[i])
        self.wait_window(d)
        if d.result:
            self.steps[i] = d.result
            self.refresh()
            self.lb.selection_set(i)
            self.on_change()

    def delete(self):
        i = self._sel()
        if i is not None:
            del self.steps[i]
            self.refresh()
            self.on_change()

    def move(self, d: int):
        i = self._sel()
        if i is None or not 0 <= i + d < len(self.steps):
            return
        self.steps[i], self.steps[i + d] = self.steps[i + d], self.steps[i]
        self.refresh()
        self.lb.selection_set(i + d)
        self.on_change()


# =========================================================================
class App(tk.Tk):
    def __init__(self, backend=None):
        super().__init__()
        self.title(APP_TITLE)
        self.configure(bg=BG)
        self.geometry("1480x900")
        self.minsize(1280, 820)
        self._style()

        self.events: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.settings = self._load_settings()
        self.preset_path: Path | None = None
        self.preset = P.normalize(P.EMPTY_PRESET)
        self.engine = Engine(self.preset, on_event=lambda k, d: self.events.put((k, d)),
                             backend=backend)
        self.widgets: dict[str, tk.Widget] = {}
        self.led_state: dict[str, bool] = {}
        self.selected: str | None = None
        self.edit_layer = tk.StringVar(value="1")
        self.dirty = False
        self._fader_lock: set[str] = set()

        self._build_topbar()
        self._build_bottombar()
        self._build_body()

        last = self.settings.get("last_preset")
        default = app_dir() / "presets" / "fender_studio_pro.json"
        for cand in (last, default):
            if cand and Path(cand).exists():
                self._open_preset(Path(cand))
                break
        self._refresh_ports()
        self.select("F1")
        self.after(15, self._pump)
        self.protocol("WM_DELETE_WINDOW", self._quit)
        if self.settings.get("autoconnect") and self.preset["ports"].get("ctrl_in"):
            self.after(300, self.connect)

    # ------------------------------------------------------------- styling
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure(".", background=PANEL, foreground=BTN_FG, fieldbackground=PANEL2,
                     bordercolor=BG, lightcolor=PANEL, darkcolor=PANEL, font=("Segoe UI", 9))
        st.configure("TButton", background=BTN, foreground=BTN_FG, padding=(6, 3))
        st.map("TButton", background=[("active", SEL)])
        st.configure("Accent.TButton", background=SEL, foreground="white")
        st.configure("TNotebook", background=BG, borderwidth=0)
        st.configure("TNotebook.Tab", background=PANEL2, foreground=BTN_FG, padding=(14, 5))
        st.map("TNotebook.Tab", background=[("selected", BOUND)], foreground=[("selected", BOUND_FG)])
        st.configure("TCombobox", fieldbackground=PANEL2, background=BTN, foreground=BTN_FG,
                     arrowcolor=BTN_FG)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL2)], foreground=[("readonly", BTN_FG)])
        st.configure("TCheckbutton", background=PANEL, foreground=BTN_FG)
        st.configure("TRadiobutton", background=PANEL, foreground=BTN_FG)
        st.configure("TLabelframe", background=PANEL, bordercolor=BTN)
        st.configure("TLabelframe.Label", background=PANEL, foreground=BOUND)
        self.option_add("*TCombobox*Listbox.background", PANEL2)
        self.option_add("*TCombobox*Listbox.foreground", BTN_FG)

    # -------------------------------------------------------------- top bar
    def _build_topbar(self):
        top = tk.Frame(self, bg=BG, padx=12, pady=8)
        top.pack(fill="x")
        logo = tk.Frame(top, bg=BG)
        logo.pack(side="left", padx=(0, 20))
        tk.Label(logo, text="MUSIKAZZ", bg=BG, fg=SEL, font=("Segoe UI Black", 18, "bold")).pack(anchor="w")
        tk.Label(logo, text="V1-M CONTROL  //  Macro Engine", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w")

        ports = tk.Frame(top, bg=BG)
        ports.pack(side="left", fill="x", expand=True)
        self.port_vars: dict[str, tk.StringVar] = {}
        self.port_boxes: dict[str, ttk.Combobox] = {}
        spec = [("ctrl_in", "V1-M IN", 0, 0), ("ctrl_out", "V1-M OUT", 1, 0),
                ("daw_out", "→ DAW (loopMIDI)", 0, 2), ("daw_in", "← DAW (loopMIDI)", 1, 2),
                ("extra_out", "Extra OUT", 0, 4)]
        for role, label, r, c in spec:
            tk.Label(ports, text=label, bg=BG, fg=MUTED).grid(row=r, column=c, sticky="e", padx=(8, 4))
            v = tk.StringVar()
            cb = ttk.Combobox(ports, textvariable=v, width=26, state="readonly")
            cb.grid(row=r, column=c + 1, sticky="w", pady=2)
            self.port_vars[role], self.port_boxes[role] = v, cb
        ttk.Button(ports, text="⟳ Ports", command=self._refresh_ports).grid(row=1, column=4, columnspan=1, padx=8)

        right = tk.Frame(top, bg=BG)
        right.pack(side="right")
        self.conn_btn = ttk.Button(right, text="● VERBINDEN", style="Accent.TButton", command=self.toggle_connect)
        self.conn_btn.pack(side="top", fill="x")
        self.status = tk.Label(right, text="getrennt", bg=BG, fg=MUTED)
        self.status.pack(side="top", pady=(4, 0))
        self.layer_lbl = tk.Label(right, text="LAYER 1", bg=BG, fg=HIT, font=("Segoe UI", 9, "bold"))
        self.layer_lbl.pack(side="top")

    # ---------------------------------------------------------------- body
    def _build_body(self):
        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12)
        # editor first so the notebook can't squeeze it
        self.editor = tk.Frame(body, bg=PANEL, width=420, padx=12, pady=10)
        self.editor.pack(side="right", fill="y", padx=(10, 0))
        self.editor.pack_propagate(False)
        self.nb = ttk.Notebook(body)
        self.nb.pack(side="left", fill="both", expand=True)

        self._build_mixer_tab()
        self._build_function_tab()
        self._build_monitor_tab()
        self._build_hardware_tab()
        self._build_editor()

    def _ctl_button(self, parent, cid: str, text: str, width=7, height=1) -> tk.Button:
        b = tk.Button(parent, text=text, width=width, height=height, bg=BTN, fg=BTN_FG,
                      activebackground=SEL, activeforeground="white", relief="flat",
                      bd=0, highlightthickness=2, highlightbackground=BG,
                      font=("Segoe UI", 8, "bold"), command=lambda: self.select(cid))
        self.widgets[cid] = b
        return b

    def _build_mixer_tab(self):
        tab = tk.Frame(self.nb, bg=PANEL, padx=14, pady=12)
        self.nb.add(tab, text="  MIXER  ")
        grid = tk.Frame(tab, bg="#1d2026", padx=12, pady=10)
        grid.pack(anchor="nw")
        self.fader_scales: dict[str, tk.Scale] = {}
        for c in L.CONTROLS:
            if c.group != "strip":
                continue
            col = c.col
            if c.kind == L.KNOB:
                b = self._ctl_button(grid, c.id, f"{c.label}\n◉", width=6, height=2)
                b.configure(font=("Segoe UI", 8))
                b.grid(row=0, column=col, padx=5, pady=(0, 6))
            elif c.kind == L.BUTTON:
                self._ctl_button(grid, c.id, c.label).grid(row=c.row, column=col, padx=5, pady=3)
            elif c.kind == L.FADER:
                f = tk.Frame(grid, bg="#1d2026")
                f.grid(row=6, column=col, padx=5, pady=(14, 2))
                self._ctl_button(f, c.id, c.label, width=6).pack()
                s = tk.Scale(f, from_=16383, to=0, orient="vertical", showvalue=False,
                             length=210, width=26, sliderlength=36, bg=BTN, fg=BTN_FG,
                             troughcolor="#0e0f12", highlightthickness=0, bd=0,
                             activebackground=HIT, sliderrelief="flat",
                             command=lambda v, cid=c.id: self._gui_fader(cid, v))
                s.pack(pady=4)
                self.fader_scales[c.id] = s
            elif c.kind == L.TOUCH:
                self._ctl_button(grid, c.id, c.label, width=6).grid(row=7, column=col, padx=5, pady=2)
        tk.Label(tab, text="Klick = Control auswählen & Macro bauen · Orange = Macro aktiv · "
                           "Cyan = live gedrückt · roter Text = LED an · Fader ziehen = Motorfader bewegen",
                 bg=PANEL, fg=MUTED).pack(anchor="w", pady=(10, 0))

    def _build_function_tab(self):
        tab = tk.Frame(self.nb, bg=PANEL, padx=14, pady=12)
        self.nb.add(tab, text="  FUNKTIONEN  ")
        by_group: dict[str, list[L.Control]] = {}
        for c in L.CONTROLS:
            if c.group != "strip":
                by_group.setdefault(c.group, []).append(c)
        for i, (group, _) in enumerate(L.FUNCTION_GROUPS):
            lf = ttk.Labelframe(tab, text=group, padding=6)
            lf.grid(row=i // 2, column=i % 2, sticky="nwe", padx=6, pady=5)
            for j, c in enumerate(by_group.get(group, [])):
                self._ctl_button(lf, c.id, c.label, width=8).grid(row=j // 5, column=j % 5, padx=2, pady=2)

    def _build_monitor_tab(self):
        tab = tk.Frame(self.nb, bg=PANEL, padx=10, pady=10)
        self.nb.add(tab, text="  MIDI MONITOR  ")
        bar = tk.Frame(tab, bg=PANEL)
        bar.pack(fill="x")
        self.mon_flags = {k: tk.BooleanVar(value=v) for k, v in
                          (("in", True), ("out_daw", False), ("from_daw", False),
                           ("out_controller", True), ("out_extra", True), ("log", True))}
        names = {"in": "V1-M ▶", "out_daw": "▶ DAW", "from_daw": "DAW ▶ (viel Traffic)",
                 "out_controller": "▶ V1-M", "out_extra": "▶ Extra", "log": "Log"}
        for k, v in self.mon_flags.items():
            ttk.Checkbutton(bar, text=names[k], variable=v).pack(side="left", padx=4)
        ttk.Button(bar, text="Leeren", command=lambda: self.mon.delete("1.0", "end")).pack(side="right")
        self.mon = tk.Text(tab, bg="#0e0f12", fg="#9fe8a0", insertbackground=BTN_FG,
                           font=("Consolas", 9), relief="flat")
        self.mon.pack(fill="both", expand=True, pady=6)
        for tag, col in (("in", HIT), ("out_daw", "#9fe8a0"), ("from_daw", MUTED),
                         ("out_controller", BOUND), ("out_extra", "#c58bff"), ("log", SEL)):
            self.mon.tag_configure(tag, foreground=col)

    def _build_hardware_tab(self):
        tab = tk.Frame(self.nb, bg=PANEL, padx=14, pady=12)
        self.nb.add(tab, text="  HARDWARE / TEST  ")
        led = ttk.Labelframe(tab, text="LEDs", padding=8)
        led.pack(fill="x", pady=4)
        ttk.Button(led, text="Alle AN", command=lambda: self.engine.all_leds(True)).pack(side="left", padx=3)
        ttk.Button(led, text="Alle AUS", command=lambda: self.engine.all_leds(False)).pack(side="left", padx=3)
        ttk.Button(led, text="Lauflicht", command=self._led_chase).pack(side="left", padx=3)
        ttk.Button(led, text="Auswahl AN", command=lambda: self.selected and self.engine.set_led(self.selected, True)).pack(side="left", padx=3)
        ttk.Button(led, text="Auswahl AUS", command=lambda: self.selected and self.engine.set_led(self.selected, False)).pack(side="left", padx=3)

        fad = ttk.Labelframe(tab, text="Motorfader & V-Pot Ringe", padding=8)
        fad.pack(fill="x", pady=4)
        ttk.Button(fad, text="Fader Sweep", command=self._fader_sweep).pack(side="left", padx=3)
        ttk.Button(fad, text="Alle auf 0", command=lambda: self._all_faders(0)).pack(side="left", padx=3)
        ttk.Button(fad, text="Alle auf ~0 dB", command=lambda: self._all_faders(12650)).pack(side="left", padx=3)
        ttk.Button(fad, text="Ring Test", command=self._ring_test).pack(side="left", padx=3)

        lcd = ttk.Labelframe(tab, text="Display (MCU Scribble Strip, 2 × 56 Zeichen)", padding=8)
        lcd.pack(fill="x", pady=4)
        self.lcd1 = tk.StringVar(value=" MUSIKAZZ   STUDIO   V1-M     MACRO    ENGINE   ONLINE  ")
        self.lcd2 = tk.StringVar(value="  KICK    808     SNARE    HATS     VOX     FX      BUS")
        ttk.Entry(lcd, textvariable=self.lcd1, width=64, font=("Consolas", 9)).pack(fill="x", pady=1)
        ttk.Entry(lcd, textvariable=self.lcd2, width=64, font=("Consolas", 9)).pack(fill="x", pady=1)
        ttk.Button(lcd, text="An Display senden",
                   command=lambda: self.engine.lcd(self.lcd1.get(), self.lcd2.get())).pack(anchor="w", pady=3)

        raw = ttk.Labelframe(tab, text="Raw MIDI senden (voller Zugriff)", padding=8)
        raw.pack(fill="x", pady=4)
        self.raw_hex = tk.StringVar(value="90 5E 7F")
        self.raw_target = tk.StringVar(value="controller")
        ttk.Entry(raw, textvariable=self.raw_hex, width=40, font=("Consolas", 9)).pack(side="left")
        ttk.Combobox(raw, values=MIDI_TARGETS, textvariable=self.raw_target, width=11,
                     state="readonly").pack(side="left", padx=4)
        ttk.Button(raw, text="Senden", command=self._send_raw).pack(side="left")

        mode = ttk.Labelframe(tab, text="Engine", padding=8)
        mode.pack(fill="x", pady=4)
        self.monitor_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(mode, text="Nur Monitor (Bridge + Macros pausiert)", variable=self.monitor_only,
                        command=lambda: setattr(self.engine, "monitor_only", self.monitor_only.get())
                        ).pack(anchor="w")
        self.autoconnect = tk.BooleanVar(value=bool(self.settings.get("autoconnect")))
        ttk.Checkbutton(mode, text="Beim Start automatisch verbinden", variable=self.autoconnect,
                        command=self._save_settings).pack(anchor="w")

    # -------------------------------------------------------------- editor
    def _build_editor(self):
        e = self.editor
        self.ed_title = tk.Label(e, text="—", bg=PANEL, fg="white", font=("Segoe UI", 16, "bold"))
        self.ed_title.pack(anchor="w")
        self.ed_key = tk.Label(e, text="", bg=PANEL, fg=MUTED, font=("Consolas", 9))
        self.ed_key.pack(anchor="w")
        row = tk.Frame(e, bg=PANEL)
        row.pack(fill="x", pady=6)
        self.learn_btn = ttk.Button(row, text="🎯 MIDI Learn", command=self._learn)
        self.learn_btn.pack(side="left")
        ttk.Button(row, text="Standard-Note", command=self._reset_key).pack(side="left", padx=4)

        lrow = tk.Frame(e, bg=PANEL)
        lrow.pack(fill="x", pady=(4, 2))
        tk.Label(lrow, text="Layer:", bg=PANEL, fg=BTN_FG).pack(side="left")
        for lay, txt in (("1", "1 (normal)"), ("2", "2 (Modifier gehalten)")):
            ttk.Radiobutton(lrow, text=txt, value=lay, variable=self.edit_layer,
                            command=self._load_editor).pack(side="left", padx=4)

        form = tk.Frame(e, bg=PANEL)
        form.pack(fill="x", pady=4)
        tk.Label(form, text="Name", bg=PANEL, fg=BTN_FG).grid(row=0, column=0, sticky="w")
        self.ed_name = tk.StringVar()
        ent = ttk.Entry(form, textvariable=self.ed_name, width=30)
        ent.grid(row=0, column=1, sticky="we", padx=4, pady=2)
        ent.bind("<KeyRelease>", lambda ev: self._edit_field("label", self.ed_name.get()))
        tk.Label(form, text="LED", bg=PANEL, fg=BTN_FG).grid(row=1, column=0, sticky="w")
        self.ed_led = ttk.Combobox(form, values=P.LED_MODES, state="readonly", width=10)
        self.ed_led.grid(row=1, column=1, sticky="w", padx=4, pady=2)
        self.ed_led.bind("<<ComboboxSelected>>", lambda ev: self._edit_field("led", self.ed_led.get()))
        self.ed_fwd = tk.BooleanVar()
        ttk.Checkbutton(form, text="Original zusätzlich an DAW senden",
                        variable=self.ed_fwd,
                        command=lambda: self._edit_field("forward", self.ed_fwd.get())
                        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=2)

        self.ed_dyn = tk.Frame(e, bg=PANEL)
        self.ed_dyn.pack(fill="both", expand=True, pady=4)
        self.list_a = StepList(self.ed_dyn, "", self._changed)
        self.list_b = StepList(self.ed_dyn, "", self._changed)
        self.fader_frame = tk.Frame(self.ed_dyn, bg=PANEL)
        self._build_fader_form()

        bot = tk.Frame(e, bg=PANEL)
        bot.pack(fill="x", side="bottom")
        ttk.Button(bot, text="▶ Macro testen", style="Accent.TButton", command=self._test_macro).pack(side="left")
        ttk.Button(bot, text="Binding löschen", command=self._clear_binding).pack(side="right")

    def _build_fader_form(self):
        f = self.fader_frame
        self.fc_on = tk.BooleanVar()
        self.fc_target = tk.StringVar(value="extra")
        self.fc_ch = tk.IntVar(value=1)
        self.fc_cc = tk.IntVar(value=1)
        tk.Label(f, text="Fader → MIDI CC (z. B. Plugin-Parameter per MIDI Learn)",
                 bg=PANEL, fg=BOUND, font=("Segoe UI", 9, "bold"), wraplength=360,
                 justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(f, text="Aktiv (Fader geht NICHT mehr an DAW-Mackie)", variable=self.fc_on,
                        command=self._fader_form_changed).grid(row=1, column=0, columnspan=2, sticky="w", pady=3)
        for r, (lbl, w) in enumerate((
                ("Ziel", ttk.Combobox(f, values=MIDI_TARGETS, textvariable=self.fc_target,
                                      width=11, state="readonly")),
                ("MIDI-Kanal (1-16)", ttk.Spinbox(f, from_=1, to=16, textvariable=self.fc_ch, width=6)),
                ("CC-Nummer", ttk.Spinbox(f, from_=0, to=127, textvariable=self.fc_cc, width=6)),
        ), start=2):
            tk.Label(f, text=lbl, bg=PANEL, fg=BTN_FG).grid(row=r, column=0, sticky="w", pady=2)
            w.grid(row=r, column=1, sticky="w", padx=4)
            for ev in ("<<ComboboxSelected>>", "<KeyRelease>", "<<Increment>>", "<<Decrement>>", "<FocusOut>"):
                w.bind(ev, lambda e: self.after(1, self._fader_form_changed))

    # ------------------------------------------------------------ selection
    def select(self, cid: str):
        prev, self.selected = self.selected, cid
        if prev:
            self._paint(prev)
        self._paint(cid)
        self._load_editor()

    def _binding(self, create=False) -> dict | None:
        if not self.selected:
            return None
        layer = self.preset["bindings"].setdefault(self.edit_layer.get(), {})
        b = layer.get(self.selected)
        if b is None and create:
            b = layer[self.selected] = P.new_binding()
        return b

    def _load_editor(self):
        cid = self.selected
        if not cid:
            return
        c = L.CONTROLS_BY_ID[cid]
        b = self._binding(create=True)
        self.ed_title.config(text=f"{c.label}   ·   {cid}")
        self.ed_key.config(text=f"MIDI: {self.engine.cid_to_key.get(cid)}   ·   Typ: {c.kind}")
        self.ed_name.set(b.get("label", ""))
        self.ed_led.set(b.get("led", "flash"))
        self.ed_fwd.set(bool(b.get("forward")))
        for w in (self.list_a, self.list_b, self.fader_frame):
            w.pack_forget()
        if c.kind in (L.BUTTON, L.TOUCH):
            self._title(self.list_a, "BEI DRUCK")
            self._title(self.list_b, "BEIM LOSLASSEN")
            self.list_a.load(b["press"])
            self.list_b.load(b["release"])
            self.list_a.pack(fill="both", expand=True, pady=4)
            self.list_b.pack(fill="both", expand=True, pady=4)
        elif c.kind in (L.KNOB, L.JOG):
            self._title(self.list_a, "RECHTS DREHEN (CW) – pro Raste")
            self._title(self.list_b, "LINKS DREHEN (CCW) – pro Raste")
            self.list_a.load(b["cw"])
            self.list_b.load(b["ccw"])
            self.list_a.pack(fill="both", expand=True, pady=4)
            self.list_b.pack(fill="both", expand=True, pady=4)
        elif c.kind == L.FADER:
            fc = b["fader_cc"]
            self.fc_on.set(bool(fc.get("enabled")))
            self.fc_target.set(fc.get("target", "extra"))
            self.fc_ch.set(int(fc.get("channel", 0)) + 1)
            self.fc_cc.set(int(fc.get("cc", 1)))
            self.fader_frame.pack(fill="x", pady=4)

    @staticmethod
    def _title(sl: StepList, text: str):
        sl.winfo_children()[0].config(text=text)

    def _edit_field(self, field: str, value):
        b = self._binding(create=True)
        b[field] = value
        self._changed()

    def _fader_form_changed(self):
        b = self._binding(create=True)
        try:
            b["fader_cc"] = {"enabled": self.fc_on.get(), "target": self.fc_target.get(),
                             "channel": max(0, min(15, int(self.fc_ch.get()) - 1)),
                             "cc": max(0, min(127, int(self.fc_cc.get())))}
        except (tk.TclError, ValueError):
            return
        self._changed()

    def _changed(self):
        self.dirty = True
        self.engine.set_preset(self.preset)
        # engine.normalize copies – keep GUI and engine on the same dict
        self.engine.preset = self.preset
        if self.selected:
            self._paint(self.selected)
        self._update_title()

    def _paint(self, cid: str, hit=False):
        w = self.widgets.get(cid)
        if w is None:
            return
        lay = self.edit_layer.get()
        bound = P.binding_active(self.preset["bindings"].get(lay, {}).get(cid))
        bg = HIT if hit else (BOUND if bound else BTN)
        fg = BOUND_FG if (bound and not hit) else BTN_FG
        if self.led_state.get(cid):
            fg = LED_ON
        b = self.preset["bindings"].get(lay, {}).get(cid) or {}
        c = L.CONTROLS_BY_ID[cid]
        text = b.get("label") or c.label
        if c.kind == L.KNOB:
            text = f"{text}\n◉"
        w.configure(bg=bg, fg=fg, text=text[:14] if c.kind != L.KNOB else text,
                    highlightbackground=SEL if cid == self.selected else BG)

    def _repaint_all(self):
        for cid in self.widgets:
            self._paint(cid)

    # ---------------------------------------------------------- actions
    def _learn(self):
        if not self.engine.connected:
            messagebox.showinfo("MIDI Learn", "Erst verbinden, dann Learn.")
            return
        self.engine.learn_target = self.selected
        self.learn_btn.config(text="… Control am V1-M bewegen …")

    def _reset_key(self):
        if self.selected:
            self.preset["key_overrides"].pop(self.selected, None)
            self._changed()
            self._load_editor()

    def _clear_binding(self):
        if self.selected:
            self.preset["bindings"].get(self.edit_layer.get(), {}).pop(self.selected, None)
            self._changed()
            self._load_editor()

    def _test_macro(self):
        b = self._binding()
        if not b:
            return
        c = L.CONTROLS_BY_ID[self.selected]
        steps = b["cw"] if c.kind in (L.KNOB, L.JOG) else b["press"]
        if steps:
            self.log("Test in 2 s – jetzt das Zielfenster (Fender Studio Pro) anklicken!")
            self.after(2000, lambda: self.engine.runner.submit(b.get("label") or self.selected, steps))

    def _gui_fader(self, cid: str, value):
        if cid in self._fader_lock:
            return
        self.engine.set_fader(cid, int(float(value)))

    def _set_scale(self, cid: str, value14: int):
        s = self.fader_scales.get(cid)
        if s is not None:
            self._fader_lock.add(cid)
            s.set(value14)
            self.after(60, lambda: self._fader_lock.discard(cid))

    def _led_chase(self):
        ids = [c.id for c in L.CONTROLS if c.kind == L.BUTTON]
        for i, cid in enumerate(ids):
            self.after(i * 25, lambda cid=cid: self.engine.set_led(cid, True))
            self.after(i * 25 + 180, lambda cid=cid: self.engine.set_led(cid, False))

    def _all_faders(self, v: int):
        for cid in self.fader_scales:
            self.engine.set_fader(cid, v)
            self._set_scale(cid, v)

    def _fader_sweep(self):
        seq = list(range(0, 16384, 1024)) + [16383] + list(range(16383, -1, -1024)) + [0]
        for i, v in enumerate(seq):
            self.after(i * 40, lambda v=v: self._all_faders(v))

    def _ring_test(self):
        for step in range(12):
            for s in range(8):
                self.after(step * 60, lambda s=s, step=step: self.engine.set_ring(s, step))

    def _send_raw(self):
        try:
            self.engine._send_raw(self.raw_target.get(), parse_hex(self.raw_hex.get()))
        except Exception as e:
            messagebox.showerror("Raw MIDI", str(e))

    # --------------------------------------------------------------- ports
    def _refresh_ports(self):
        try:
            from .engine import MidoBackend
            be = self.engine.backend or MidoBackend()
            ins, outs = be.inputs(), be.outputs()
        except Exception as e:
            ins, outs = [], []
            self.log(f"MIDI-Backend nicht verfügbar: {e}")
        for role, cb in self.port_boxes.items():
            vals = [""] + (ins if role.endswith("_in") else outs)
            cur = self.preset["ports"].get(role, "")
            if cur and cur not in vals:
                vals.append(cur)
            cb.configure(values=vals)
            self.port_vars[role].set(cur)
        # first-run convenience: auto-pick the V1-M and loopMIDI ports
        if not any(self.preset["ports"].values()):
            self._autopick(ins, outs)

    def _autopick(self, ins, outs):
        def find(names, *needles):
            for n in names:
                if all(x.lower() in n.lower() for x in needles):
                    return n
            return ""
        self.port_vars["ctrl_in"].set(find(ins, "v1-m"))
        self.port_vars["ctrl_out"].set(find(outs, "v1-m"))
        self.port_vars["daw_out"].set(find(outs, "to daw") or find(outs, "mkz"))
        self.port_vars["daw_in"].set(find(ins, "from daw"))

    def toggle_connect(self):
        if self.engine.connected:
            self.engine.disconnect()
        else:
            self.connect()

    def connect(self):
        for role, v in self.port_vars.items():
            self.preset["ports"][role] = v.get()
        self.engine.preset = self.preset
        errors = self.engine.connect()
        if errors:
            self.log(" | ".join(errors))
            if not self.engine.connected:
                messagebox.showwarning("Verbinden", "\n".join(errors))

    # ---------------------------------------------------------- presets
    def _build_bottombar(self):
        bot = tk.Frame(self, bg=BG, padx=12, pady=8)
        bot.pack(fill="x", side="bottom")
        tk.Label(bot, text="Preset", bg=BG, fg=MUTED).pack(side="left")
        self.preset_name = tk.StringVar()
        ent = ttk.Entry(bot, textvariable=self.preset_name, width=30)
        ent.pack(side="left", padx=6)
        ent.bind("<KeyRelease>", lambda e: (self.preset.__setitem__("name", self.preset_name.get()),
                                            setattr(self, "dirty", True), self._update_title()))
        for txt, cmd in (("Neu", self._new_preset), ("Laden", self._load_dialog),
                         ("Speichern", self._save), ("Speichern unter", self._save_as)):
            ttk.Button(bot, text=txt, command=cmd).pack(side="left", padx=2)
        tk.Label(bot, text="   Layer-2-Modifier (halten):", bg=BG, fg=MUTED).pack(side="left")
        btn_ids = [""] + [c.id for c in L.CONTROLS if c.kind == L.BUTTON]
        self.mod_box = ttk.Combobox(bot, values=btn_ids, width=12, state="readonly")
        self.mod_box.pack(side="left", padx=6)
        self.mod_box.bind("<<ComboboxSelected>>", lambda e: (
            self.preset.__setitem__("layer_modifier", self.mod_box.get()), self._changed()))
        ttk.Button(bot, text="Export Cheat-Sheet", command=self._export_sheet).pack(side="right")

    def _open_preset(self, path: Path):
        try:
            self.preset = P.load(path)
        except Exception as e:
            messagebox.showerror("Preset", f"Konnte {path} nicht laden:\n{e}")
            return
        self.preset_path = path
        self.engine.set_preset(self.preset)
        self.engine.preset = self.preset
        self.preset_name.set(self.preset.get("name", ""))
        self.mod_box.set(self.preset.get("layer_modifier", ""))
        for role, v in getattr(self, "port_vars", {}).items():
            v.set(self.preset["ports"].get(role, ""))
        self.dirty = False
        self.settings["last_preset"] = str(path)
        self._save_settings()
        self._repaint_all()
        if self.selected:
            self._load_editor()
        self._update_title()

    def _new_preset(self):
        if self.dirty and not messagebox.askyesno("Neu", "Ungespeicherte Änderungen verwerfen?"):
            return
        ports = dict(self.preset["ports"])
        self.preset = P.normalize(P.EMPTY_PRESET)
        self.preset["ports"] = ports
        self.preset_path = None
        self.engine.set_preset(self.preset)
        self.engine.preset = self.preset
        self.preset_name.set(self.preset["name"])
        self.mod_box.set("")
        self._repaint_all()
        self._load_editor()
        self._update_title()

    def _load_dialog(self):
        p = filedialog.askopenfilename(initialdir=app_dir() / "presets",
                                       filetypes=[("V1-M Preset", "*.json")])
        if p:
            self._open_preset(Path(p))

    def _save(self):
        if self.preset_path is None:
            return self._save_as()
        for role, v in self.port_vars.items():
            self.preset["ports"][role] = v.get()
        P.save(self.preset, self.preset_path)
        self.dirty = False
        self.settings["last_preset"] = str(self.preset_path)
        self._save_settings()
        self._update_title()
        self.log(f"Gespeichert: {self.preset_path}")

    def _save_as(self):
        p = filedialog.asksaveasfilename(initialdir=app_dir() / "presets", defaultextension=".json",
                                         filetypes=[("V1-M Preset", "*.json")])
        if p:
            self.preset_path = Path(p)
            self._save()

    def _export_sheet(self):
        p = filedialog.asksaveasfilename(defaultextension=".md", filetypes=[("Markdown", "*.md")])
        if not p:
            return
        lines = [f"# {self.preset.get('name')} – V1-M Macro Map", ""]
        for lay in P.LAYERS:
            lines += [f"## Layer {lay}", "", "| Control | Name | Aktion |", "|---|---|---|"]
            for cid, b in self.preset["bindings"].get(lay, {}).items():
                if not P.binding_active(b):
                    continue
                acts = "; ".join(describe(s) for s in b["press"] + b["cw"])
                if b["fader_cc"].get("enabled"):
                    acts = f"Fader → CC{b['fader_cc']['cc']} ({b['fader_cc']['target']})"
                lines.append(f"| {cid} | {b.get('label', '')} | {acts} |")
            lines.append("")
        Path(p).write_text("\n".join(lines), encoding="utf-8")

    def _update_title(self):
        name = self.preset.get("name", "")
        self.title(f"{APP_TITLE} – {name}{' *' if self.dirty else ''}")

    # ------------------------------------------------------------ settings
    def _load_settings(self) -> dict:
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_settings(self):
        if hasattr(self, "autoconnect"):
            self.settings["autoconnect"] = self.autoconnect.get()
        try:
            SETTINGS_FILE.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        except Exception:
            pass

    # ------------------------------------------------------------- events
    def log(self, text: str, tag="log"):
        if not self.mon_flags.get(tag, tk.BooleanVar(value=True)).get():
            return
        self.mon.insert("end", text + "\n", tag)
        if int(self.mon.index("end-1c").split(".")[0]) > 3000:
            self.mon.delete("1.0", "1000.0")
        self.mon.see("end")

    def _pump(self):
        n = 0
        try:
            while n < 400:
                kind, data = self.events.get_nowait()
                n += 1
                self._on_event(kind, data)
        except queue.Empty:
            pass
        self.after(15, self._pump)

    def _on_event(self, kind: str, data):
        if kind == "in":
            msg, cid, key = data
            self.log(f"V1-M ▶  {str(msg):<52} {key or '':<12} {cid or '(unbekannt)'}", "in")
            if cid:
                c = L.CONTROLS_BY_ID[cid]
                if c.kind == L.FADER:
                    self._set_scale(cid, msg.pitch + 8192)
                self._paint(cid, hit=True)
                self.after(140, lambda: self._paint(cid))
        elif kind in ("out_daw", "out_controller", "out_extra", "from_daw"):
            if kind == "from_daw":
                self._mirror_feedback(data)
            elif kind == "out_controller":
                self._mirror_feedback(data)
            if self.mon_flags[kind].get():
                arrow = {"out_daw": "▶ DAW ", "out_controller": "▶ V1-M", "out_extra": "▶ EXTRA",
                         "from_daw": "DAW ▶ "}[kind]
                self.log(f"{arrow} {data}", kind)
        elif kind == "learned":
            cid, key = data
            self.learn_btn.config(text="🎯 MIDI Learn")
            self.log(f"Gelernt: {cid} = {key}")
            self.dirty = True
            self._load_editor()
            self._update_title()
        elif kind == "macro":
            cid, name = data
            self.log(f"⚡ Macro: {name}")
        elif kind == "log":
            self.log(str(data))
        elif kind == "status":
            on = bool(data)
            self.conn_btn.config(text="■ TRENNEN" if on else "● VERBINDEN")
            self.status.config(text="verbunden" if on else "getrennt", fg=HIT if on else MUTED)
        elif kind == "layer":
            self.layer_lbl.config(text=f"LAYER {data}", fg=SEL if data == "2" else HIT)

    def _mirror_feedback(self, msg):
        key = None
        try:
            key = L.msg_key(msg)
        except Exception:
            return
        cid = self.engine.key_to_cid.get(key) if key else None
        if not cid:
            return
        c = L.CONTROLS_BY_ID[cid]
        if msg.type == "note_on" and c.kind == L.BUTTON:
            self.led_state[cid] = msg.velocity > 0
            self._paint(cid)
        elif msg.type == "pitchwheel" and c.kind == L.FADER:
            self._set_scale(cid, msg.pitch + 8192)

    def _quit(self):
        if self.dirty and messagebox.askyesno("Beenden", "Preset vor dem Beenden speichern?"):
            self._save()
        self.engine.disconnect()
        self.engine.runner.stop()
        self.destroy()


def main():
    app = App()
    app.mainloop()
