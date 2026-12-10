"""
Character operations for Sekiro: copy, transfer, swap, delete, export, import.

A slot moves together with its load-screen summary record and in-use flag
(slot.py), which the load screen reads instead of the slot. A character written into another
save gets that save's Steam64 ID in section 1001.

Export file (.sekc):
  [4]  magic "SEKC"
  [4]  u32 version
  [4]  u32 slot size, then the slot data
  [4]  u32 summary record size, then the record
  [16] MD5 of everything before it
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from .save import SekiroSave
from .slot import SUMMARY_EMPTY, SekiroSlot

_EXPORT_MAGIC = b"SEKC"
_EXPORT_VERSION = 1
_MD5_SIZE = 16


def _check_bounds(slot_index: int) -> None:
    if not 0 <= slot_index < SekiroSave.CHARACTER_SLOTS:
        raise IndexError(
            f"Slot {slot_index} out of range (0-{SekiroSave.CHARACTER_SLOTS - 1})"
        )


def _source(save: SekiroSave, slot_index: int) -> SekiroSlot:
    _check_bounds(slot_index)
    char = save.characters[slot_index]
    if char is None:
        raise ValueError(f"Slot {slot_index + 1} is empty")
    return char


def _place(
    save: SekiroSave, slot_index: int, data: bytearray, record: bytes
) -> SekiroSlot:
    char = SekiroSlot(slot_index, data)
    if char.is_empty:
        raise ValueError("Character data is empty")
    owner = save.steam_id
    if owner:
        char.steam_id = owner
    save.set_character(slot_index, char)
    save.summaries.write(slot_index, record)
    save.summaries.set_in_use(slot_index, True)
    return char


def copy_slot(save: SekiroSave, from_slot: int, to_slot: int) -> None:
    """Copy a character from one slot to another in the same save."""
    _check_bounds(to_slot)
    if from_slot == to_slot:
        raise ValueError("Source and destination slots cannot be the same")
    src = _source(save, from_slot)
    _place(save, to_slot, bytearray(src.get_raw()), save.summaries.read(from_slot))


def swap_slots(save: SekiroSave, slot_a: int, slot_b: int) -> None:
    """Swap two character slots and their summary records."""
    _check_bounds(slot_a)
    _check_bounds(slot_b)
    if slot_a == slot_b:
        raise ValueError("Cannot swap a slot with itself")
    char_a, char_b = save.characters[slot_a], save.characters[slot_b]
    rec_a, rec_b = save.summaries.read(slot_a), save.summaries.read(slot_b)
    save.set_character(slot_a, char_b)
    save.set_character(slot_b, char_a)
    save.summaries.write(slot_a, rec_b)
    save.summaries.write(slot_b, rec_a)
    use_a, use_b = save.summaries.in_use(slot_a), save.summaries.in_use(slot_b)
    save.summaries.set_in_use(slot_a, use_b)
    save.summaries.set_in_use(slot_b, use_a)


def delete_slot(save: SekiroSave, slot_index: int) -> None:
    """Clear a character slot and its summary record."""
    _check_bounds(slot_index)
    save.set_character(slot_index, None)
    save.summaries.write(slot_index, SUMMARY_EMPTY)
    save.summaries.set_in_use(slot_index, False)


def transfer_slot(
    source_save: SekiroSave, from_slot: int, target_save: SekiroSave, to_slot: int
) -> None:
    """Copy a character into another save, taking over that save's Steam64 ID."""
    _check_bounds(to_slot)
    src = _source(source_save, from_slot)
    if len(src.get_raw()) != target_save.slot_size():
        raise ValueError("Slot sizes of the two saves differ")
    _place(
        target_save,
        to_slot,
        bytearray(src.get_raw()),
        source_save.summaries.read(from_slot),
    )


def export_character(
    save: SekiroSave, slot_index: int, output_path: str | Path
) -> None:
    """Write a character slot and its summary record to a .sekc file."""
    char = _source(save, slot_index)
    data = bytes(char.get_raw())
    record = save.summaries.read(slot_index)
    body = (
        _EXPORT_MAGIC
        + struct.pack("<II", _EXPORT_VERSION, len(data))
        + data
        + struct.pack("<I", len(record))
        + record
    )
    Path(output_path).write_bytes(body + hashlib.md5(body).digest())


def read_character_file(
    save: SekiroSave, input_path: str | Path
) -> tuple[bytearray, bytes]:
    """Slot data and summary record of a .sekc file that fits save."""
    raw = Path(input_path).read_bytes()
    body, checksum = raw[:-_MD5_SIZE], raw[-_MD5_SIZE:]
    if body[:4] != _EXPORT_MAGIC:
        raise ValueError("Not a Sekiro character file")
    if hashlib.md5(body).digest() != checksum:
        raise ValueError("Checksum mismatch - file may be corrupted")
    version, size = struct.unpack_from("<II", body, 4)
    if version != _EXPORT_VERSION:
        raise ValueError(f"Unsupported character file version: {version}")
    if size != save.slot_size():
        raise ValueError(
            f"Slot data size mismatch: expected {save.slot_size()} bytes, got {size}"
        )
    pos = 12
    data = bytearray(body[pos : pos + size])
    pos += size
    (record_size,) = struct.unpack_from("<I", body, pos)
    pos += 4
    record = body[pos : pos + record_size]
    if pos + record_size != len(body):
        raise ValueError("Character file has trailing or missing data")
    if SekiroSlot(slot_index=0, data=bytearray(data)).is_empty:
        raise ValueError("Character data is empty")
    return data, record


def import_character_data(
    save: SekiroSave, slot_index: int, data: bytearray, record: bytes
) -> SekiroSlot:
    """Place data read by read_character_file into a slot."""
    _check_bounds(slot_index)
    return _place(save, slot_index, data, record)


def import_character(
    save: SekiroSave, slot_index: int, input_path: str | Path
) -> SekiroSlot:
    """Load a .sekc file into a slot."""
    _check_bounds(slot_index)
    data, record = read_character_file(save, input_path)
    return _place(save, slot_index, data, record)
