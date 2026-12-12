"""Gaitem map record cut short (Elden Ring).

A torn write can drop 8 bytes from one weapon or armor record and leave an
extra empty record at the end of the map. Every record after the short one
is read at the wrong offset and the slot fails to parse. The repair puts the
8 bytes back into the record and drops the extra empty record, so nothing
after the map moves.

The map end comes from PlayerGameData, found by the character name and level
that CSProfileSummary holds for the slot. The lost bytes are zero except for
the part of the item id they cover, which is taken from the item types the
character has acquired (GaitemGameData).
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING

from er_save_manager.fixes.base import BaseFix, FixResult
from er_save_manager.parser.er_types import (
    _GAITEM_ARMOR_EXTRA,
    _GAITEM_BASE,
    _GAITEM_WEAPON_EXTRA,
)
from er_save_manager.parser.profile_sync import _PGD_LEVEL, _PGD_NAME
from er_save_manager.parser.user_data_x import (
    GAITEM_MAP_START,
    UserDataX,
    gaitem_map_count,
)

if TYPE_CHECKING:
    from er_save_manager.parser import Save

log = logging.getLogger(__name__)

SLOT_SIZE = 0x280000
# Bytes lost from the short record: the size of one empty record
_CUT = _GAITEM_BASE.size
_WEAPON = 0x80000000
_ARMOR = 0x90000000
_HANDLE_TYPES = (0x8, 0x9, 0xA, 0xB, 0xC)
# Live handles carry 0x008-0x00F in bits 16-27
_HANDLE_MID_MASK = 0x0F800000
_HANDLE_MID = 0x00800000
_EMPTY_IDS = (0, 0xFFFFFFFF)
_ID_START = 4
_ID_END = _GAITEM_BASE.size
# Weapon item id = base id + affinity * 100 + upgrade level
_MAX_UPGRADE = 25
_AFFINITY_STEP = 100
_AFFINITY_COUNT = 13
_TYPE_TAG_MASK = 0xF0000000
_ARMOR_TAG = 0x10000000


def _record_size(handle: int) -> int:
    kind = handle & 0xF0000000
    if handle == 0 or kind == 0xC0000000:
        return _GAITEM_BASE.size
    if kind == _WEAPON:
        return _GAITEM_BASE.size + _GAITEM_WEAPON_EXTRA.size
    return _GAITEM_BASE.size + _GAITEM_ARMOR_EXTRA.size


def _record_valid(handle: int, item_id: int) -> bool:
    if handle == 0:
        return item_id in _EMPTY_IDS
    return (handle >> 28) in _HANDLE_TYPES and (
        handle & _HANDLE_MID_MASK
    ) == _HANDLE_MID


def _walk(raw: bytes, pos: int, count: int, limit: int) -> int | None:
    """End of count valid records from pos, or None at the first bad one."""
    for _ in range(count):
        if pos + _GAITEM_BASE.size > limit:
            return None
        handle, item_id = _GAITEM_BASE.unpack_from(raw, pos)
        if not _record_valid(handle, item_id):
            return None
        pos += _record_size(handle)
    return pos


@dataclass
class GaitemMapRepair:
    record_offset: int  # slot-relative start of the short record
    handle: int
    record: bytes  # full record with the lost bytes restored
    short_size: int  # record size in the damaged slot
    empty_offset: int  # slot-relative start of the extra empty record
    slot_bytes: bytes  # repaired slot data

    @property
    def item_id(self) -> int:
        return _GAITEM_BASE.unpack_from(self.record)[1]


def _pgd_offset(slot_raw: bytes, name: str, level: int, limit: int) -> int | None:
    """Slot-relative PlayerGameData start, or None unless exactly one matches."""
    if not name:
        return None
    needle = name.encode("utf-16-le") + b"\x00\x00"
    found = []
    pos = slot_raw.find(needle, GAITEM_MAP_START + _PGD_NAME, limit)
    while pos != -1:
        pgd = pos - _PGD_NAME
        if struct.unpack_from("<I", slot_raw, pgd + _PGD_LEVEL)[0] == level:
            found.append(pgd)
        pos = slot_raw.find(needle, pos + 1, limit)
    return found[0] if len(found) == 1 else None


def _candidate_ids(slot: UserDataX, handle: int) -> set[int]:
    """Item ids a record of this handle type can hold, from GaitemGameData."""
    data = slot.gaitem_game_data
    acquired = [e.item_id for e in data.entries[: data.count]]
    if handle & 0xF0000000 == _ARMOR:
        return {i for i in acquired if i & _TYPE_TAG_MASK == _ARMOR_TAG}
    return {
        base + affinity * _AFFINITY_STEP + upgrade
        for base in acquired
        if base & _TYPE_TAG_MASK == 0
        for affinity in range(_AFFINITY_COUNT)
        for upgrade in range(_MAX_UPGRADE + 1)
    }


def _restored_records(kept: bytes, candidates: set[int]) -> set[bytes]:
    """
    Full records for each place the lost bytes can have been: lost id bytes
    from a matching candidate, every other lost byte zero, and the fields
    after the id (unk0x10, unk0x14) zero as on live records.
    """
    matches = {}
    records = set()
    for insert_at in range(_ID_START, len(kept) + 1):
        record = bytearray(kept[:insert_at] + bytes(_CUT) + kept[insert_at:])
        lost = range(insert_at, insert_at + _CUT)
        if any(record[i] for i in range(_ID_END, _ID_END + 8)):
            continue
        mask = bytes(
            0 if i + _ID_START in lost else 0xFF for i in range(_ID_END - _ID_START)
        )
        known = int.from_bytes(record[_ID_START:_ID_END], "little")
        key = (mask, known)
        if key not in matches:
            m = int.from_bytes(mask, "little")
            matches[key] = [c for c in candidates if c & m == known & m]
        for item_id in matches[key]:
            record[_ID_START:_ID_END] = item_id.to_bytes(4, "little")
            records.add(bytes(record))
    return records


def plan_repair(save: Save, slot_index: int) -> GaitemMapRepair | None:
    """
    The repair, or None when this damage is not found. Runs on slots that
    failed to parse and on slots whose PlayerGameData name differs from the
    profile, as a misaligned map can still parse into wrong values.
    """
    slot = save.character_slots[slot_index]
    ud10 = save.user_data_10_parsed
    summary = getattr(ud10, "profile_summary", None)
    if summary is None or slot_index >= len(summary.profiles):
        return None
    profile = summary.profiles[slot_index]
    if not slot.is_unreadable() and (
        slot.is_empty()
        or slot.player_game_data.character_name == profile.character_name
    ):
        return None

    start = save.slot_data_offset(slot_index)
    raw = bytes(save._raw_data[start : start + SLOT_SIZE])
    version = struct.unpack_from("<I", raw, 0)[0]
    count = gaitem_map_count(version)
    largest = _GAITEM_BASE.size + _GAITEM_WEAPON_EXTRA.size
    map_limit = GAITEM_MAP_START + count * largest
    map_end = _pgd_offset(
        raw, profile.character_name, profile.level, map_limit + _PGD_NAME + 0x22
    )
    if map_end is None:
        return None
    if _walk(raw, GAITEM_MAP_START, count, map_end) == map_end:
        return None
    empty_at = map_end - _CUT
    if not _record_valid(*_GAITEM_BASE.unpack_from(raw, empty_at)) or any(
        raw[empty_at : empty_at + 4]
    ):
        return None

    # Short record: the only one after which the rest of the map ends on the
    # extra empty record
    hits = []
    pos = GAITEM_MAP_START
    for index in range(count):
        handle, item_id = _GAITEM_BASE.unpack_from(raw, pos)
        if not _record_valid(handle, item_id):
            break
        size = _record_size(handle)
        if size > _CUT and (
            _walk(raw, pos + size - _CUT, count - index - 1, empty_at) == empty_at
        ):
            hits.append((pos, handle, size))
        pos += size
    if len(hits) != 1:
        return None
    record_at, handle, size = hits[0]
    kept = raw[record_at : record_at + size - _CUT]

    def rebuild(record: bytes) -> bytes:
        return (
            raw[:record_at]
            + record
            + raw[record_at + size - _CUT : empty_at]
            + raw[map_end:]
        )

    # Parse once with a zero id to read the acquired item types
    trial = rebuild(kept + bytes(_CUT))
    try:
        parsed = UserDataX.read(BytesIO(trial), save.is_ps, 0, SLOT_SIZE)
    except Exception as e:
        log.info("[gaitem_map] slot %d still unreadable: %s", slot_index, e)
        return None
    records = _restored_records(kept, _candidate_ids(parsed, handle))
    if len(records) != 1:
        log.info(
            "[gaitem_map] slot %d: %d possible records for handle 0x%08x",
            slot_index,
            len(records),
            handle,
        )
        return None
    record = records.pop()
    return GaitemMapRepair(
        record_offset=record_at,
        handle=handle,
        record=record,
        short_size=size - _CUT,
        empty_offset=empty_at,
        slot_bytes=rebuild(record),
    )


class GaitemMapCutFix(BaseFix):
    """Restores a gaitem map record cut short, which leaves the slot unreadable."""

    name = "Item Record Cut Short"
    description = "Restores the lost bytes of one item record so the slot parses"

    def detect(self, save: Save, slot_index: int) -> bool:
        return plan_repair(save, slot_index) is not None

    def apply(self, save: Save, slot_index: int) -> FixResult:
        repair = plan_repair(save, slot_index)
        if repair is None:
            return FixResult(applied=False, description="No cut item record found")
        start = save.slot_data_offset(slot_index)
        save._raw_data[start : start + SLOT_SIZE] = repair.slot_bytes
        stream = BytesIO(save._raw_data)
        stream.seek(start)
        save.character_slots[slot_index] = UserDataX.read(
            stream, save.is_ps, start, SLOT_SIZE
        )
        return FixResult(
            applied=True,
            description="Item record cut short restored",
            details=[
                f"Record at slot+0x{repair.record_offset:x} (handle"
                f" 0x{repair.handle:08x}) restored, item id {repair.item_id}",
                f"Extra empty record at slot+0x{repair.empty_offset:x} removed",
            ],
        )
