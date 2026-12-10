"""
DS2 bonfire panel: shows which bonfires a slot has lit and their intensities,
and stages lighting, unlighting, intensities, the last rested bonfire and a
teleport to a bonfire in the current map for Apply All.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.games.DS2.bonfire_database import BONFIRES
from er_save_manager.games.DS2.save import (
    BONFIRE_MAX_INTENSITY,
    LAST_RESTED_KEY,
    POSITION_KEY,
    DS2Save,
    SlotState,
    bonfire_key,
)
from er_save_manager.games.DS2.staged import StagedPanel, marked
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.pending import Change, StageError
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.utils import raise_existing_window


def _map_text(map_id: int | None) -> str:
    if map_id is None:
        return ""
    return f"m{map_id >> 24:02}_{map_id >> 16 & 0xFF:02}"


def _lit_text(lit: bool, last_rested: bool) -> str:
    text = "Lit" if lit else "Unlit"
    return f"{text} (last rested)" if last_rested else text


class DS2BonfirePanel(StagedPanel):
    """
    Args:
        parent: parent widget the panel is built into.
        get_save: callable returning the current DS2Save, or None if unloaded.
        get_slot_index: callable returning the currently selected slot index.
        register_pending: callable(PendingPage) that adds the page to the
            main window's Apply All bar.
    """

    page_name = "Bonfires"

    def __init__(self, parent, get_save, get_slot_index, register_pending=None) -> None:
        self.parent = parent
        self.get_save = get_save
        self.get_slot_index = get_slot_index
        self._staged_rest: int | None = None
        # Bonfire of the staged teleport; it is also the staged rest
        self._staged_teleport: int | None = None
        self._init_staging(register_pending)
        # Called after every refresh (visual bonfire view).
        self.listeners: list = []
        self._visual_win = None

    def setup_ui(self) -> None:
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(header, text="Bonfires", font=("Inter", 13, "bold")).pack(
            side="left"
        )
        self._summary_label = ctk.CTkLabel(header, text="")
        self._summary_label.pack(side="left", padx=(12, 0))
        ctk.CTkButton(
            header, text="Visual View", width=110, command=self._open_visual_view
        ).pack(side="right")

        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._light_button = ctk.CTkButton(
            buttons, text="Light Selected", command=self._on_light_selected, height=32
        )
        self._light_button.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self._unlight_button = ctk.CTkButton(
            buttons,
            text="Unlight Selected",
            command=self._on_unlight_selected,
            height=32,
        )
        self._unlight_button.pack(side="left", fill="x", expand=True, padx=3)
        self._unlock_button = ctk.CTkButton(
            buttons, text="Unlock All Bonfires", command=self._on_unlock_all, height=32
        )
        self._unlock_button.pack(side="left", fill="x", expand=True, padx=(3, 0))

        intensity_row = ctk.CTkFrame(self.parent, fg_color="transparent")
        intensity_row.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(intensity_row, text="Intensity:").pack(side="left", padx=(0, 4))
        self._intensity_var = ctk.StringVar(value="1")
        self._intensity_combo = ctk.CTkComboBox(
            intensity_row,
            variable=self._intensity_var,
            values=[str(n) for n in range(1, BONFIRE_MAX_INTENSITY + 1)],
            state="readonly",
            width=70,
            command=lambda _v: self._update_buttons(),
        )
        self._intensity_combo.pack(side="left")
        self._set_intensity_button = ctk.CTkButton(
            intensity_row,
            text="Set Intensity",
            command=self._on_set_intensity,
            width=110,
        )
        self._set_intensity_button.pack(side="left", padx=6)
        self._last_rested_button = ctk.CTkButton(
            intensity_row,
            text="Set as Last Rested",
            command=self._on_set_last_rested,
            width=140,
        )
        self._last_rested_button.pack(side="right")
        self._teleport_button = ctk.CTkButton(
            intensity_row,
            text="Teleport to Selected",
            command=self._on_teleport,
            width=150,
        )
        self._teleport_button.pack(side="right", padx=6)

        ds.wrap_to_width(
            ctk.CTkLabel(
                self.parent,
                text=(
                    "Intensity is what Bonfire "
                    "Ascetics raise, plus 1 per NG+ cycle the game adds itself; it is "
                    "kept when lighting or unlighting. Set "
                    "Intensity also lights unlit bonfires. The last rested bonfire "
                    "stays lit; death and the Homeward Bone return the character "
                    "there. Teleport to Selected moves the character to a bonfire "
                    "in its current map and makes it the last rested bonfire."
                ),
                text_color=("gray40", "gray60"),
                font=("Inter", 11),
            )
        ).pack(side="bottom", fill="x", padx=10)

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=("name", "map", "state", "intensity"),
            show="headings",
            height=8,
            selectmode="extended",
        )
        self._tree.heading("name", text="Bonfire")
        self._tree.heading("map", text="Map")
        self._tree.heading("state", text="State")
        self._tree.heading("intensity", text="Intensity")
        self._tree.column("name", width=300)
        self._tree.column("map", width=70, anchor="center")
        self._tree.column("state", width=150)
        self._tree.column("intensity", width=80, anchor="center")
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._on_selection())

        self._ids: list[int] = []
        # Saved states, and the shown ones with staged changes over them
        self._saved_lit: dict[int, bool] = {}
        self._saved_intensities: dict[int, int] = {}
        self._saved_rest: int | None = None
        self._lit: dict[int, bool] = {}
        self._intensities: dict[int, int] = {}
        self._last_rested: int | None = None
        self._min_intensity = 1
        self._restable: set[int] = set()
        self._bonfire_maps: dict[int, int] = {}
        # Bonfires in the current map the character is not already at
        self._reachable: set[int] = set()
        self._current_map: int | None = None
        self._has_character = False
        self.refresh()

    def refresh(self) -> None:
        self._sync_staged()
        self._load_rows()
        self._render()

    def _load_rows(self) -> None:
        self._tree.delete(*self._tree.get_children())
        save: DS2Save | None = self.get_save()
        bonfires = save.bonfires(self.get_slot_index()) if save is not None else None

        self._ids = []
        self._saved_lit, self._saved_intensities = {}, {}
        self._saved_rest = None
        self._restable = set()
        self._reachable = set()
        self._current_map = None
        self._has_character = False
        if bonfires is None:
            return

        self._saved_lit = bonfires.lit()
        self._saved_intensities = bonfires.intensities()
        self._set_min_intensity(bonfires.min_intensity)
        self._saved_rest = bonfires.last_rested
        self._restable = {i for i in self._saved_lit if bonfires.can_set_last_rested(i)}
        self._bonfire_maps = save.regulation.bonfire_maps()
        slot = self.get_slot_index()
        self._current_map = save.characters[slot].location[0]
        here = save.at_bonfire(slot, self._saved_rest) if self._saved_rest else False
        self._reachable = {
            i
            for i in self._restable
            if (arrival := save.bonfire_arrival(i)) is not None
            and arrival[0] == self._current_map
            and not (here and i == self._saved_rest)
        }
        self._ids = list(self._saved_lit)
        for _bonfire_id in self._ids:
            self._tree.insert("", "end", values=("", "", "", ""))

        # A slot with no character yet has nothing to travel from.
        self._has_character = (
            save.slot_state(slot) is SlotState.CHARACTER
            and save.slot_lock_reason(slot) is None
        )

    def _render(self) -> None:
        """Show the saved states with the staged ones over them."""
        self._lit = dict(self._saved_lit)
        self._intensities = dict(self._saved_intensities)
        for bonfire_id, (lit, intensity) in self._staged.items():
            if bonfire_id in self._lit:
                self._lit[bonfire_id] = lit
                self._intensities[bonfire_id] = intensity
        self._last_rested = (
            self._saved_rest if self._staged_rest is None else self._staged_rest
        )
        if not self._ids:
            self._summary_label.configure(text="No bonfire data in this slot")
        else:
            rest_rows = (
                set()
                if self._staged_rest is None
                else {self._staged_rest, self._saved_rest}
            )
            if self._staged_teleport is not None:
                rest_rows.add(self._staged_teleport)
            for row, bonfire_id in zip(
                self._tree.get_children(), self._ids, strict=True
            ):
                self._tree.item(
                    row,
                    values=(
                        BONFIRES[bonfire_id],
                        _map_text(self._bonfire_maps.get(bonfire_id)),
                        marked(
                            _lit_text(
                                self._lit[bonfire_id],
                                bonfire_id == self._last_rested,
                            ),
                            bonfire_id in self._staged or bonfire_id in rest_rows,
                        ),
                        self._intensities[bonfire_id],
                    ),
                )
            lit_count = sum(self._lit.values())
            text = f"{lit_count} of {len(self._lit)} lit"
            if self._current_map:
                text += f", character in {_map_text(self._current_map)}"
            if self._staged_teleport is not None:
                text += f", teleport to {BONFIRES[self._staged_teleport]} *"
            self._summary_label.configure(text=text)
        self._update_buttons()
        for listener in list(self.listeners):
            listener()

    def _open_visual_view(self) -> None:
        if raise_existing_window(self._visual_win):
            return
        from er_save_manager.games.DS2.visual_bonfires import VisualBonfireBrowser

        self._visual_win = VisualBonfireBrowser(self.parent, self)

    def _selected_ids(self) -> list[int]:
        return [self._ids[self._tree.index(row)] for row in self._tree.selection()]

    def intensity_choices(self) -> list[str]:
        """Intensities a bonfire can have in the loaded character's cycle."""
        return [str(n) for n in range(self._min_intensity, BONFIRE_MAX_INTENSITY + 1)]

    def _set_min_intensity(self, minimum: int) -> None:
        self._min_intensity = minimum
        self._intensity_combo.configure(values=self.intensity_choices())
        if int(self._intensity_var.get()) < minimum:
            self._intensity_var.set(str(minimum))

    def _on_selection(self) -> None:
        """Show the shared intensity of the selected bonfires in the intensity
        box."""
        shared = {self._intensities[i] for i in self._selected_ids()}
        if len(shared) == 1:
            intensity = shared.pop()
            if intensity <= BONFIRE_MAX_INTENSITY:
                self._intensity_var.set(str(intensity))
        self._update_buttons()

    def _update_buttons(self) -> None:
        """Enable each button only when it would change something."""
        picked = self._selected_ids()
        intensity = int(self._intensity_var.get())
        can_set_intensity = any(
            not self._lit[i] or self._intensities[i] != intensity for i in picked
        )
        can_light = any(not self._lit[i] for i in picked)
        can_unlight = any(self._lit[i] and i != self._last_rested for i in picked)
        can_unlock = not all(self._lit.values())
        can_rest = (
            len(picked) == 1
            and picked[0] != self._last_rested
            and picked[0] in self._restable
        )
        can_teleport = (
            len(picked) == 1
            and picked[0] != self._staged_teleport
            and picked[0] in self._reachable
        )
        for button, enabled in (
            (self._light_button, can_light),
            (self._unlight_button, can_unlight),
            (self._unlock_button, can_unlock),
            (self._set_intensity_button, can_set_intensity),
            (self._last_rested_button, can_rest),
            (self._teleport_button, can_teleport),
        ):
            button.configure(
                state="normal" if enabled and self._has_character else "disabled"
            )

    # --- Staging ---------------------------------------------------------- #

    def _clear_staged(self) -> None:
        self._staged.clear()
        self._staged_rest = None
        self._staged_teleport = None

    def staged_changes(self) -> int:
        if self.get_save() is None:
            return 0
        return (
            len(self._staged)
            + (self._staged_rest is not None)
            + (self._staged_teleport is not None)
        )

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        bonfires = save.bonfires(slot)
        if bonfires is None:
            self._clear_staged()
            return
        lit = bonfires.lit()
        intensities = bonfires.intensities()
        for bonfire_id, wanted in list(self._staged.items()):
            if wanted == (lit.get(bonfire_id), intensities.get(bonfire_id)):
                del self._staged[bonfire_id]
        if self._staged_rest == bonfires.last_rested:
            self._staged_rest = None
        if self._staged_teleport is not None and save.at_bonfire(
            slot, self._staged_teleport
        ):
            self._staged_teleport = None

    def _row_keys(self, view, row, value) -> set:
        return {row} if row in (LAST_RESTED_KEY, POSITION_KEY) else {bonfire_key(row)}

    def staged_claims(self) -> set:
        keys = super().staged_claims()
        if self._staged_rest is not None:
            keys.add(LAST_RESTED_KEY)
        if self._staged_teleport is not None:
            keys |= {LAST_RESTED_KEY, POSITION_KEY}
        return keys

    def _drop_rows(self, keys: set, keep=()) -> None:
        super()._drop_rows(keys, keep)
        if LAST_RESTED_KEY in keys and LAST_RESTED_KEY not in keep:
            self._staged_rest = None
        # A teleport needs its bonfire as the last rested one.
        if keys & {LAST_RESTED_KEY, POSITION_KEY} and POSITION_KEY not in keep:
            self._staged_teleport = None

    def _stage(
        self,
        wanted: dict[int, tuple[bool, int]],
        rest: bool = False,
        teleport: bool = False,
    ) -> None:
        """Record (lit, intensity) per bonfire; a saved pair unstages it. rest
        marks an action on the last rested bonfire, teleport one on the
        position."""
        for bonfire_id, pair in wanted.items():
            saved = (
                self._saved_lit[bonfire_id],
                self._saved_intensities[bonfire_id],
            )
            if pair == saved:
                self._staged.pop(bonfire_id, None)
            else:
                self._staged[bonfire_id] = pair
        actions = dict(wanted)
        if rest:
            actions[LAST_RESTED_KEY] = None
        if teleport:
            actions[POSITION_KEY] = None
        self._claim(actions)
        self._render()

    def _on_light_selected(self) -> None:
        self._stage(
            {
                i: (True, self._intensities[i])
                for i in self._selected_ids()
                if not self._lit[i]
            }
        )

    def _on_unlight_selected(self) -> None:
        self._stage(
            {
                i: (False, self._intensities[i])
                for i in self._selected_ids()
                if self._lit[i] and i != self._last_rested
            }
        )

    def _on_set_intensity(self) -> None:
        intensity = int(self._intensity_var.get())
        self._stage(dict.fromkeys(self._selected_ids(), (True, intensity)))

    def _on_set_last_rested(self) -> None:
        bonfire_id = self._selected_ids()[0]
        self._staged_rest = None if bonfire_id == self._saved_rest else bonfire_id
        self._stage({bonfire_id: (True, self._intensities[bonfire_id])}, rest=True)

    def _on_teleport(self) -> None:
        bonfire_id = self._selected_ids()[0]
        save: DS2Save | None = self.get_save()
        if save is None:
            return
        at_bonfire = save.at_bonfire(self.get_slot_index(), bonfire_id)
        self._staged_rest = None if bonfire_id == self._saved_rest else bonfire_id
        self._staged_teleport = None if at_bonfire else bonfire_id
        self._stage(
            {bonfire_id: (True, self._intensities[bonfire_id])},
            rest=True,
            teleport=True,
        )

    def _on_unlock_all(self) -> None:
        self._stage(
            {i: (True, self._intensities[i]) for i, lit in self._lit.items() if not lit}
        )

    @staticmethod
    def _pair_text(lit: bool, intensity: int) -> str:
        return f"{'Lit' if lit else 'Unlit'}, intensity {intensity}"

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        rows = [
            (
                BONFIRES[bonfire_id],
                self._pair_text(
                    self._saved_lit[bonfire_id], self._saved_intensities[bonfire_id]
                ),
                self._pair_text(lit, intensity),
            )
            for bonfire_id, (lit, intensity) in self._staged.items()
        ]
        if self._staged_rest is not None:
            rows.append(
                (
                    "Last rested bonfire",
                    BONFIRES.get(self._saved_rest, "Unknown"),
                    BONFIRES[self._staged_rest],
                )
            )
        if self._staged_teleport is not None:
            _map_id, x, y, z, _angle = (
                self.get_save().characters[self.get_slot_index()].location
            )
            rows.append(
                (
                    "Position",
                    f"{x:.1f}, {y:.1f}, {z:.1f}",
                    BONFIRES[self._staged_teleport],
                )
            )
        return rows

    def _commit(self, save: DS2Save, slot: int):
        bonfires = save.bonfires(slot)
        if bonfires is None:
            raise StageError("No bonfire data in this slot.")
        staged = dict(self._staged)
        rest = self._staged_rest
        teleport = self._staged_teleport
        if rest is not None and not bonfires.can_set_last_rested(rest):
            raise StageError(f"The map of {BONFIRES[rest]} is unknown.")
        if teleport is not None and not save.can_teleport(slot, teleport):
            raise StageError(
                f"{BONFIRES[teleport]} is not in the character's current map."
            )
        intensities = bonfires.intensities()

        def commit() -> None:
            # The last rested bonfire first: unlighting skips it.
            if teleport is not None:
                save.teleport_to_bonfire(slot, teleport)
            elif rest is not None:
                bonfires.set_last_rested(rest)
            by_intensity: dict[int, list[int]] = {}
            for bonfire_id, (_lit, intensity) in staged.items():
                if intensity != intensities[bonfire_id]:
                    by_intensity.setdefault(intensity, []).append(bonfire_id)
            for intensity, ids in by_intensity.items():
                bonfires.set_intensity(ids, intensity)
            bonfires.set_lit([i for i, (lit, _n) in staged.items() if lit], True)
            bonfires.set_lit([i for i, (lit, _n) in staged.items() if not lit], False)

        return commit
