"""
DS2 invader panel: shows which NPC invaders and Forlorn are marked killed and
stages resetting them, so they invade again, for Apply All.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.games.DS2.npc_tab import DS2NpcPanel
from er_save_manager.games.DS2.save import DS2Save, InvaderState, SlotState
from er_save_manager.games.DS2.staged import marked
from er_save_manager.games.DS2.world_flags import area_name
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.pending import Change, StageError
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable


def _state_text(killed: bool | None) -> str:
    if killed is None:
        return "Area not reached"
    return "Killed" if killed else "Not killed"


class DS2InvaderPanel(DS2NpcPanel):
    """Same arguments as DS2NpcPanel."""

    page_name = "Invaders"

    def setup_ui(self) -> None:
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(header, text="Invaders", font=("Inter", 13, "bold")).pack(
            side="left"
        )
        self._summary_label = ctk.CTkLabel(header, text="")
        self._summary_label.pack(side="left", padx=(12, 0))

        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._reset_button = ctk.CTkButton(
            buttons, text="Reset Selected", command=self._on_reset, height=32
        )
        self._reset_button.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            self.parent,
            text=(
                "Reset clears the invader's kill count in that area, so the "
                "invasion can happen again. In game, rest at a bonfire or reload "
                "the area, then enter it in human form."
            ),
            text_color=("gray40", "gray60"),
            font=("Inter", 11),
            wraplength=900,
            justify="left",
        ).pack(side="bottom", anchor="w", padx=10)

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=("name", "area", "state", "condition"),
            show="headings",
            height=8,
            selectmode="extended",
        )
        for column, text, width in (
            ("name", "Invader", 220),
            ("area", "Area", 200),
            ("state", "State", 120),
            ("condition", "Condition", 260),
        ):
            self._tree.heading(column, text=text)
            self._tree.column(column, width=width)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(self._tree)

        self._states: list[InvaderState] = []
        self._has_character = False
        self.refresh()

    def refresh(self) -> None:
        save = self._sync_staged()
        self._tree.delete(*self._tree.get_children())
        npcs = save.npcs(self.get_slot_index()) if save is not None else None

        self._states = []
        self._has_character = False
        if npcs is None:
            self._summary_label.configure(text="No invader data in this slot")
            self._update_buttons()
            return

        self._states = npcs.invader_states()
        for index, state in enumerate(self._states):
            invader = state.invader
            self._tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    invader.name,
                    area_name(invader.map_id),
                    "",
                    invader.condition,
                ),
            )
        slot = self.get_slot_index()
        self._has_character = (
            save.slot_state(slot) is SlotState.CHARACTER
            and save.slot_lock_reason(slot) is None
        )
        self._render()
        self._tree.sorter.apply()

    def _killed(self, state: InvaderState) -> bool | None:
        return False if state.invader in self._staged else state.killed

    def _render(self) -> None:
        for index, state in enumerate(self._states):
            self._tree.set(
                str(index),
                "state",
                marked(_state_text(self._killed(state)), state.invader in self._staged),
            )
        killed = sum(1 for s in self._states if self._killed(s))
        self._summary_label.configure(text=f"{killed} killed")
        self._update_buttons()

    def _update_buttons(self) -> None:
        enabled = self._has_character and any(self._killed(s) for s in self._selected())
        self._reset_button.configure(state="normal" if enabled else "disabled")

    def _row_keys(self, view, row, value) -> set:
        return set() if view is None else view.invader_claim_keys(row)

    def _on_reset(self) -> None:
        acted = {}
        for state in self._selected():
            if self._killed(state):
                self._staged[state.invader] = acted[state.invader] = True
        self._claim(acted)
        self._render()

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        npcs = save.npcs(slot)
        if npcs is None:
            self._staged.clear()
            return
        for state in npcs.invader_states():
            if state.invader in self._staged and not state.killed:
                del self._staged[state.invader]

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        return [
            (
                f"{state.invader.name} ({area_name(state.invader.map_id)})",
                _state_text(state.killed),
                _state_text(False),
            )
            for state in self._states
            if state.invader in self._staged
        ]

    def _commit(self, save: DS2Save, slot: int):
        npcs = save.npcs(slot)
        if npcs is None:
            raise StageError("No invader data in this slot.")
        invaders = list(self._staged)

        def commit() -> None:
            npcs.reset_invaders(invaders)

        return commit
