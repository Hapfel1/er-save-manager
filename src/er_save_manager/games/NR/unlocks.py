"""
Chalices, garbs and gestures a Nightreign character owns.

Chalices and garbs are goods in the inventory entries: handle 0xB0000000 |
goods id, amount 1, no item state. Gestures are a list of 64 u32 that ends
where the loadout chunk starts, one per GestureParam row: row id * 4, plus 1
when owned. Items sold at the Small Jar Bazaar also have an event flag, set
once they are bought; the game keeps it in step with ownership.

nr_unlocks.json holds the ids and flags from the regulation params, flag 0
for items without one. Starting chalices have no flag and no goods entry.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from er_save_manager.games.NR import mod_data
from er_save_manager.games.NR.item_db import vessel_name
from er_save_manager.games.NR.parser import HERO_NAMES, ITEM_TYPE_GOODS

if TYPE_CHECKING:
    from er_save_manager.games.NR.parser import NightreignSlot

CHALICE = "chalice"
GARB = "garb"
GESTURE = "gesture"

# The Roundtable shows its Change Garb menu while this flag is set
CHANGE_GARB_FLAG = 6050

_DATA = Path(__file__).parent / "data" / "nr_unlocks.json"
_GESTURE_COUNT = 64
_GESTURE_OWNED = 1


@dataclass(frozen=True)
class Unlock:
    kind: str
    # Vessel id of a chalice, goods id of a garb or gesture
    id: int
    name: str
    goods_id: int
    # Shop flag, 0 when the item has none
    flag: int
    # Nightfarer 1-10, 0 for items every Nightfarer uses
    hero: int = 0
    gesture_row: int = -1

    @property
    def always_owned(self) -> bool:
        """Starting chalices, which the save does not list."""
        return self.kind == CHALICE and not self.flag

    @property
    def hero_name(self) -> str:
        """Nightfarer the item belongs to, "" for shared items."""
        return HERO_NAMES[self.hero - 1] if self.hero else ""


@cache
def _data() -> dict:
    return json.loads(_DATA.read_text(encoding="utf-8"))


def _chalices() -> list[Unlock]:
    overlay = (mod_data.data() or {}).get("chalice_unlocks", {})
    result = []
    for vessel_id, goods_id, flag in _data()["chalices"]:
        goods_id, flag = overlay.get(str(vessel_id), (goods_id, flag))
        hero = vessel_id // 1000
        name = vessel_name(vessel_id).split("] ", 1)[-1]
        result.append(
            Unlock(
                CHALICE,
                vessel_id,
                name,
                goods_id,
                flag,
                hero if hero <= len(HERO_NAMES) else 0,
            )
        )
    return result


def unlocks(kind: str) -> list[Unlock]:
    """Every item of kind, with the active mod's chalice ids."""
    if kind == CHALICE:
        return _chalices()
    if kind == GARB:
        return [
            Unlock(GARB, goods_id, name, goods_id, flag, hero)
            for goods_id, hero, name, flag in _data()["garbs"]
        ]
    return [
        Unlock(GESTURE, goods_id, name, goods_id, flag, gesture_row=row)
        for goods_id, row, name, flag in _data()["gestures"]
    ]


def _held_goods(slot: NightreignSlot) -> set[int]:
    return {e.instance_id for e in slot.item_entries if e.type_bits == ITEM_TYPE_GOODS}


def _gestures(slot: NightreignSlot) -> dict[int, tuple[int, int]]:
    """GestureParam row -> (offset, stored value)."""
    if slot.loadout is None:
        return {}
    start = slot.loadout.offset - 4 * _GESTURE_COUNT
    values = struct.unpack_from(f"<{_GESTURE_COUNT}I", slot.decrypted, start)
    return {
        value // 4: (start + 4 * i, value)
        for i, value in enumerate(values)
        if value != 0xFFFFFFFF
    }


def owned_ids(slot: NightreignSlot, kind: str) -> set[int]:
    """Unlock.id of the items of kind the character owns."""
    if kind == GESTURE:
        stored = _gestures(slot)
        return {
            u.id
            for u in unlocks(kind)
            if stored.get(u.gesture_row, (0, 0))[1] & _GESTURE_OWNED
        }
    held = _held_goods(slot)
    return {u.id for u in unlocks(kind) if u.always_owned or u.goods_id in held}


def unlock_problem(slot: NightreignSlot, items: list[Unlock]) -> str | None:
    """Why items cannot be unlocked in slot, or None."""
    if slot.flags_error:
        return f"Unavailable: {slot.flags_error}."
    held = _held_goods(slot)
    needed = sum(1 for u in items if u.kind != GESTURE and u.goods_id not in held)
    free = sum(1 for e in slot.item_entries if e.is_empty)
    if needed > free:
        return f"Not enough inventory space: {needed} entries needed, {free} free."
    stored = _gestures(slot)
    for u in items:
        if u.kind == GESTURE and u.gesture_row not in stored:
            return f"The save has no entry for the gesture {u.name}."
    return None


def unlock(slot: NightreignSlot, items: list[Unlock]) -> None:
    """Give the character items and set their shop flags. Raises ValueError
    before any change when unlock_problem reports one."""
    problem = unlock_problem(slot, items)
    if problem:
        raise ValueError(problem)
    held = _held_goods(slot)
    for u in items:
        if u.kind == GESTURE:
            offset, value = _gestures(slot)[u.gesture_row]
            struct.pack_into("<I", slot.decrypted, offset, value | _GESTURE_OWNED)
        elif not u.always_owned and u.goods_id not in held:
            _add_goods(slot, u.goods_id)
            held.add(u.goods_id)
        if u.flag:
            slot.set_flag(u.flag, True)


def _add_goods(slot: NightreignSlot, goods_id: int) -> None:
    from er_save_manager.games.NR.relic_ops import next_acquisition_id

    acquisition_id = next_acquisition_id(slot)
    entry = next(e for e in slot.item_entries if e.is_empty)
    entry.ga_handle = ITEM_TYPE_GOODS | goods_id
    entry.item_amount = 1
    entry.acquisition_id = acquisition_id
    entry.is_favorite = entry.is_new = False
    entry.write_to(slot.decrypted)
    struct.pack_into(
        "<I", slot.decrypted, slot.entry_count_offset, slot.entry_count + 1
    )
    struct.pack_into("<I", slot.decrypted, slot.acq_counter_offset, acquisition_id + 1)
