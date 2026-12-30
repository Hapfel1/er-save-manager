"""
DS3 NPCs tab - revive or kill NPCs.

Every NPC has a five-flag state range (npcs.json alive_flag to last_flag)
driven by the game's common NPC events (common_func 20006000-20006002):
  alive_flag      alive and friendly
  alive_flag + 1  hostile
  alive_flag + 2  hostile (the variant some NPCs use when provoked)
  dead_flag       dead (alive_flag + 3)
The events clear the whole range before setting one flag, so exactly one is
on at a time. Revive and Kill do the same; quest progress flags outside the
range are left alone, except for an NPC whose own events read its quest
state for alive/dead (npcs.json quest = [lo, hi, alive state, dead state]):
Revive and Kill set that range the way the game's revive and kill events do.

A killed NPC also has its death bit set in the map's character state
(npcs.json chr_bits, see DS3Slot.character_dead). The game spawns it dead
from that bit and its death event sets the dead flag again, so Revive clears
the bits too. Kill leaves them: the dead flag alone makes the events remove
the NPC.

Revive and Kill stage the change (rows marked " *"); Apply All writes it.
Staging claims the flags and death bits the action writes (pending.claim):
flag ids, and ("chr", byte offset, mask) for death bits.
Quest Progress has its own Apply and writes at once.
"""

from __future__ import annotations

import json
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS3.slot import LayoutError
from er_save_manager.games.DS3.tabs.style import make_tree
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import (
    PendingPage,
    StageError,
    claim,
    guard_before_write,
    save_writable,
    write_failed,
)
from er_save_manager.ui.toast import notify
from er_save_manager.ui.utils import game_blocks_write

_QUESTS_STALE = (
    "The save was reloaded from disk. Close this window and open Quests again."
)


def _game_blocks_write(parent) -> bool:
    return game_blocks_write(parent, "darksoulsiii.exe", "Dark Souls III")


_DATA_DIR = Path(__file__).parent.parent / "data"
_PAGE = "NPCs"

# Offsets of the two hostile states from alive_flag.
_HOSTILE_OFFSETS = (1, 2)


def _backup_and_save(ds3_save, save_path: Path, op: str) -> None:
    from er_save_manager.backup.manager import BackupManager

    BackupManager(save_path).create_backup(operation=op, save=None)
    ds3_save.save_to_file(save_path)


def _npc_state(char, npc: dict) -> str:
    if char.get_flag(npc["dead_flag"]):
        return "Dead"
    if any(char.get_flag(npc["alive_flag"] + off) for off in _HOSTILE_OFFSETS):
        return "Hostile"
    if char.get_flag(npc["alive_flag"]):
        return "Alive"
    # Nothing set yet: the NPC's area has not been loaded on this character.
    return "Not met"


def _clear_death_bits(char, npc: dict) -> None:
    for part in npc.get("chr_bits", []):
        char.set_character_dead(part["map"], part["bit"], False)


def _state_noop(char, npc: dict, revive: bool) -> bool:
    """True when Revive or Kill would leave every flag and death bit as it
    is. Raises LayoutError when a revive cannot read the death bits."""
    flag = npc["alive_flag"] if revive else npc["dead_flag"]
    if any(
        char.get_flag(f) != (f == flag)
        for f in range(npc["alive_flag"], npc["last_flag"] + 1)
    ):
        return False
    if "quest" in npc:
        lo, hi, alive, dead = npc["quest"]
        state = alive if revive else dead
        if any(char.get_flag(f) != (f == state) for f in range(lo, hi + 1)):
            return False
    if revive:
        return not any(
            char.character_dead(part["map"], part["bit"])
            for part in npc.get("chr_bits", [])
        )
    return True


def _npc_keys(char, npc: dict, revive: bool) -> set:
    """Claim keys of the flags and death bits Revive or Kill writes. Death
    bits the save cannot locate are left out: the commit cannot write them."""
    keys: set = set(range(npc["alive_flag"], npc["last_flag"] + 1))
    if "quest" in npc:
        lo, hi = npc["quest"][:2]
        keys.update(range(lo, hi + 1))
    if revive:
        for part in npc.get("chr_bits", []):
            try:
                pos = char.character_bit(part["map"], part["bit"])
            except LayoutError:
                pos = None
            if pos is not None:
                keys.add(("chr", *pos))
    return keys


def _set_state(char, npc: dict, revive: bool) -> None:
    flag = npc["alive_flag"] if revive else npc["dead_flag"]
    for f in range(npc["alive_flag"], npc["last_flag"] + 1):
        char.set_flag(f, f == flag)
    if "quest" in npc:
        lo, hi, alive, dead = npc["quest"]
        state = alive if revive else dead
        for f in range(lo, hi + 1):
            char.set_flag(f, f == state)


class DS3NpcsTab:
    def __init__(
        self, parent, get_save, get_save_path, show_toast, register_pending=None
    ) -> None:
        self.parent = parent
        self._get_save = get_save
        self._get_save_path = get_save_path
        self._show_toast = show_toast
        self._register_pending = register_pending
        self._current_slot = -1
        self._npcs = json.loads((_DATA_DIR / "npcs.json").read_text(encoding="utf-8"))
        # NPC index -> staged action (True revive, False kill), only for NPCs
        # the action would change
        self._staged: dict[int, bool] = {}
        # Save the staged rows belong to; another save drops them
        self._staged_save = None

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, fg_color="transparent")
        outer.pack(fill="both", expand=True)

        ctk.CTkLabel(
            outer,
            text=(
                "Revive makes a dead or hostile NPC alive and friendly again; "
                "Kill marks them dead. Quest progress is not changed, so an NPC "
                "whose questline already moved on stays where it left them. "
                "Apply All writes the changes."
            ),
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
            wraplength=850,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 6))

        actions = ctk.CTkFrame(outer, fg_color="transparent")
        actions.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkButton(
            actions,
            text="Revive Selected",
            width=130,
            command=lambda: self._stage_selected(True),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="Kill Selected",
            width=130,
            fg_color=("gray55", "gray35"),
            command=lambda: self._stage_selected(False),
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            actions,
            text="Quest Progress",
            width=130,
            command=self._open_quests,
        ).pack(side="left", padx=(0, 8))
        self._status = ctk.CTkLabel(
            actions, text="", font=("Inter", 10), text_color=("gray40", "gray60")
        )
        self._status.pack(side="left", padx=8)

        frame, self._tree = make_tree(
            outer, [("name", "NPC", 360, "w"), ("state", "State", 100, "center")]
        )
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        for i, npc in enumerate(self._npcs):
            self._tree.insert("", "end", iid=str(i), values=(npc["name"], "--"))
        # Quest Progress writes flags at once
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
        for i, npc in enumerate(self._npcs):
            revive = self._staged.get(i)
            if revive is not None and self._noop(char, npc, revive):
                del self._staged[i]
            self._tree.set(str(i), "state", "--" if error else self._row_state(char, i))

    @staticmethod
    def _noop(char, npc: dict, revive: bool) -> bool:
        try:
            return _state_noop(char, npc, revive)
        except LayoutError:
            return False

    def _row_state(self, char, i: int) -> str:
        revive = self._staged.get(i)
        if revive is None:
            return _npc_state(char, self._npcs[i])
        return ("Alive" if revive else "Dead") + " *"

    # --- Writes ------------------------------------------------------------ #

    def _open_quests(self) -> None:
        from er_save_manager.data.quest_flags_db import load_quest_table
        from er_save_manager.games.DS3.event_flags import flag_infos
        from er_save_manager.games.DS3.quest_triggers import boss_names, quest_moves
        from er_save_manager.ui.quest_progress_dialog import QuestProgressDialog

        # The dialog writes the file itself; unapplied edits of any page
        # would be written later over its result.
        if not guard_before_write("open Quest Progress"):
            return
        save = self._get_save()
        save_path = self._get_save_path()
        char = self._char()
        if char is None or save_path is None:
            notify(self.parent, "Load a character first.", "warning")
            return
        if char.flags_error:
            CTkMessageBox.showerror(
                "NPCs Unavailable",
                f"Event flags cannot be edited for this character: {char.flags_error}",
                parent=self.parent,
            )
            return
        if _game_blocks_write(self.parent) or not save_writable():
            return
        slot = self._current_slot
        table = load_quest_table(_DATA_DIR / "quest_steps.json")
        moves = quest_moves()

        def flag_label(flag: int) -> str:
            info = flag_infos().get(flag)
            return info.label if info else moves.label(flag, table)

        def commit(_description: str) -> None:
            # After a failed write the save is reloaded; this dialog still
            # edits the old character.
            if self._get_save() is not save:
                raise RuntimeError(_QUESTS_STALE)
            try:
                _backup_and_save(save, save_path, f"ds3_quest_progress_slot_{slot + 1}")
            except Exception as exc:
                write_failed(exc, self.parent)
                raise RuntimeError(_QUESTS_STALE) from exc
            self._update_states()

        QuestProgressDialog.open(
            self.parent,
            char,
            save,
            save_path,
            slot,
            None,
            self._show_toast,
            quest_flags=table,
            commit=commit,
            apply_steps_between=True,
            apply_all=False,
            quest_moves=moves,
            flag_label=flag_label,
            boss_names=boss_names(),
            boss_page="NPCs & Bosses > Bosses",
        )

    def _stage_selected(self, revive: bool) -> None:
        rows = [int(i) for i in self._tree.selection()]
        if not rows:
            notify(self.parent, "Select one or more NPCs first.", "warning")
            return
        char = self._char()
        if char is None:
            notify(self.parent, "Load a character first.", "warning")
            return
        if char.flags_error:
            CTkMessageBox.showerror(
                "NPCs Unavailable",
                f"Event flags cannot be edited for this character: {char.flags_error}",
                parent=self.parent,
            )
            return
        try:
            noops = [_state_noop(char, self._npcs[i], revive) for i in rows]
        except LayoutError as exc:
            # Every NPC reads the same block, so this fails on the first one.
            CTkMessageBox.showerror("NPCs Unavailable", str(exc), parent=self.parent)
            return
        keys = set().union(*(_npc_keys(char, self._npcs[i], revive) for i in rows))
        self._drop(keys, keep=rows)
        for i, noop in zip(rows, noops, strict=True):
            if noop:
                self._staged.pop(i, None)
            else:
                self._staged[i] = revive
            self._tree.set(str(i), "state", self._row_state(char, i))
        claim(_PAGE, keys)

    def _claims(self) -> set:
        char = self._char()
        return set().union(
            *(_npc_keys(char, self._npcs[i], r) for i, r in self._staged.items())
        )

    def _drop(self, keys: set, keep=()) -> None:
        """Unstage the NPCs whose action writes any of keys, except rows keep."""
        char = self._char()
        for i, revive in list(self._staged.items()):
            if i not in keep and _npc_keys(char, self._npcs[i], revive) & keys:
                del self._staged[i]
                self._tree.set(str(i), "state", self._row_state(char, i))

    # --- Apply All --------------------------------------------------------- #

    def _details(self):
        char = self._char()
        if char is None or char.flags_error:
            return []
        return [
            (
                self._npcs[i]["name"],
                _npc_state(char, self._npcs[i]),
                "Alive" if revive else "Dead",
            )
            for i, revive in sorted(self._staged.items())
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
        staged = [(self._npcs[i], revive) for i, revive in self._staged.items()]
        # Revive clears death bits; reading them first fails before commit
        # changes anything when the character state block is unreadable.
        parts = [
            part for npc, revive in staged if revive for part in npc.get("chr_bits", [])
        ]
        try:
            for part in parts:
                char.character_dead(part["map"], part["bit"])
        except LayoutError as exc:
            raise StageError(str(exc)) from exc

        def commit() -> None:
            for npc, revive in staged:
                if revive:
                    _clear_death_bits(char, npc)
                _set_state(char, npc, revive)

        return commit
