"""
DSR Character Management Tab

Copy, transfer, swap, delete, export, and import character slots.
"""

from __future__ import annotations

from er_save_manager.games.character_management_base import (
    CharacterManagementTabBase,
)
from er_save_manager.ui.messagebox import CTkMessageBox

from . import character_ops
from .save import CHARACTER_SLOTS, DSRSave


class DSRCharacterManagementTab(CharacterManagementTabBase):
    GAME_KEY = "dark_souls_remastered"
    GAME_NAME = "Dark Souls Remastered"
    SETS_IN_USE_FLAG = True
    CHARACTER_SLOTS = CHARACTER_SLOTS
    FILE_EXT = ".dsrc"
    FILE_LABEL = "DSR Character"
    SAVE_FILETYPE = ("DSR save files", "*.sl2 *.co2 userdata*")

    def _char_name(self, save, slot):
        char = save.characters[slot]
        return None if char is None else char.name

    def _slot_label(self, save, slot):
        char = save.characters[slot]
        return char.name if char else "Empty"

    def _copy(self, save, from_slot, to_slot):
        character_ops.copy_slot(save, from_slot, to_slot)

    def _swap(self, save, slot_a, slot_b):
        character_ops.swap_slots(save, slot_a, slot_b)

    def _delete(self, save, slot):
        character_ops.delete_slot(save, slot)

    def _export(self, save, slot, path):
        character_ops.export_character(save, slot, path)

    def _read_import(self, save, slot, path):
        return character_ops.read_character_file(path)

    def _check_import(self, data, save):
        return self._slot_format_ok(data, save)

    def _place_import(self, save, slot, data, path):
        character_ops.import_character_data(save, slot, data)

    def _open_target(self, path):
        try:
            return DSRSave.from_file(path)
        except Exception as e:
            CTkMessageBox.showerror(
                "Load Failed",
                f"Could not load target save:\n{str(e)}",
                parent=self.parent,
            )
            return None

    def _check_transfer(self, save, from_slot, target_save):
        return self._slot_format_ok(save.characters[from_slot].get_raw(), target_save)

    def _transfer(self, save, from_slot, target_save, to_slot):
        character_ops.transfer_slot(save, from_slot, target_save, to_slot)

    def _slot_format_ok(self, data: bytes, target_save: DSRSave) -> bool:
        try:
            character_ops.check_slot_format(data, target_save)
        except ValueError as e:
            CTkMessageBox.showerror("Game Version Mismatch", str(e), parent=self.parent)
            return False
        return True
