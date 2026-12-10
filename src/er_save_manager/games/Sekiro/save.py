"""
Sekiro save file - top-level access.

10 character slots (entries 0-9) + the global entry (10) with the settings
and the load-screen slot summaries. See parser.py and slot.py.
"""

from __future__ import annotations

import struct
from pathlib import Path

from .parser import CHARACTER_SLOTS, GLOBAL_ENTRY, SekiroParser
from .slot import SekiroSlot, SlotSummaries

# u64 Steam64 ID of the account that owns the save, in the global entry.
_GLOBAL_STEAM_ID = 0x24


class SekiroSave:
    """
    Complete Sekiro save file.

    Modifications write through to the slot and global bytearrays; call
    save_to_file to persist.
    """

    CHARACTER_SLOTS = CHARACTER_SLOTS

    def __init__(self, parser: SekiroParser) -> None:
        self._parser = parser
        self.characters: list[SekiroSlot | None] = []
        for i in range(CHARACTER_SLOTS):
            slot = SekiroSlot(i, parser.get_entry(i))
            self.characters.append(None if slot.is_empty else slot)
        self.summaries = SlotSummaries(parser.get_entry(GLOBAL_ENTRY), CHARACTER_SLOTS)

    @classmethod
    def from_file(cls, path: str | Path) -> SekiroSave:
        return cls(SekiroParser.from_file(path))

    @classmethod
    def from_bytes(cls, raw: bytes) -> SekiroSave:
        return cls(SekiroParser.from_bytes(raw))

    @property
    def steam_id(self) -> int:
        return struct.unpack_from(
            "<Q", self._parser.get_entry(GLOBAL_ENTRY), _GLOBAL_STEAM_ID
        )[0]

    def slot_size(self) -> int:
        return self._parser.entry_size(0)

    def set_character(self, index: int, slot: SekiroSlot | None) -> None:
        """Put a slot (or an empty one for None) at index."""
        if slot is None:
            data = bytearray(self._parser.entry_size(index))
        else:
            slot.slot_index = index
            data = slot.get_raw()
        self._parser.set_entry(index, data)
        self.characters[index] = slot

    def get_character(self, slot: int) -> SekiroSlot | None:
        if not 0 <= slot < CHARACTER_SLOTS:
            raise IndexError(f"Slot {slot} out of range (0-9)")
        return self.characters[slot]

    def to_bytes(self) -> bytes:
        return self._parser.to_bytes()

    def save_to_file(self, path: str | Path) -> None:
        self._parser.save_to_file(path)
