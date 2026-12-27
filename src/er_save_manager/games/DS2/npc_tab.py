"""
DS2 NPC panel: shows which NPCs are hostile or dead and stages reviving or
calming them for Apply All.
"""

from __future__ import annotations

from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS2.npc_database import NPCS
from er_save_manager.games.DS2.save import DS2Save, NpcState, SlotState
from er_save_manager.games.DS2.staged import StagedPanel, marked
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import (
    Change,
    StageError,
    guard_before_write,
    save_writable,
    write_failed,
)
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import game_blocks_write


def _game_blocks_write(parent) -> bool:
    return game_blocks_write(parent, "darksoulsii.exe", "Dark Souls II")


def _slot_locked(parent, save: DS2Save, slot: int) -> bool:
    """Show why the slot cannot be edited and return True, if it cannot."""
    reason = save.slot_lock_reason(slot)
    if reason:
        CTkMessageBox.showerror("Slot Locked", reason, parent=parent)
    return reason is not None


_REVIVE = "revive"
_CALM = "calm"


def _state_text(dead: bool, hostile: bool) -> str:
    if dead:
        return "Dead"
    if hostile:
        return "Hostile"
    return "Alive"


class DS2NpcPanel(StagedPanel):
    """
    Args:
        parent: parent widget the panel is built into.
        get_save: callable returning the current DS2Save, or None if unloaded.
        get_slot_index: callable returning the currently selected slot index.
        get_save_path: callable returning the current save file path, for
            Quest Progress, which writes on its own.
        show_toast: callable(message, duration) for transient status messages.
        register_pending: callable(PendingPage) that adds the page to the
            main window's Apply All bar.
    """

    page_name = "NPCs"

    def __init__(
        self,
        parent,
        get_save,
        get_slot_index,
        get_save_path,
        show_toast,
        register_pending=None,
    ) -> None:
        self.parent = parent
        self.get_save = get_save
        self.get_slot_index = get_slot_index
        self.get_save_path = get_save_path
        self.show_toast = show_toast
        self._init_staging(register_pending)

    def setup_ui(self) -> None:
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(header, text="NPCs", font=("Inter", 13, "bold")).pack(side="left")
        self._summary_label = ctk.CTkLabel(header, text="")
        self._summary_label.pack(side="left", padx=(12, 0))
        ctk.CTkButton(
            header, text="Quest Progress", width=130, command=self._open_quests
        ).pack(side="right")
        # No textvariable: CTkEntry shows no placeholder while one is set
        self._search = ctk.CTkEntry(header, placeholder_text="Search names", width=200)
        self._search.pack(side="right", padx=(0, 12))
        self._search_text = ""
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<FocusOut>"):
            self._search.bind(event, self._on_search, add="+")

        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._revive_button = ctk.CTkButton(
            buttons, text="Revive Selected", command=self._on_revive, height=32
        )
        self._revive_button.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self._calm_button = ctk.CTkButton(
            buttons, text="Calm Selected", command=self._on_calm, height=32
        )
        self._calm_button.pack(side="left", fill="x", expand=True, padx=(3, 0))

        ctk.CTkLabel(
            self.parent,
            text=(
                "Revive clears the NPC's dead and hostile flags and kill counts. Calm "
                "clears the hostile flags only. In game, rest at a bonfire for a "
                "revived NPC to return."
            ),
            text_color=("gray40", "gray60"),
            font=("Inter", 11),
            wraplength=900,
            justify="left",
        ).pack(side="bottom", anchor="w", padx=10)

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=("name", "state"),
            show="headings",
            height=8,
            selectmode="extended",
        )
        self._tree.heading("name", text="NPC")
        self._tree.heading("state", text="State")
        self._tree.column("name", width=300)
        self._tree.column("state", width=110)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(self._tree)

        self._states: list[NpcState] = []
        self._has_character = False
        self.refresh()

    def _on_search(self, _event=None) -> None:
        # after_idle: a paste event fires before the text lands in the entry
        def check() -> None:
            text = self._search.get()
            if text != self._search_text:
                self._search_text = text
                self.refresh()

        self._search.after_idle(check)

    def refresh(self) -> None:
        save = self._sync_staged()
        self._tree.delete(*self._tree.get_children())
        npcs = save.npcs(self.get_slot_index()) if save is not None else None

        self._states = []
        self._has_character = False
        if npcs is None:
            self._summary_label.configure(text="No NPC data in this slot")
            self._update_buttons()
            return

        self._states = npcs.states()
        query = self._search_text.strip().lower()
        for index, state in enumerate(self._states):
            if query in state.entry.name.lower():
                self._tree.insert(
                    "", "end", iid=str(index), values=(state.entry.name, "")
                )
        slot = self.get_slot_index()
        self._has_character = (
            save.slot_state(slot) is SlotState.CHARACTER
            and save.slot_lock_reason(slot) is None
        )
        self._render()
        self._tree.sorter.apply()

    def _shown(self, state: NpcState) -> tuple[bool, bool]:
        """(dead, hostile) with the staged action applied."""
        action = self._staged.get(state.entry.name)
        if action == _REVIVE:
            return False, False
        if action == _CALM:
            return state.dead, False
        return state.dead, state.hostile

    def _render(self) -> None:
        for index, state in enumerate(self._states):
            if not self._tree.exists(str(index)):
                continue
            self._tree.set(
                str(index),
                "state",
                marked(
                    _state_text(*self._shown(state)),
                    state.entry.name in self._staged,
                ),
            )
        gone = sum(1 for s in self._states if any(self._shown(s)))
        self._summary_label.configure(text=f"{gone} hostile or dead")
        self._update_buttons()

    def _selected(self) -> list[NpcState]:
        return [self._states[int(row)] for row in self._tree.selection()]

    def _update_buttons(self) -> None:
        """Enable each button only when it would change something."""
        shown = [self._shown(s) for s in self._selected()]
        can_revive = any(dead or hostile for dead, hostile in shown)
        can_calm = any(hostile for _dead, hostile in shown)
        for button, enabled in (
            (self._revive_button, can_revive),
            (self._calm_button, can_calm),
        ):
            button.configure(
                state="normal" if enabled and self._has_character else "disabled"
            )

    def _claim_view(self, save: DS2Save, slot: int):
        return save.npcs(slot)

    def _row_keys(self, view, row: str, value) -> set:
        entry = next((e for e in NPCS if e.name == row), None)
        if view is None or entry is None:
            return set()
        return view.claim_keys(entry, calm=value == _CALM)

    def _on_revive(self) -> None:
        acted = {}
        for state in self._selected():
            if any(self._shown(state)):
                self._staged[state.entry.name] = acted[state.entry.name] = _REVIVE
        self._claim(acted)
        self._render()

    def _on_calm(self) -> None:
        acted = {}
        for state in self._selected():
            if self._shown(state)[1]:
                self._staged[state.entry.name] = acted[state.entry.name] = _CALM
        self._claim(acted)
        self._render()

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        npcs = save.npcs(slot)
        if npcs is None:
            self._staged.clear()
            return
        for state in npcs.states():
            action = self._staged.get(state.entry.name)
            if (action == _REVIVE and not (state.dead or state.hostile)) or (
                action == _CALM and not state.hostile
            ):
                del self._staged[state.entry.name]

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        return [
            (
                state.entry.name,
                _state_text(state.dead, state.hostile),
                _state_text(*self._shown(state)),
            )
            for state in self._states
            if state.entry.name in self._staged
        ]

    def _commit(self, save: DS2Save, slot: int):
        npcs = save.npcs(slot)
        if npcs is None:
            raise StageError("No NPC data in this slot.")
        staged = dict(self._staged)

        def commit() -> None:
            npcs.revive([n for n, action in staged.items() if action == _REVIVE])
            npcs.calm([n for n, action in staged.items() if action == _CALM])

        return commit

    def _open_quests(self) -> None:
        from er_save_manager.data.quest_flags_db import load_quest_table
        from er_save_manager.ui.quest_progress_dialog import QuestProgressDialog

        # The dialog writes the file itself; unapplied edits of any page
        # would be written later over its result.
        if not guard_before_write("open Quest Progress"):
            return
        save: DS2Save | None = self.get_save()
        save_path = self.get_save_path()
        if save is None or not save_path:
            self.show_toast("No save file loaded", duration=2000)
            return
        slot = self.get_slot_index()
        flags = save.event_flags(slot)
        if flags is None:
            self.show_toast("No event flag data in this slot", duration=2000)
            return
        if _game_blocks_write(self.parent):
            return
        if _slot_locked(self.parent, save, slot) or not save_writable():
            return

        def commit(_description: str) -> None:
            # The dialog has already changed the flags in memory: a failed
            # backup or write reloads the save, and the dialog still holds the
            # old one.
            try:
                self._backup(
                    save_path,
                    f"before_quest_progress_slot_{slot + 1}",
                    "quest_progress",
                )
                save.save_to_file(save_path)
            except Exception as exc:
                write_failed(exc, self.parent)
                raise RuntimeError(
                    "The save was reloaded from disk. Close this window and "
                    "open it again."
                ) from exc
            self.refresh()

        QuestProgressDialog.open(
            self.parent,
            flags,
            save,
            save_path,
            slot,
            None,
            self.show_toast,
            quest_flags=load_quest_table(
                Path(__file__).parent / "data" / "quest_steps.json"
            ),
            commit=commit,
            undo=True,
            apply_all=False,
        )

    def _backup(self, save_path, description: str, operation: str) -> None:
        """Raises when the backup fails, so the write does not go ahead."""
        from er_save_manager.backup.manager import BackupManager

        try:
            BackupManager(Path(save_path)).create_backup(
                description=description, operation=operation
            )
        except Exception as exc:
            raise RuntimeError(f"Backup failed: {exc}") from exc
