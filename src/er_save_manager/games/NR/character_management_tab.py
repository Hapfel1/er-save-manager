"""
Nightreign Character Management Tab

Copy, transfer, swap, delete, export, and import character slots.
"""

from __future__ import annotations

from pathlib import Path

from er_save_manager.games.character_management_base import (
    CharacterManagementTabBase,
)
from er_save_manager.games.game_profiles import PROFILES_BY_KEY
from er_save_manager.ui.messagebox import CTkMessageBox

from . import character_ops
from .character_ops import CHARACTER_SLOTS, summary_name
from .parser import NightreignSave


def _target_problem(target_path: str) -> str | None:
    """Why a transfer target is not a whole Nightreign save, None when the
    parser may read it."""
    from er_save_manager.games.save_identify import identify_game, incomplete_reason

    name = Path(target_path).name
    if incomplete_reason(target_path):
        return f"{name} is not a complete save file. It is empty or cut off."
    game = identify_game(target_path)
    if game is not None and game != "nightreign":
        profile = PROFILES_BY_KEY.get(game)
        if profile is None:
            return f"{name} is a save of another game, not a Nightreign save."
        article = "an" if profile.name[0] in "AEIOU" else "a"
        return f"{name} is {article} {profile.name} save, not a Nightreign save."
    return None


def _ask_overwrite(parent, message: str) -> tuple[bool, bool]:
    """(overwrite, keep the slot's Deep of Night rank)."""
    import customtkinter as ctk

    from er_save_manager.ui import dialog_style as ds

    dialog = ds.create(parent, "Overwrite?")
    result = {"go": False}
    keep = ctk.BooleanVar(value=False)

    def close(go: bool):
        result["go"] = go
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill="both", expand=True, padx=20, pady=16)
    ds.button_row(
        main,
        [
            {"text": "Cancel", "command": lambda: close(False), "primary": False},
            {"text": "Overwrite", "command": lambda: close(True)},
        ],
    )
    ds.header(main, message.split("\n")[0], icon="?", icon_color=ds.INFO)
    ctk.CTkLabel(
        main,
        text=message.split("\n")[-1],
        font=ds.FONT,
        wraplength=420,
        justify="left",
    ).pack(anchor="w", pady=(10, 6))
    ctk.CTkCheckBox(
        main,
        text="Keep this slot's Deep of Night rank",
        font=ds.FONT,
        variable=keep,
    ).pack(anchor="w", pady=(4, 0))
    ctk.CTkLabel(
        main,
        text="If left unchecked, the character starts a new rank the next "
        "time it goes online.",
        font=ds.SMALL,
        text_color=ds.MUTED,
        wraplength=420,
        justify="left",
    ).pack(anchor="w", pady=(4, 0))
    ds.finish(dialog, parent, min_width=460)
    dialog.wait_window()
    return result["go"], result["go"] and keep.get()


class NRCharacterManagementTab(CharacterManagementTabBase):
    GAME_KEY = "nightreign"
    GAME_NAME = "Nightreign"
    SETS_IN_USE_FLAG = True
    CHARACTER_SLOTS = CHARACTER_SLOTS
    FILE_EXT = ".nrc"
    FILE_LABEL = "Nightreign Character"
    SAVE_FILETYPE = ("Nightreign save files", "*.sl2 *.co2 *.db2")
    SLOT_PREFIX = ""
    # Set by the overwrite prompt, read once by the next copy, transfer or
    # import.
    _keep_rank = False

    def _take_keep_rank(self) -> bool:
        keep, self._keep_rank = self._keep_rank, False
        return keep

    def _confirm_overwrite(self, message):
        go, self._keep_rank = _ask_overwrite(self.parent, message)
        return go

    def _char_name(self, save, slot):
        entry = save.slots[slot]
        if entry.is_empty():
            return None
        if entry.is_unreadable:
            return summary_name(save, slot) or entry.player_name
        return entry.player_name

    def _slot_label(self, save, slot):
        return self._char_name(save, slot) or "Empty"

    def _write(self, save, path):
        save.write_file(path)

    def _copy(self, save, from_slot, to_slot):
        character_ops.copy_slot(
            save, from_slot, to_slot, keep_rank=self._take_keep_rank()
        )

    def _swap(self, save, slot_a, slot_b):
        character_ops.swap_slots(save, slot_a, slot_b)

    def _delete(self, save, slot):
        character_ops.delete_slot(save, slot)

    def _export(self, save, slot, path):
        character_ops.export_character(save, slot, path)

    def _read_import(self, save, slot, path):
        return character_ops.read_character_file(
            path, len(save.entries[slot].decrypted)
        )

    def _import_error(self, path, exc):
        return f"{Path(path).name} cannot be imported. {exc}"

    def _place_import(self, save, slot, data, path):
        character_ops.import_character(
            save, slot, Path(path), keep_rank=self._take_keep_rank()
        )

    def _open_target(self, path):
        problem = _target_problem(path)
        if problem is None:
            try:
                return NightreignSave.from_file(path)
            except Exception:
                problem = (
                    f"{Path(path).name} is not a Nightreign save file, "
                    "or it is damaged."
                )
        CTkMessageBox.showerror("Load Failed", problem, parent=self.parent)
        return None

    def _confirm_transfer_target(self, target_save, to_slot, target_path):
        target_slot = target_save.slots[to_slot]
        if target_slot.is_empty():
            return self._confirm_empty_target(to_slot)
        return self._confirm_overwrite(
            f"Slot {to_slot + 1} of {Path(target_path).name} contains "
            f"'{target_slot.player_name}'.\n\nOverwrite?"
        )

    def _transfer(self, save, from_slot, target_save, to_slot):
        character_ops.transfer_slot(
            save, from_slot, target_save, to_slot, keep_rank=self._take_keep_rank()
        )
