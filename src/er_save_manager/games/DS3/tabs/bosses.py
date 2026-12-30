"""
DS3 Bosses tab - boss defeat state editing.

Each boss has a "dead" event flag (the one the game's boss scripts check),
and the main-story bosses also have a "Defeated X" progression flag that
Firelink Shrine and NPC scripts read. The boss's death event also sets the
quest_flags, which NPC quests read and no event clears. Kill sets them all,
Respawn clears them all; no other flag in the block is touched. Flag ids come from bosses.json,
generated from the game's event scripts. Kill and Respawn stage the change
(rows marked " *"); Apply All writes it. Staging claims these flags
(pending.claim).
"""

from __future__ import annotations

import json
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS3.tabs.style import make_tree
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import PendingPage, StageError, claim
from er_save_manager.ui.toast import notify
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip

_DATA_DIR = Path(__file__).parent.parent / "data"
_PAGE = "Bosses"


def _set_boss(char, boss: dict, defeated: bool) -> None:
    for flag in _boss_flags(boss):
        char.set_flag(flag, defeated)


def _boss_flags(boss: dict) -> set[int]:
    flags = (boss["dead_flag"], boss.get("progress_flag"), *boss["quest_flags"])
    return {f for f in flags if f}


def _boss_noop(char, boss: dict, defeated: bool) -> bool:
    return all(char.get_flag(f) == defeated for f in _boss_flags(boss))


def _state_text(defeated: bool) -> str:
    return "Killed" if defeated else "Alive"


class DS3BossesTab:
    def __init__(self, parent, get_save, register_pending=None) -> None:
        self.parent = parent
        self._get_save = get_save
        self._register_pending = register_pending
        self._current_slot = -1
        self._bosses = json.loads(
            (_DATA_DIR / "bosses.json").read_text(encoding="utf-8")
        )
        # Boss index -> staged defeated state, only for bosses the change
        # would alter
        self._staged: dict[int, bool] = {}
        # Save the staged rows belong to; another save drops them
        self._staged_save = None

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, fg_color="transparent")
        outer.pack(fill="both", expand=True)

        actions = ctk.CTkFrame(outer, fg_color="transparent")
        actions.pack(fill="x", padx=10, pady=(0, 6))
        for text, command, primary in (
            ("Kill Selected", lambda: self._apply(True, selected=True), False),
            ("Respawn Selected", lambda: self._apply(False, selected=True), True),
            ("Kill All", lambda: self._apply(True, selected=False), False),
            ("Respawn All", lambda: self._apply(False, selected=False), True),
        ):
            ctk.CTkButton(
                actions,
                text=text,
                width=130,
                command=command,
                fg_color=None if primary else ("gray55", "gray35"),
            ).pack(side="left", padx=(0, 8))
        self._status = ctk.CTkLabel(
            actions, text="", font=("Inter", 10), text_color=("gray40", "gray60")
        )
        self._status.pack(side="left", padx=8)

        frame, self._tree = make_tree(
            outer,
            [
                ("name", "Boss", 300, "w"),
                ("area", "Area", 280, "w"),
                ("state", "State", 90, "center"),
            ],
        )
        for i, boss in enumerate(self._bosses):
            area = boss["area"] + (" (DLC)" if boss.get("dlc") else "")
            self._tree.insert("", "end", iid=str(i), values=(boss["name"], area, "--"))
        self._tree.bind("<Double-1>", self._on_double_click)
        ctk.CTkLabel(
            outer,
            text="Double-click toggles a boss.",
            font=("Inter", 10),
            text_color=("gray40", "gray60"),
        ).pack(side="bottom", anchor="w", padx=12, pady=(0, 10))
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        # Quest Progress in the NPCs page writes flags at once
        self.parent.bind("<Map>", lambda _e: self.refresh_view(), add="+")
        if self._register_pending is not None:
            self._register_pending(
                PendingPage(
                    _PAGE,
                    lambda: len(self._staged),
                    self._prepare,
                    self._discard,
                    details=self._details,
                    claims=self._claims,
                    drop_claims=self._drop,
                )
            )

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
            self._staged.clear()
        self._current_slot = slot_idx
        self._staged_save = save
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
        error = char.flags_error if char is not None else "no character loaded"
        self._status.configure(text=f"Unavailable: {error}" if error else "")
        if error:
            self._staged.clear()
        for i, boss in enumerate(self._bosses):
            defeated = self._staged.get(i)
            if defeated is not None and _boss_noop(char, boss, defeated):
                del self._staged[i]
            self._tree.set(str(i), "state", "--" if error else self._row_state(char, i))

    def _row_state(self, char, i: int) -> str:
        defeated = self._staged.get(i)
        if defeated is None:
            return _state_text(char.get_flag(self._bosses[i]["dead_flag"]))
        return _state_text(defeated) + " *"

    def _shown(self, char, i: int) -> bool:
        defeated = self._staged.get(i)
        if defeated is None:
            return char.get_flag(self._bosses[i]["dead_flag"])
        return defeated

    # --- Staging ----------------------------------------------------------- #

    def _on_double_click(self, event) -> None:
        row = self._tree.identify_row(event.y)
        char = self._char()
        if not row or char is None or char.flags_error:
            return
        i = int(row)
        self._stage([i], not self._shown(char, i))

    def _apply(self, defeated: bool, selected: bool) -> None:
        if selected:
            rows = [int(i) for i in self._tree.selection()]
            if not rows:
                notify(self.parent, "Select one or more bosses first.", "warning")
                return
        else:
            rows = list(range(len(self._bosses)))
        self._stage(rows, defeated)

    def _stage(self, rows: list[int], defeated: bool) -> None:
        if self._get_save() is None:
            notify(self.parent, "No DS3 save loaded.", "warning")
            return
        char = self._char()
        if char is None:
            notify(self.parent, "No character in this slot.", "warning")
            return
        if char.flags_error:
            CTkMessageBox.showerror(
                "Bosses Unavailable",
                f"Event flags cannot be edited for this character: {char.flags_error}",
                parent=self.parent,
            )
            return
        keys = set().union(*(_boss_flags(self._bosses[i]) for i in rows))
        self._drop(keys, keep=rows)
        for i in rows:
            if _boss_noop(char, self._bosses[i], defeated):
                self._staged.pop(i, None)
            else:
                self._staged[i] = defeated
            self._tree.set(str(i), "state", self._row_state(char, i))
        claim(_PAGE, keys)

    def _claims(self) -> set:
        return set().union(*(_boss_flags(self._bosses[i]) for i in self._staged))

    def _drop(self, keys: set, keep=()) -> None:
        """Unstage the bosses that write any of keys, except rows keep."""
        char = self._char()
        for i in list(self._staged):
            if i not in keep and _boss_flags(self._bosses[i]) & keys:
                del self._staged[i]
                self._tree.set(str(i), "state", self._row_state(char, i))

    # --- Apply All --------------------------------------------------------- #

    def _details(self):
        return [
            (self._bosses[i]["name"], _state_text(not d), _state_text(d))
            for i, d in sorted(self._staged.items())
        ]

    def _discard(self) -> None:
        self._staged.clear()
        self._update_states()

    def _prepare(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        if char.flags_error:
            raise StageError(
                f"Event flags cannot be edited for this character: {char.flags_error}"
            )
        bosses = [(self._bosses[i], d) for i, d in self._staged.items()]

        def commit() -> None:
            for boss, defeated in bosses:
                _set_boss(char, boss, defeated)

        return commit
