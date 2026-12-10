"""
DS3 Character Management Tab

Copy, transfer, swap, delete, export, and import character slots.
"""

from __future__ import annotations

from pathlib import Path

from er_save_manager.games.character_management_base import (
    CharacterManagementTabBase,
)
from er_save_manager.ui.messagebox import CTkMessageBox

from . import character_ops
from .save import DS3Save


class DS3CharacterManagementTab(CharacterManagementTabBase):
    GAME_KEY = "dark_souls_3"
    GAME_NAME = "Dark Souls III"
    SETS_IN_USE_FLAG = True
    CHARACTER_SLOTS = DS3Save.CHARACTER_SLOTS
    FILE_EXT = ".ds3c"
    FILE_LABEL = "DS3 Character"
    SAVE_FILETYPE = ("DS3 save files", "*.sl2 *.co2 userdata*")

    def _char_name(self, save, slot):
        char = save.characters[slot]
        return None if char is None else char.name

    def _slot_label(self, save, slot):
        char = save.characters[slot]
        if char:
            return char.name
        return "Empty" if save.slot_available(slot) else "No File"

    def _copy(self, save, from_slot, to_slot):
        character_ops.copy_slot(save, from_slot, to_slot)

    def _swap(self, save, slot_a, slot_b):
        character_ops.swap_slots(save, slot_a, slot_b)

    def _delete(self, save, slot):
        character_ops.delete_slot(save, slot)

    def _export(self, save, slot, path):
        character_ops.export_character(save, slot, path)

    def _read_import(self, save, slot, path):
        return character_ops.read_character_file(save, slot, path)

    def _place_import(self, save, slot, data, path):
        character_ops.place_character(save, slot, data)

    def _open_target(self, path):
        try:
            return DS3Save.open_checked(path)
        except ValueError as e:
            CTkMessageBox.showerror(
                "Target Not Loaded",
                f"{Path(path).name} could not be loaded: {e}",
                parent=self.parent,
            )
            return None

    def _transfer(self, save, from_slot, target_save, to_slot):
        character_ops.transfer_slot(save, from_slot, target_save, to_slot)
