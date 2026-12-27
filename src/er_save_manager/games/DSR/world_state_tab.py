"""
DSR World State Tab - bonfires and NG+. Edits are staged and written by
Apply All.

Bonfires (data/bonfires.json, named by their map's place names) are lit and
kindled by their record in the visited maps' object data (see
save.BONFIRE_RECORD_TYPE); bonfires in maps the character has not visited have
no record yet. Teleport moves the character to a bonfire's respawn point
in any map (see DSRCharacter.teleport_to_bonfire).
"""

from __future__ import annotations

import json
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DSR.character_ops import sync_dir_location
from er_save_manager.games.DSR.save import BONFIRE_LIT_LEVEL, RESPAWN_FROM_BONFIRE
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
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import bind_mousewheel, patch_combo_scroll

_NOT_VISITED = (
    "This bonfire's map has not been visited yet. The game only stores a "
    "bonfire's state once the character has entered its map, so there is no "
    "record to light. Visit the area once in game, then it can be lit here."
)


# Kindle value -> label; each step is 5 more Estus per rest.
_KINDLE_TEXT = {
    10: "Lit (5 Estus)",
    20: "Kindled (10 Estus)",
    30: "Kindled (15 Estus)",
    40: "Kindled (20 Estus)",
}


def _level_text(level: int | None) -> str:
    if level is None:
        return "Not visited"
    if level == 0:
        return "Unlit"
    return _KINDLE_TEXT.get(level, f"Kindle value {level}")


class DSRWorldStateTab:
    def __init__(self, parent, get_dsr_save, show_toast, register_pending=None) -> None:
        self._register_pending = register_pending
        self.parent = parent
        self._get_dsr_save = get_dsr_save
        self._show_toast = show_toast
        self._current_slot = -1
        # Bonfire row -> staged kindle value, only for rows that differ from
        # the save
        self._staged: dict[int, int] = {}
        # Bonfire row of the staged teleport
        self._teleport: int | None = None
        self._bonfires = json.loads(
            (Path(__file__).parent / "data" / "bonfires.json").read_text(
                encoding="utf-8"
            )
        )

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))

        ctk.CTkLabel(header, text="World State", font=("Inter", 16, "bold")).pack(
            side="left"
        )

        scroll = ctk.CTkScrollableFrame(outer, corner_radius=10)
        scroll.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        bind_mousewheel(scroll)

        # --- Bonfires section ---
        bonfire_card = ctk.CTkFrame(scroll, corner_radius=10)
        bonfire_card.pack(fill="x", padx=4, pady=4)

        ctk.CTkLabel(bonfire_card, text="Bonfires", font=("Inter", 12, "bold")).pack(
            anchor="w", padx=14, pady=(12, 4)
        )

        ctk.CTkLabel(
            bonfire_card,
            text=(
                "Lit bonfires are warp destinations once warping is unlocked. "
                "Bonfires in maps not visited yet cannot be lit here. "
                "Double-click toggles lit; Set Kindle Level sets the Estus "
                "a rest refills. Teleport to Selected moves the character to "
                "a lit bonfire and makes it the last rested bonfire. Apply All "
                "writes the changes."
            ),
            wraplength=680,
            justify="left",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=14, pady=(0, 6))
        tree_frame, self._bonfire_tree = ds.themed_tree(
            bonfire_card,
            columns=("name", "map", "state"),
            show="headings",
            height=12,
            selectmode="extended",
        )
        tree_frame.pack(fill="x", padx=14, pady=(0, 6))
        add_tooltip(self._bonfire_tree, MULTI_SELECT_TIP)
        self._bonfire_tree.heading("name", text="Bonfire")
        self._bonfire_tree.heading("map", text="Map")
        self._bonfire_tree.heading("state", text="State")
        self._bonfire_tree.column("name", width=360, anchor="w")
        self._bonfire_tree.column("map", width=80, anchor="center", stretch=False)
        self._bonfire_tree.column("state", width=150, anchor="center", stretch=False)
        for i, bonfire in enumerate(self._bonfires):
            self._bonfire_tree.insert(
                "", "end", iid=str(i), values=(bonfire["name"], bonfire["map"], "--")
            )
        self._bonfire_tree.bind("<Double-1>", self._on_bonfire_double_click)
        sortable(self._bonfire_tree)
        actions = ctk.CTkFrame(bonfire_card, fg_color="transparent")
        actions.pack(fill="x", padx=14, pady=(0, 6))
        for text, rows, lit in (
            ("Light Selected", None, True),
            ("Unlight Selected", None, False),
            ("Light All Visited", "all", True),
        ):
            ctk.CTkButton(
                actions,
                text=text,
                width=140,
                command=lambda r=rows, v=lit: self._set_bonfires(
                    list(range(len(self._bonfires)))
                    if r == "all"
                    else [int(i) for i in self._bonfire_tree.selection()],
                    v,
                ),
            ).pack(side="left", padx=(0, 6))
        self._kindle_var = ctk.StringVar(value=_KINDLE_TEXT[BONFIRE_LIT_LEVEL])
        ctk.CTkButton(
            actions,
            text="Set Kindle Level",
            width=140,
            command=lambda: self._set_kindle(
                [int(i) for i in self._bonfire_tree.selection()],
                next(k for k, v in _KINDLE_TEXT.items() if v == self._kindle_var.get()),
            ),
        ).pack(side="right")
        kindle_combo = ctk.CTkComboBox(
            actions,
            variable=self._kindle_var,
            values=list(_KINDLE_TEXT.values()),
            state="readonly",
            width=170,
        )
        kindle_combo.pack(side="right", padx=(0, 6))
        patch_combo_scroll(kindle_combo)

        teleport_row = ctk.CTkFrame(bonfire_card, fg_color="transparent")
        teleport_row.pack(fill="x", padx=14, pady=(0, 12))
        self._location_var = tk.StringVar(value="")
        ctk.CTkLabel(teleport_row, textvariable=self._location_var, anchor="w").pack(
            side="left", fill="x", expand=True
        )
        ctk.CTkButton(
            teleport_row,
            text="Teleport to Selected",
            width=160,
            command=self._stage_teleport,
        ).pack(side="right")

        # --- NG+ section, above the long bonfire list ---
        ng_card = ctk.CTkFrame(scroll, corner_radius=10)
        ng_card.pack(fill="x", padx=4, pady=(6, 4), before=bonfire_card)

        ctk.CTkLabel(
            ng_card, text="New Game+ counter", font=("Inter", 12, "bold")
        ).pack(anchor="w", padx=14, pady=(12, 4))

        ng_row = ctk.CTkFrame(ng_card, fg_color="transparent")
        ng_row.pack(fill="x", padx=14, pady=(0, 6))
        ctk.CTkLabel(ng_row, text="Current:").pack(side="left", padx=(0, 6))
        self._ng_current_var = tk.StringVar(value="--")
        ctk.CTkLabel(
            ng_row,
            textvariable=self._ng_current_var,
            font=("Inter", 11, "bold"),
        ).pack(side="left", padx=(0, 20))
        ctk.CTkLabel(ng_row, text="Set to:").pack(side="left", padx=(0, 6))
        self._ng_var = ctk.StringVar(value="0")
        self._ng_tracker = FieldTracker(var_state({"ng": self._ng_var}), {"ng": "NG+"})
        ctk.CTkComboBox(
            ng_row,
            variable=self._ng_var,
            values=[str(i) for i in range(8)],
            state="readonly",
            width=80,
            command=lambda _v: self._claim_ng(),
        ).pack(side="left", padx=(0, 10))
        if self._register_pending is not None:
            self._register_pending(
                PendingPage(
                    "New Game+",
                    self._ng_tracker.changes,
                    self._prepare_ng,
                    lambda: self.load_slot(self._current_slot),
                    details=self._ng_tracker.details,
                    claims=self._ng_claims,
                    drop_claims=lambda _keys: self.load_slot(self._current_slot),
                )
            )
            self._register_pending(
                PendingPage(
                    "Teleport",
                    lambda: int(
                        self._teleport is not None and self._char() is not None
                    ),
                    self._prepare_teleport,
                    self._discard_teleport,
                    details=self._teleport_details,
                    claims=self._teleport_claims,
                    drop_claims=lambda _keys: self._discard_teleport(),
                )
            )
            self._register_pending(
                PendingPage(
                    "Bonfires",
                    lambda: len(self._staged) if self._char() is not None else 0,
                    self._prepare_bonfires,
                    self._discard_bonfires,
                    details=self._bonfire_details,
                    claims=self._bonfire_claims,
                    drop_claims=self._drop_bonfire_claims,
                )
            )

        ctk.CTkLabel(
            ng_card,
            text="0 = NG, 1 = NG+, 2 = NG++, etc.",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=14, pady=(0, 12))

    # --- Refresh -------------------------------------------------------------- #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab."""
        save = self._get_dsr_save()
        if save is None or not (
            0 <= slot_idx < len(save.characters) and save.characters[slot_idx]
        ):
            slot_idx = -1
        if slot_idx != self._current_slot:
            self._staged.clear()
            self._teleport = None
        self._current_slot = slot_idx
        self._ng_tracker.clear()
        self._drop_applied()
        self._refresh_display()

    # --- Internal helpers ----------------------------------------------------- #

    def _char(self):
        save = self._get_dsr_save()
        if save is None or not 0 <= self._current_slot < len(save.characters):
            return None
        return save.characters[self._current_slot]

    def _saved_level(self, char, row: int) -> int | None:
        """Kindle value in the save, None when the bonfire's map is not
        visited."""
        return char.bonfire_level(self._bonfires[row]["entity"])

    def _drop_applied(self) -> None:
        """Forget staged rows the save already holds (after Apply All)."""
        char = self._char()
        if char is None:
            self._staged.clear()
            self._teleport = None
            return
        if self._teleport is not None and self._at_bonfire(char, self._teleport):
            self._teleport = None
        for row, level in list(self._staged.items()):
            if self._saved_level(char, row) in (level, None):
                del self._staged[row]

    def _row_state(self, char, row: int) -> str:
        if row in self._staged:
            return _level_text(self._staged[row]) + " *"
        return _level_text(self._saved_level(char, row))

    def _refresh_display(self) -> None:
        char = self._char()
        for i in range(len(self._bonfires)):
            state = "--" if char is None else self._row_state(char, i)
            self._bonfire_tree.set(str(i), "state", state)
        self._location_var.set(self._location_text(char))
        if char is None:
            self._ng_current_var.set("--")
            self._ng_tracker.clear()
            return
        self._ng_current_var.set(f"NG+{char.ng_plus}")
        if not self._ng_tracker.changes():
            self._ng_var.set(str(char.ng_plus))
            self._ng_tracker.mark_clean()

    # --- Teleport ------------------------------------------------------------ #

    def _map_text(self, char) -> str | None:
        map_id = char.map_id()
        return None if map_id is None else f"m{map_id[0]:02}_{map_id[1]:02}"

    def _respawn_row(self, char) -> int | None:
        try:
            respawn = char.respawn_point
        except ValueError:
            return None
        return next(
            (
                i
                for i, b in enumerate(self._bonfires)
                if b["entity"] + RESPAWN_FROM_BONFIRE == respawn
            ),
            None,
        )

    def _at_bonfire(self, char, row: int) -> bool:
        bonfire = self._bonfires[row]
        try:
            pos = char.position()
        except ValueError:
            return False
        return (
            self._map_text(char) == bonfire["map"]
            and self._respawn_row(char) == row
            and all(
                abs(a - b) < 1e-3
                for a, b in zip(
                    pos, (*bonfire["position"], bonfire["angle"]), strict=True
                )
            )
        )

    def _location_text(self, char) -> str:
        if char is None:
            return ""
        map_text = self._map_text(char) or "unknown"
        row = self._respawn_row(char)
        last = "none" if row is None else self._bonfires[row]["name"]
        text = f"Current map: {map_text}. Last rested: {last}."
        if self._teleport is not None:
            text += f" Teleport to {self._bonfires[self._teleport]['name']} *"
        return text

    def _stage_teleport(self) -> None:
        rows = [int(i) for i in self._bonfire_tree.selection()]
        if len(rows) != 1:
            notify(self.parent, "Select one bonfire to teleport to.", "warning")
            return
        char = self._char()
        if char is None:
            notify(self.parent, "No character loaded.", "warning")
            return
        self._teleport = None if self._at_bonfire(char, rows[0]) else rows[0]
        claim("Teleport", self._teleport_bits())
        self._location_var.set(self._location_text(char))
        if self._teleport is None:
            self._show_toast("Nothing to change, already at this bonfire.")

    def _teleport_bits(self) -> set:
        char = self._char()
        try:
            return set() if char is None else char.position_bits()
        except ValueError:
            return set()

    def _teleport_claims(self) -> set:
        return self._teleport_bits() if self._teleport is not None else set()

    def _teleport_details(self):
        char = self._char()
        if char is None or self._teleport is None:
            return []
        try:
            x, y, z, _angle = char.position()
        except ValueError:
            return []
        bonfire = self._bonfires[self._teleport]
        return [
            (
                "Position",
                f"{self._map_text(char) or 'unknown'}: {x:.1f}, {y:.1f}, {z:.1f}",
                f"{bonfire['map']}: {bonfire['name']}",
            )
        ]

    def _discard_teleport(self) -> None:
        self._teleport = None
        self._location_var.set(self._location_text(self._char()))

    def _prepare_teleport(self):
        char = self._char()
        if char is None or self._teleport is None:
            raise StageError("No character loaded.")
        bonfire = self._bonfires[self._teleport]
        save = self._get_dsr_save()
        slot = self._current_slot

        def commit() -> None:
            char.teleport_to_bonfire(bonfire)
            sync_dir_location(save, slot, bonfire["place"])

        return commit

    def _on_bonfire_double_click(self, event) -> None:
        row = self._bonfire_tree.identify_row(event.y)
        if not row:
            return
        state = self._bonfire_tree.set(row, "state")
        if state == "Not visited":
            CTkMessageBox.showinfo(
                "Bonfire Not Visited", _NOT_VISITED, parent=self.parent
            )
        elif state != "--":
            self._set_bonfires([int(row)], state.startswith("Unlit"))

    def _set_bonfires(self, rows: list[int], lit: bool) -> None:
        """Stage rows as lit (keeping a kindle level) or unlit."""
        self._stage_levels(
            rows,
            lambda current, saved: (current or saved or BONFIRE_LIT_LEVEL)
            if lit
            else 0,
        )

    def _set_kindle(self, rows: list[int], level: int) -> None:
        self._stage_levels(rows, lambda _current, _saved: level)

    def _stage_levels(self, rows: list[int], target) -> None:
        """Stage target(staged or saved value, saved value) for each visited
        row; rows set back to their saved value leave the staged set."""
        if not rows:
            notify(self.parent, "Select one or more bonfires first.", "warning")
            return
        char = self._char()
        if char is None:
            notify(self.parent, "No character loaded.", "warning")
            return
        visited = [i for i in rows if self._saved_level(char, i) is not None]
        unvisited = len(rows) - len(visited)
        new = {}
        for i in visited:
            saved = self._saved_level(char, i)
            current = self._staged.get(i, saved)
            if target(current, saved) != current:
                new[i] = target(current, saved)
        changed = list(new)
        if not changed:
            if unvisited:
                CTkMessageBox.showinfo(
                    "Bonfire Not Visited", _NOT_VISITED, parent=self.parent
                )
            else:
                self._show_toast("Nothing to change, already set.")
            return
        kindled = [
            self._bonfires[i]["name"]
            for i in changed
            if not new[i] and self._saved_level(char, i) > BONFIRE_LIT_LEVEL
        ]
        one = len(kindled) == 1
        if kindled and not CTkMessageBox.askyesno(
            "Unlight Kindled Bonfire",
            f"{', '.join(kindled[:5])}{' and more' if len(kindled) > 5 else ''} "
            f"{'is' if one else 'are'} kindled. Unlighting loses the kindle "
            "level: lighting again here sets it to Lit, not kindled.\n\n"
            f"Unlight {'it' if one else 'them'}?",
            parent=self.parent,
        ):
            return
        for i in changed:
            if self._saved_level(char, i) == new[i]:
                del self._staged[i]
            else:
                self._staged[i] = new[i]
            self._bonfire_tree.set(str(i), "state", self._row_state(char, i))
        claim(
            "Bonfires",
            set().union(
                *(char.bonfire_bits(self._bonfires[i]["entity"]) for i in changed)
            ),
        )
        if unvisited:
            notify(
                self.parent,
                f"{unvisited} in maps not visited yet were skipped.",
                "warning",
            )

    def _bonfire_details(self):
        char = self._char()
        if char is None:
            return []
        return [
            (
                self._bonfires[i]["name"],
                _level_text(self._saved_level(char, i)),
                _level_text(level),
            )
            for i, level in sorted(self._staged.items())
        ]

    def _bonfire_claims(self) -> set:
        char = self._char()
        if char is None:
            return set()
        return set().union(
            *(char.bonfire_bits(self._bonfires[i]["entity"]) for i in self._staged)
        )

    def _drop_bonfire_claims(self, keys: set) -> None:
        char = self._char()
        for i in list(self._staged):
            if char is None or char.bonfire_bits(self._bonfires[i]["entity"]) & keys:
                del self._staged[i]
        self._refresh_display()

    def _ng_bits(self) -> set:
        """Bits of the NG+ counter; empty without a character or its flag
        data."""
        char = self._char()
        try:
            return set() if char is None else char.ng_plus_bits()
        except ValueError:
            return set()

    def _claim_ng(self) -> None:
        claim("New Game+", self._ng_bits())

    def _ng_claims(self) -> set:
        return self._ng_bits() if self._ng_tracker.changes() else set()

    def _discard_bonfires(self) -> None:
        self._staged.clear()
        self._refresh_display()

    def _prepare_bonfires(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        staged = [
            (self._bonfires[i]["entity"], level) for i, level in self._staged.items()
        ]

        def commit() -> None:
            for entity, level in staged:
                char.set_bonfire_level(entity, level)

        return commit

    def _prepare_ng(self):
        save = self._get_dsr_save()
        if save is None or self._current_slot < 0:
            raise StageError("No character loaded.")
        char = save.characters[self._current_slot]
        if char is None:
            raise StageError("No character loaded.")
        ng = int(self._ng_var.get())

        def commit() -> None:
            char.ng_plus = ng

        return commit
