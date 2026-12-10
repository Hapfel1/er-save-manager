"""
Sekiro Character Management Tab

Copy, transfer, swap, delete, export, and import character slots.
"""

from __future__ import annotations

from er_save_manager.games.character_management_base import (
    CharacterManagementTabBase,
)
from er_save_manager.ui.messagebox import CTkMessageBox

from . import character_ops
from .save import SekiroSave
from .slot import SekiroSlot


def slot_label(char: SekiroSlot) -> str:
    """Name and play time, the load screen's way of telling slots apart."""
    hours, rest = divmod(char.play_time_seconds, 3600)
    return f"{char.name}, {hours}:{rest // 60:02d}"


class SekiroCharacterManagementTab(CharacterManagementTabBase):
    GAME_KEY = "sekiro"
    GAME_NAME = "Sekiro"
    CHARACTER_SLOTS = SekiroSave.CHARACTER_SLOTS
    FILE_EXT = ".sekc"
    FILE_LABEL = "Sekiro Character"
    SAVE_FILETYPE = ("Sekiro save files", "*.sl2 *.co2")

    def _char_name(self, save, slot):
        char = save.characters[slot]
        return None if char is None else char.name

    def _slot_label(self, save, slot):
        char = save.characters[slot]
        return slot_label(char) if char else "Empty"

    def _empty_slot_note(self, text: str) -> None:
        # Copy, transfer and import set the slot's in-use flag, so the load
        # screen shows a character written into a never-used slot
        return

    def _confirm_empty_target(self, to_slot: int) -> bool:
        return True

    def _copy(self, save, from_slot, to_slot):
        character_ops.copy_slot(save, from_slot, to_slot)

    def _swap(self, save, slot_a, slot_b):
        character_ops.swap_slots(save, slot_a, slot_b)

    def _delete(self, save, slot):
        character_ops.delete_slot(save, slot)

    def _export(self, save, slot, path):
        character_ops.export_character(save, slot, path)

    def _read_import(self, save, slot, path):
        return character_ops.read_character_file(save, path)

    def _place_import(self, save, slot, data, path):
        character_ops.import_character_data(save, slot, *data)

    def _open_target(self, path):
        try:
            return SekiroSave.from_file(path)
        except Exception as e:
            CTkMessageBox.showerror(
                "Load Failed",
                f"Could not load target save:\n{str(e)}",
                parent=self.parent,
            )
            return None

    def _check_transfer(self, save, from_slot, target_save):
        if save.slot_size() != target_save.slot_size():
            CTkMessageBox.showerror(
                "Game Version Mismatch",
                "The slot sizes of the two saves differ.",
                parent=self.parent,
            )
            return False
        return True

    def _transfer(self, save, from_slot, target_save, to_slot):
        character_ops.transfer_slot(save, from_slot, target_save, to_slot)
