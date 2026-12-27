"""
DS2 boss panel: shows each boss's state and stages repairing invalid records,
returning defeated bosses to their arenas, kills and defeat counts for Apply
All.
"""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from er_save_manager.games.DS2.bonfire_database import BONFIRES
from er_save_manager.games.DS2.save import (
    BOSS_MAX_DEFEATS,
    BossState,
    BossStates,
    BossStatus,
    DS2Save,
    SlotState,
)
from er_save_manager.games.DS2.staged import StagedPanel, marked
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.pending import Change, StageError
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.validation.numbers import parse_whole

# What a staged boss is compared by: defeats, gone from arena, status, problem
_Target = tuple[int, bool, BossStatus, str | None]


def _state_text(state: BossState) -> str:
    if state.status is BossStatus.INVALID:
        return f"Invalid: {state.problem}"
    return state.status.value


def _target(state: BossState) -> _Target:
    return state.defeats, state.gone_from_arena, state.status, state.problem


def _by_row(bosses: BossStates) -> dict[int, BossState]:
    return {s.fight.row_id: s for s in bosses.states()}


def _realize(bosses: BossStates, targets: dict[int, _Target]) -> None:
    """Change the records of each boss in targets to reach its target state:
    kill or respawn, then repair, then the defeat count."""
    now = _by_row(bosses)
    bosses.kill([r for r, t in targets.items() if t[1] and not now[r].gone_from_arena])
    bosses.respawn(
        [r for r, t in targets.items() if not t[1] and now[r].gone_from_arena]
    )
    now = _by_row(bosses)
    bosses.repair(
        [
            r
            for r, t in targets.items()
            if t[2] is not BossStatus.INVALID and now[r].status is BossStatus.INVALID
        ]
    )
    now = _by_row(bosses)
    for row_id, target in targets.items():
        if target[0] >= 1 and now[row_id].defeats != target[0]:
            bosses.set_defeats([row_id], target[0])


class DS2BossPanel(StagedPanel):
    """
    Args:
        parent: parent widget the panel is built into.
        get_save: callable returning the current DS2Save, or None if unloaded.
        get_slot_index: callable returning the currently selected slot index.
        register_pending: callable(PendingPage) that adds the page to the
            main window's Apply All bar.
    """

    page_name = "Bosses"

    def __init__(self, parent, get_save, get_slot_index, register_pending=None) -> None:
        self.parent = parent
        self.get_save = get_save
        self.get_slot_index = get_slot_index
        self._init_staging(register_pending)

    def setup_ui(self) -> None:
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(header, text="Bosses", font=("Inter", 13, "bold")).pack(
            side="left"
        )
        self._summary_label = ctk.CTkLabel(header, text="")
        self._summary_label.pack(side="left", padx=(12, 0))

        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._repair_button = ctk.CTkButton(
            buttons, text="Repair Selected", command=self._on_repair, height=32
        )
        self._repair_button.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self._repair_all_button = ctk.CTkButton(
            buttons,
            text="Repair All Invalid",
            command=self._on_repair_all,
            height=32,
        )
        self._repair_all_button.pack(side="left", fill="x", expand=True, padx=3)
        self._respawn_button = ctk.CTkButton(
            buttons, text="Respawn Selected", command=self._on_respawn, height=32
        )
        self._respawn_button.pack(side="left", fill="x", expand=True, padx=3)
        self._kill_button = ctk.CTkButton(
            buttons, text="Kill Selected", command=self._on_kill, height=32
        )
        self._kill_button.pack(side="left", fill="x", expand=True, padx=(3, 0))

        defeats_row = ctk.CTkFrame(self.parent, fg_color="transparent")
        defeats_row.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(defeats_row, text="Defeats:").pack(side="left", padx=(0, 4))
        self._defeats_var = ctk.StringVar(value="1")
        self._defeats_var.trace_add("write", lambda *_: self._update_buttons())
        ctk.CTkEntry(defeats_row, textvariable=self._defeats_var, width=70).pack(
            side="left"
        )
        self._set_defeats_button = ctk.CTkButton(
            defeats_row,
            text="Set Defeats",
            command=self._on_set_defeats,
            width=110,
        )
        self._set_defeats_button.pack(side="left", padx=6)

        # Per-button details live in tooltips so the list keeps its rows in a
        # short window
        repair_tip = (
            "Completes the records of a partly credited kill, for example one "
            "made in another player's world, so the boss counts as defeated. "
            "Also brings back fight enemies that stay missing while their boss "
            "is alive, which leaves health on the boss bar after everything is "
            "dead."
        )
        add_tooltip(self._repair_button, repair_tip)
        add_tooltip(self._repair_all_button, repair_tip)
        add_tooltip(
            self._respawn_button,
            "Puts a defeated boss back in its arena like a Bonfire Ascetic, "
            "without raising the bonfire's intensity.",
        )
        add_tooltip(
            self._kill_button,
            "Records a win and removes the boss from its arena, without souls, "
            "drops or other rewards.",
        )
        add_tooltip(
            self._set_defeats_button,
            f"Changes the kill counter (1 to {BOSS_MAX_DEFEATS}) and marks the "
            "boss as defeated without removing it from its arena.",
        )
        ctk.CTkLabel(
            self.parent,
            text=(
                "A bonfire accepts Bonfire Ascetics only once every boss listed "
                "with it is defeated; the Ascetic Bonfire column names the ones "
                "still missing. Hover a button for what it changes."
            ),
            text_color=("gray40", "gray60"),
            font=("Inter", 11),
            wraplength=900,
            justify="left",
        ).pack(side="bottom", anchor="w", padx=10)

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=("name", "state", "defeats", "bonfire"),
            show="headings",
            height=8,
            selectmode="extended",
        )
        self._tree.heading("name", text="Boss")
        self._tree.heading("state", text="State")
        self._tree.heading("defeats", text="Defeats")
        self._tree.heading("bonfire", text="Ascetic Bonfire")
        self._tree.column("name", width=260)
        self._tree.column("state", width=300)
        self._tree.column("defeats", width=70, anchor="center")
        self._tree.column("bonfire", width=300)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(self._tree)

        self._states: list[BossState] = []
        self._has_character = False
        self.refresh()

    def refresh(self) -> None:
        save = self._sync_staged()
        self._tree.delete(*self._tree.get_children())
        bosses = save.bosses(self.get_slot_index()) if save is not None else None

        self._saved: dict[int, BossState] = {}
        self._states = []
        self._has_character = False
        if bosses is None:
            self._summary_label.configure(text="No boss data in this slot")
            self._update_buttons()
            return

        self._saved = _by_row(bosses)
        for index in range(len(self._saved)):
            self._tree.insert("", "end", iid=str(index), values=("", "", "", ""))
        slot = self.get_slot_index()
        self._has_character = (
            save.slot_state(slot) is SlotState.CHARACTER
            and save.slot_lock_reason(slot) is None
        )
        self._states = self._preview()
        self._render()
        self._tree.sorter.apply()

    def _preview(self, op: Callable[[BossStates], object] | None = None):
        """Boss states with the staged changes and then op applied, worked
        out on a copy of the slot."""
        save: DS2Save = self.get_save()
        slot = self.get_slot_index()
        if not self._staged and op is None:
            return list(self._saved.values())
        with save.scratch_slot(slot):
            bosses = save.bosses(slot)
            _realize(bosses, self._staged)
            if op is not None:
                op(bosses)
            return bosses.states()

    def _render(self) -> None:
        # The Ascetic of a bonfire is refused until every boss sharing its
        # bonfire id has a defeat count
        undefeated: dict[int, list[str]] = {}
        for state in self._states:
            if not state.defeats:
                undefeated.setdefault(state.fight.bonfire_id, []).append(state.name)
        for index, state in enumerate(self._states):
            bonfire = BONFIRES.get(state.fight.bonfire_id, "")
            missing = [
                name
                for name in undefeated.get(state.fight.bonfire_id, [])
                if name != state.name
            ]
            if bonfire and missing and state.defeats:
                bonfire += f" (needs {', '.join(missing)})"
            self._tree.item(
                str(index),
                values=(
                    state.name,
                    marked(_state_text(state), state.fight.row_id in self._staged),
                    state.defeats,
                    bonfire,
                ),
            )
        defeated = sum(1 for s in self._states if s.defeats)
        invalid = sum(1 for s in self._states if s.status is BossStatus.INVALID)
        summary = f"{defeated} of {len(self._states)} defeated"
        if invalid:
            summary += f", {invalid} invalid"
        self._summary_label.configure(text=summary)
        self._update_buttons()

    def _selected(self) -> list[BossState]:
        return [self._states[int(row)] for row in self._tree.selection()]

    def _update_buttons(self) -> None:
        """Enable each button only when it would change something."""
        picked = self._selected()
        can_repair = any(s.status is BossStatus.INVALID for s in picked)
        any_invalid = any(s.status is BossStatus.INVALID for s in self._states)
        can_respawn = any(s.gone_from_arena for s in picked)
        defeats = self._defeats_value()
        can_set_defeats = defeats is not None and any(
            s.defeats != defeats or s.status is BossStatus.INVALID for s in picked
        )
        for button, enabled in (
            (self._repair_button, can_repair),
            (self._repair_all_button, any_invalid),
            (self._respawn_button, can_respawn),
            (self._kill_button, any(not s.gone_from_arena for s in picked)),
            (self._set_defeats_button, can_set_defeats),
        ):
            button.configure(
                state="normal" if enabled and self._has_character else "disabled"
            )

    def _defeats_value(self) -> int | None:
        """The entered defeat count, or None when it is not a valid count."""
        try:
            value = parse_whole(self._defeats_var.get())
        except ValueError:
            return None
        return value if 1 <= value <= BOSS_MAX_DEFEATS else None

    def _claim_view(self, save: DS2Save, slot: int):
        return save.bosses(slot)

    def _row_keys(self, view, row: int, value) -> set:
        return set() if view is None else view.claim_keys([row])

    def _stage(self, op: Callable[[BossStates], object], row_ids: list[int]) -> None:
        """Apply op to the bosses row_ids on top of the staged changes and
        stage every boss whose state then differs from the save."""
        if self.get_save() is None or not self._saved:
            return
        self._states = self._preview(op)
        for state in self._states:
            row_id = state.fight.row_id
            if _target(state) == _target(self._saved[row_id]):
                self._staged.pop(row_id, None)
            else:
                self._staged[row_id] = _target(state)
        before = set(self._staged)
        self._claim(dict.fromkeys(row_ids))
        if set(self._staged) != before:
            self._states = self._preview()
        self._render()

    def _repair(self, states: list[BossState]) -> None:
        row_ids = [s.fight.row_id for s in states]
        self._stage(lambda bosses: bosses.repair(row_ids), row_ids)

    def _on_repair(self) -> None:
        self._repair([s for s in self._selected() if s.status is BossStatus.INVALID])

    def _on_repair_all(self) -> None:
        self._repair([s for s in self._states if s.status is BossStatus.INVALID])

    def _on_kill(self) -> None:
        row_ids = [s.fight.row_id for s in self._selected() if not s.gone_from_arena]
        self._stage(lambda bosses: bosses.kill(row_ids), row_ids)

    def _on_respawn(self) -> None:
        row_ids = [s.fight.row_id for s in self._selected() if s.gone_from_arena]
        self._stage(lambda bosses: bosses.respawn(row_ids), row_ids)

    def _on_set_defeats(self) -> None:
        defeats = self._defeats_value()
        if defeats is None:
            return
        row_ids = [s.fight.row_id for s in self._selected()]
        self._stage(lambda bosses: bosses.set_defeats(row_ids, defeats), row_ids)

    # --- Apply All --------------------------------------------------------- #

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        bosses = save.bosses(slot)
        if bosses is None:
            self._staged.clear()
            return
        for row_id, state in _by_row(bosses).items():
            if self._staged.get(row_id) == _target(state):
                del self._staged[row_id]

    @staticmethod
    def _detail_text(state: BossState) -> str:
        return f"{_state_text(state)}, {state.defeats} defeats"

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        return [
            (
                state.name,
                self._detail_text(self._saved[state.fight.row_id]),
                self._detail_text(state),
            )
            for state in self._states
            if state.fight.row_id in self._staged
        ]

    def _commit(self, save: DS2Save, slot: int):
        if save.bosses(slot) is None:
            raise StageError("No boss data in this slot.")
        targets = dict(self._staged)
        reached = {s.fight.row_id: _target(s) for s in self._preview()}
        if any(reached.get(row_id) != t for row_id, t in targets.items()):
            raise StageError(
                "The staged boss changes no longer match the save. Discard "
                "them and make them again."
            )

        def commit() -> None:
            _realize(save.bosses(slot), targets)

        return commit
