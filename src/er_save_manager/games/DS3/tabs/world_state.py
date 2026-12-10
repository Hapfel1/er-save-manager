"""
DS3 World State tab - NG+, bonfires and gestures.

Bonfires: a bonfire is lit (and a warp target) when the event flag from its
BonfireWarpParam row is set; bonfires.json lists those flags by area. A
bonfire whose map has several world states has one flag per state. The game
sets only one of them, and a second set flag lists the bonfire twice in the
warp menu, so lighting keeps a single set flag (flags[0], the unconditional
row, unless exactly one is already set) and unlighting clears all of them.
Gestures: the character's gesture list stores an unlocked bit per row of
the executable's gesture table; gestures.json names the rows. Unnamed rows
are dummies and are not listed.
Teleport moves the character to a bonfire's spawn point in its current map
(see DS3Slot.teleport_to_bonfire).

Every action stages its change (rows marked " *"); Apply All writes them.
Staging claims the stored bits the change writes (pending.claim): event
flag ids, or ("ng_plus" / "gesture" / "position", byte offset, mask) for
the NG+ counter, gesture entries and the fields a teleport writes.
"""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS3.slot import GESTURE_COUNT, NG_PLUS_FLAGS, LayoutError
from er_save_manager.games.DS3.tabs.style import make_tree
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import (
    FieldTracker,
    PendingPage,
    StageError,
    claim,
    var_state,
)
from er_save_manager.ui.toast import notify

_DATA_DIR = Path(__file__).parent.parent / "data"
_NG_CHOICES = [str(i) for i in range(8)]
_HINT = ("gray40", "gray60")
_NG_PAGE = "New Game+"
_BONFIRE_PAGE = "Bonfires"
_GESTURE_PAGE = "Gestures"
_TELEPORT_PAGE = "Teleport"


def _load(name: str) -> list[dict]:
    return json.loads((_DATA_DIR / name).read_text(encoding="utf-8"))


def _lit(char, bonfire: dict) -> bool:
    return any(char.get_flag(f) for f in bonfire["flags"])


def _bonfire_noop(char, bonfire: dict, lit: bool) -> bool:
    """True when lighting or unlighting leaves every flag as it is: unlit
    with no flag set, lit with exactly one."""
    count = sum(char.get_flag(f) for f in bonfire["flags"])
    return count == (1 if lit else 0)


def _set_bonfire(char, bonfire: dict, lit: bool) -> None:
    flags = bonfire["flags"]
    if not lit:
        for flag in flags:
            char.set_flag(flag, False)
        return
    lit_flags = [f for f in flags if char.get_flag(f)]
    keep = lit_flags[0] if len(lit_flags) == 1 else flags[0]
    for flag in flags:
        char.set_flag(flag, flag == keep)


def _span_keys(area: str, span: tuple[int, int]) -> set:
    """Claim keys of an (offset, size) field written as a whole."""
    off, size = span
    return {(area, off + k, 0xFF) for k in range(size)}


def _bonfire_text(lit: bool) -> str:
    return "Lit" if lit else "Unlit"


def _gesture_text(unlocked: bool) -> str:
    return "Unlocked" if unlocked else "Locked"


class DS3WorldStateTab:
    def __init__(self, parent, get_save, register_pending=None) -> None:
        self.parent = parent
        self._get_save = get_save
        self._register_pending = register_pending
        self._current_slot = -1
        # Row index -> staged state, only for rows that differ from the save
        self._staged_bonfires: dict[int, bool] = {}
        self._staged_gestures: dict[int, bool] = {}
        # Bonfire row of the staged teleport
        self._teleport: int | None = None
        # Save the staged rows belong to; another save drops them
        self._staged_save = None
        self._bonfires = _load("bonfires.json")
        self._gestures = sorted(
            (g for g in _load("gestures.json") if 0 <= g["id"] < GESTURE_COUNT),
            key=lambda g: g["order"],
        )
        self._gesture_ids = {g["id"] for g in self._gestures}

    # --- Layout ------------------------------------------------------------ #

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(header, text="World State", font=("Inter", 16, "bold")).pack(
            side="left"
        )

        self._build_ng_row(outer)

        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)
        body.grid_rowconfigure(0, weight=1)
        self._build_bonfires(body)
        self._build_gestures(body)
        if self._register_pending is not None:
            self._register_pending(
                PendingPage(
                    _NG_PAGE,
                    self._ng_tracker.changes,
                    self._prepare_ng,
                    self._discard_ng,
                    details=self._ng_tracker.details,
                    claims=self._ng_claims,
                    drop_claims=self._drop_ng,
                )
            )
            self._register_pending(
                PendingPage(
                    _BONFIRE_PAGE,
                    lambda: len(self._staged_bonfires),
                    self._prepare_bonfires,
                    self._discard_bonfires,
                    details=self._bonfire_details,
                    claims=self._bonfire_claims,
                    drop_claims=self._drop_bonfires,
                )
            )
            self._register_pending(
                PendingPage(
                    _TELEPORT_PAGE,
                    lambda: int(self._teleport is not None),
                    self._prepare_teleport,
                    self._discard_teleport,
                    details=self._teleport_details,
                    claims=self._teleport_claims,
                    drop_claims=lambda _keys: self._discard_teleport(),
                )
            )
            self._register_pending(
                PendingPage(
                    _GESTURE_PAGE,
                    lambda: len(self._staged_gestures),
                    self._prepare_gestures,
                    self._discard_gestures,
                    details=self._gesture_details,
                    claims=self._gesture_claims,
                    drop_claims=self._drop_gestures,
                )
            )
        # Quest Progress in NPCs & Bosses writes flags at once
        self.parent.bind("<Map>", lambda _e: self.refresh_view(), add="+")

    def _build_ng_row(self, parent) -> None:
        row = ctk.CTkFrame(parent, corner_radius=10)
        row.pack(fill="x", padx=10, pady=(0, 8))
        ctk.CTkLabel(row, text="New Game+", font=("Inter", 12, "bold")).pack(
            side="left", padx=(14, 12), pady=10
        )
        ctk.CTkLabel(row, text="Current:").pack(side="left", padx=(0, 6))
        self._ng_current_var = tk.StringVar(value="--")
        ctk.CTkLabel(
            row, textvariable=self._ng_current_var, font=("Inter", 11, "bold")
        ).pack(side="left", padx=(0, 20))
        ctk.CTkLabel(row, text="Set to:").pack(side="left", padx=(0, 6))
        self._ng_var = ctk.StringVar(value="0")
        self._ng_tracker = FieldTracker(var_state({"ng": self._ng_var}), {"ng": "NG+"})
        ctk.CTkComboBox(
            row,
            variable=self._ng_var,
            values=_NG_CHOICES,
            state="readonly",
            width=80,
            command=lambda _v: claim(_NG_PAGE, self._ng_keys()),
        ).pack(side="left", padx=(0, 10))
        ds.wrap_to_width(
            ctk.CTkLabel(
                row,
                text="0 = NG, 1 = NG+. The playthrough flags scripts check are kept "
                "in step.",
                font=("Inter", 10),
                text_color=_HINT,
            )
        ).pack(side="left", fill="x", expand=True, padx=14)

    def _panel(self, parent, column: int, title: str, hint: str) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(parent, corner_radius=10)
        panel.grid(
            row=0, column=column, sticky="nsew", padx=(0, 5) if column == 0 else (5, 0)
        )
        ctk.CTkLabel(panel, text=title, font=("Inter", 12, "bold")).pack(
            anchor="w", padx=10, pady=(10, 0)
        )
        ds.wrap_to_width(
            ctk.CTkLabel(panel, text=hint, font=("Inter", 10), text_color=_HINT)
        ).pack(fill="x", padx=10, pady=(0, 6))
        return panel

    def _actions(self, panel, buttons) -> ctk.CTkLabel:
        box = ctk.CTkFrame(panel, fg_color="transparent")
        # Packed before the list so a short window shrinks the list, not this.
        box.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        # Wraps onto more lines when the panel is too narrow for the buttons
        row = ds.FlowRow(box, gap=4)
        row.pack(fill="x")
        row.add(
            *(
                ctk.CTkButton(row, text=text, width=90, command=command)
                for text, command in buttons
            )
        )
        # Packed only while it has text, so an empty status takes no list rows
        return ctk.CTkLabel(box, text="", font=("Inter", 10), text_color=_HINT)

    @staticmethod
    def _set_status(label: ctk.CTkLabel, text: str) -> None:
        label.configure(text=text)
        if text:
            label.pack(anchor="w")
        else:
            label.pack_forget()

    def _build_bonfires(self, parent) -> None:
        panel = self._panel(
            parent,
            0,
            "Bonfires",
            "Lit bonfires are warp destinations once the Firelink Shrine "
            "bonfire is lit.\nDouble-click toggles a bonfire. Teleport to "
            "Selected moves the character to a bonfire in its current map and "
            "makes it the respawn point.",
        )
        frame, self._bonfire_tree = make_tree(
            panel,
            [
                ("name", "Bonfire", 260, "w"),
                ("map", "Map", 70, "center"),
                ("state", "State", 80, "center"),
            ],
        )
        areas: dict[str, str] = {}
        for i, bonfire in enumerate(self._bonfires):
            area = bonfire["area"]
            if area not in areas:
                areas[area] = self._bonfire_tree.insert(
                    "",
                    "end",
                    iid=f"area{len(areas)}",
                    text="",
                    values=(area, "", ""),
                    open=True,
                )
            self._bonfire_tree.insert(
                areas[area],
                "end",
                iid=str(i),
                values=(bonfire["name"], bonfire["map"], "--"),
            )
        self._bonfire_tree.bind(
            "<Double-1>",
            lambda e: self._toggle(self._bonfire_tree, e, self._stage_bonfires),
        )
        self._bonfire_status = self._actions(
            panel,
            (
                (
                    "Light Selected",
                    lambda: self._stage_bonfires(self._selected_bonfires(), True),
                ),
                (
                    "Unlight Selected",
                    lambda: self._stage_bonfires(self._selected_bonfires(), False),
                ),
                (
                    "Light All",
                    lambda: self._stage_bonfires(
                        list(range(len(self._bonfires))), True
                    ),
                ),
                ("Teleport to Selected", self._stage_teleport),
            ),
        )
        self._location_label = ds.wrap_to_width(
            ctk.CTkLabel(panel, text="", font=("Inter", 10), anchor="w", justify="left")
        )
        self._location_label.pack(side="bottom", fill="x", padx=10, pady=(0, 4))
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))

    def _build_gestures(self, parent) -> None:
        panel = self._panel(
            parent,
            1,
            "Gestures",
            "Unlocked gestures appear in the gesture menu.\nDouble-click toggles a gesture.",
        )
        frame, self._gesture_tree = make_tree(
            panel, [("name", "Gesture", 180, "w"), ("state", "State", 80, "center")]
        )
        for i, gesture in enumerate(self._gestures):
            self._gesture_tree.insert(
                "", "end", iid=str(i), values=(gesture["name"], "--")
            )
        self._gesture_tree.bind(
            "<Double-1>",
            lambda e: self._toggle(self._gesture_tree, e, self._stage_gestures),
        )
        self._gesture_status = self._actions(
            panel,
            (
                (
                    "Unlock Selected",
                    lambda: self._stage_gestures(
                        self._selected(self._gesture_tree), True
                    ),
                ),
                (
                    "Lock Selected",
                    lambda: self._stage_gestures(
                        self._selected(self._gesture_tree), False
                    ),
                ),
                (
                    "Unlock All",
                    lambda: self._stage_gestures(
                        list(range(len(self._gestures))), True
                    ),
                ),
                (
                    "Lock All",
                    lambda: self._stage_gestures(
                        list(range(len(self._gestures))), False
                    ),
                ),
            ),
        )
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))

    # --- Refresh ----------------------------------------------------------- #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab.
        Staged rows are dropped when the slot or the save changes."""
        save = self._get_save()
        if save is None or not (
            0 <= slot_idx < len(save.characters) and save.characters[slot_idx]
        ):
            slot_idx = -1
        if slot_idx != self._current_slot or save is not self._staged_save:
            self._staged_bonfires.clear()
            self._staged_gestures.clear()
            self._teleport = None
        self._current_slot = slot_idx
        self._staged_save = save
        self._ng_tracker.clear()
        self._update_states()

    def refresh_view(self) -> None:
        """Redraw from the save, keeping staged rows the save does not hold."""
        if self._get_save() is not self._staged_save:
            self.load_slot(self._current_slot)
        else:
            self._update_states()

    def _char(self):
        save = self._get_save()
        return (
            save.characters[self._current_slot]
            if save and self._current_slot >= 0
            else None
        )

    def _update_states(self) -> None:
        char = self._char()
        layout_error = char.layout_error if char else "no character loaded"
        flags_error = char.flags_error if char else "no character loaded"

        self._ng_current_var.set("--" if layout_error else f"NG+{char.ng_plus}")
        # Writes of the other panels refresh the tab; an unapplied NG+ choice
        # stays.
        if layout_error:
            self._ng_tracker.clear()
        elif not self._ng_tracker.changes():
            self._ng_var.set(str(char.ng_plus))
            self._ng_tracker.mark_clean()

        self._set_status(
            self._bonfire_status, f"Unavailable: {flags_error}" if flags_error else ""
        )
        if flags_error:
            self._staged_bonfires.clear()
        else:
            for i, bonfire in enumerate(self._bonfires):
                lit = self._staged_bonfires.get(i)
                if lit is not None and _bonfire_noop(char, bonfire, lit):
                    del self._staged_bonfires[i]
        for i in range(len(self._bonfires)):
            self._bonfire_tree.set(
                str(i), "state", "--" if flags_error else self._bonfire_state(char, i)
            )

        if self._teleport is not None and (
            char is None or self._at_bonfire(char, self._teleport)
        ):
            self._teleport = None
        self._location_label.configure(text=self._location_text(char))

        self._set_status(
            self._gesture_status, f"Unavailable: {layout_error}" if layout_error else ""
        )
        if layout_error:
            self._staged_gestures.clear()
        else:
            for i, gesture in enumerate(self._gestures):
                if self._staged_gestures.get(i) == char.gesture_unlocked(gesture["id"]):
                    del self._staged_gestures[i]
        for i in range(len(self._gestures)):
            self._gesture_tree.set(
                str(i), "state", "--" if layout_error else self._gesture_state(char, i)
            )

    def _bonfire_state(self, char, i: int) -> str:
        lit = self._staged_bonfires.get(i)
        if lit is None:
            return _bonfire_text(_lit(char, self._bonfires[i]))
        return _bonfire_text(lit) + " *"

    def _gesture_state(self, char, i: int) -> str:
        unlocked = self._staged_gestures.get(i)
        if unlocked is None:
            return _gesture_text(char.gesture_unlocked(self._gestures[i]["id"]))
        return _gesture_text(unlocked) + " *"

    # --- Selection --------------------------------------------------------- #

    @staticmethod
    def _selected(tree) -> list[int]:
        return [int(i) for i in tree.selection() if i.isdigit()]

    def _selected_bonfires(self) -> list[int]:
        """Selected bonfire rows; selecting an area row selects its bonfires."""
        picked: set[int] = set()
        for iid in self._bonfire_tree.selection():
            if iid.isdigit():
                picked.add(int(iid))
            else:
                picked.update(int(c) for c in self._bonfire_tree.get_children(iid))
        return sorted(picked)

    def _toggle(self, tree, event, setter) -> None:
        row = tree.identify_row(event.y)
        if not row.isdigit():
            return
        state = tree.set(row, "state").removesuffix(" *")
        if state == "--":
            return
        setter([int(row)], state in ("Unlit", "Locked"))

    # --- Writes ------------------------------------------------------------ #

    def _discard_ng(self) -> None:
        self.load_slot(self._current_slot)

    def _prepare_ng(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        if char.layout_error:
            raise StageError(
                f"NG+ cannot be edited for this character: {char.layout_error}"
            )
        ng = int(self._ng_var.get())

        def commit() -> None:
            char.ng_plus = ng

        return commit

    def _stage_bonfires(self, rows: list[int], lit: bool) -> None:
        if not rows:
            notify(self.parent, "Select one or more bonfires first.", "warning")
            return
        char = self._loaded_char()
        if char is None:
            return
        if char.flags_error:
            CTkMessageBox.showerror(
                "Bonfires Unavailable",
                f"Event flags cannot be edited for this character: {char.flags_error}",
                parent=self.parent,
            )
            return
        keys = set().union(*(self._bonfire_keys(i) for i in rows))
        self._drop_bonfires(keys, keep=rows)
        for i in rows:
            if _bonfire_noop(char, self._bonfires[i], lit):
                self._staged_bonfires.pop(i, None)
            else:
                self._staged_bonfires[i] = lit
            self._bonfire_tree.set(str(i), "state", self._bonfire_state(char, i))
        claim(_BONFIRE_PAGE, keys)

    def _stage_gestures(self, rows: list[int], unlocked: bool) -> None:
        if not rows:
            notify(self.parent, "Select one or more gestures first.", "warning")
            return
        char = self._loaded_char()
        if char is None:
            return
        if char.layout_error:
            CTkMessageBox.showerror(
                "Gestures Unavailable",
                f"Gestures cannot be edited for this character: {char.layout_error}",
                parent=self.parent,
            )
            return
        for i in rows:
            if char.gesture_unlocked(self._gestures[i]["id"]) == unlocked:
                self._staged_gestures.pop(i, None)
            else:
                self._staged_gestures[i] = unlocked
            self._gesture_tree.set(str(i), "state", self._gesture_state(char, i))
        claim(_GESTURE_PAGE, set().union(*(self._gesture_keys(char, i) for i in rows)))

    # --- Teleport ---------------------------------------------------------- #

    @staticmethod
    def _map_text(char) -> str | None:
        try:
            area, block = char.map_id()
        except LayoutError:
            return None
        return f"m{area:02}_{block:02}"

    def _point_name(self, point: int) -> str | None:
        return next((b["name"] for b in self._bonfires if b["point"] == point), None)

    def _at_bonfire(self, char, row: int) -> bool:
        bonfire = self._bonfires[row]
        try:
            pos = char.position()
            points = char.last_point, char.respawn_point
        except LayoutError:
            return False
        target = (*bonfire["position"], bonfire["angle"])
        return (
            points[0] == bonfire["point"]
            and (not bonfire.get("respawn", True) or points[1] == bonfire["point"])
            and all(abs(a - b) < 1e-3 for a, b in zip(pos, target, strict=True))
        )

    def _location_text(self, char) -> str:
        if char is None:
            return ""
        map_text = self._map_text(char)
        if map_text is None:
            return "Teleport unavailable: position data is not where expected."
        try:
            respawn = char.respawn_point
        except LayoutError:
            respawn = None
        last = self._point_name(respawn) if respawn is not None else None
        text = f"Current map: {map_text}. Respawn point: {last or 'none'}."
        if self._teleport is not None:
            text += f" Teleport to {self._bonfires[self._teleport]['name']} *"
        return text

    def _stage_teleport(self) -> None:
        rows = self._selected(self._bonfire_tree)
        if len(rows) != 1:
            notify(self.parent, "Select one bonfire to teleport to.", "warning")
            return
        char = self._loaded_char()
        if char is None:
            return
        current = self._map_text(char)
        if current is None:
            CTkMessageBox.showerror(
                "Teleport Unavailable",
                "The position data of this character is not where expected.",
                parent=self.parent,
            )
            return
        bonfire = self._bonfires[rows[0]]
        if current != bonfire["map"]:
            CTkMessageBox.showinfo(
                "Bonfire in Another Map",
                f"{bonfire['name']} is in {bonfire['map']}, the character is in "
                f"{current}. Teleport only moves the character within its "
                "current map: entering another map rewrites map data the "
                "editor does not write. Warp there in game instead.",
                parent=self.parent,
            )
            return
        self._teleport = None if self._at_bonfire(char, rows[0]) else rows[0]
        claim(_TELEPORT_PAGE, self._teleport_keys())
        self._location_label.configure(text=self._location_text(char))
        if self._teleport is None:
            notify(self.parent, "Nothing to change, already at this bonfire.")

    def _teleport_keys(self) -> set:
        char = self._char()
        try:
            spans = [] if char is None else char.position_spans()
        except LayoutError:
            return set()
        return set().union(*(_span_keys("position", span) for span in spans))

    def _teleport_claims(self) -> set:
        return self._teleport_keys() if self._teleport is not None else set()

    def _teleport_details(self):
        char = self._char()
        if char is None or self._teleport is None:
            return []
        try:
            x, y, z, _angle = char.position()
        except LayoutError:
            return []
        return [
            (
                "Position",
                f"{x:.1f}, {y:.1f}, {z:.1f}",
                self._bonfires[self._teleport]["name"],
            )
        ]

    def _discard_teleport(self) -> None:
        self._teleport = None
        self._location_label.configure(text=self._location_text(self._char()))

    def _prepare_teleport(self):
        char = self._char()
        if char is None or self._teleport is None:
            raise StageError("No character loaded.")
        bonfire = self._bonfires[self._teleport]

        def commit() -> None:
            char.teleport_to_bonfire(bonfire)

        return commit

    # --- Claims ------------------------------------------------------------ #

    def _ng_keys(self) -> set:
        char = self._char()
        if char is None or char.layout_error:
            return set()
        return _span_keys("ng_plus", char.ng_plus_span()) | set(NG_PLUS_FLAGS)

    def _ng_claims(self) -> set:
        return self._ng_keys() if self._ng_tracker.changes() else set()

    def _drop_ng(self, keys: set) -> None:
        if self._ng_claims() & keys:
            self._ng_var.set(str(self._char().ng_plus))
            self._ng_tracker.mark_clean()

    def _bonfire_keys(self, i: int) -> set:
        return set(self._bonfires[i]["flags"])

    def _bonfire_claims(self) -> set:
        return set().union(*(self._bonfire_keys(i) for i in self._staged_bonfires))

    def _drop_bonfires(self, keys: set, keep=()) -> None:
        """Unstage the bonfires that write any of keys, except rows keep."""
        char = self._char()
        for i in list(self._staged_bonfires):
            if i not in keep and self._bonfire_keys(i) & keys:
                del self._staged_bonfires[i]
                self._bonfire_tree.set(str(i), "state", self._bonfire_state(char, i))

    def _gesture_keys(self, char, i: int) -> set:
        return _span_keys("gesture", char.gesture_span(self._gestures[i]["id"]))

    def _gesture_claims(self) -> set:
        char = self._char()
        if char is None or not self._staged_gestures:
            return set()
        keys = set().union(
            *(self._gesture_keys(char, i) for i in self._staged_gestures)
        )
        # The commit also locks every dummy row
        for gesture_id in set(range(GESTURE_COUNT)) - self._gesture_ids:
            keys |= _span_keys("gesture", char.gesture_span(gesture_id))
        return keys

    def _drop_gestures(self, keys: set) -> None:
        char = self._char()
        for i in list(self._staged_gestures):
            if self._gesture_keys(char, i) & keys:
                del self._staged_gestures[i]
                self._gesture_tree.set(str(i), "state", self._gesture_state(char, i))

    def _bonfire_details(self):
        return [
            (self._bonfires[i]["name"], _bonfire_text(not lit), _bonfire_text(lit))
            for i, lit in sorted(self._staged_bonfires.items())
        ]

    def _gesture_details(self):
        return [
            (
                self._gestures[i]["name"],
                _gesture_text(not unlocked),
                _gesture_text(unlocked),
            )
            for i, unlocked in sorted(self._staged_gestures.items())
        ]

    def _discard_bonfires(self) -> None:
        self._staged_bonfires.clear()
        self._update_states()

    def _discard_gestures(self) -> None:
        self._staged_gestures.clear()
        self._update_states()

    def _prepare_bonfires(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        if char.flags_error:
            raise StageError(
                f"Event flags cannot be edited for this character: {char.flags_error}"
            )
        bonfires = [
            (self._bonfires[i], lit) for i, lit in self._staged_bonfires.items()
        ]

        def commit() -> None:
            for bonfire, lit in bonfires:
                _set_bonfire(char, bonfire, lit)

        return commit

    def _prepare_gestures(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        if char.layout_error:
            raise StageError(
                f"Gestures cannot be edited for this character: {char.layout_error}"
            )
        gestures = [
            (self._gestures[i]["id"], unlocked)
            for i, unlocked in self._staged_gestures.items()
        ]

        def commit() -> None:
            for gesture_id, unlocked in gestures:
                char.set_gesture_unlocked(gesture_id, unlocked)
            # Dummy rows are never unlocked by the game; an earlier version
            # of this tab unlocked some of them.
            for gesture_id in set(range(GESTURE_COUNT)) - self._gesture_ids:
                char.set_gesture_unlocked(gesture_id, False)

        return commit

    # --- Helpers ----------------------------------------------------------- #

    def _loaded_char(self):
        """The shown character, or None after telling the user why not."""
        if self._get_save() is None:
            notify(self.parent, "No DS3 save loaded.", "warning")
            return None
        char = self._char()
        if char is None:
            notify(self.parent, "No character in this slot.", "warning")
        return char
