"""Crimson / Cerulean flask charge split of a character.

PlayerGameData holds the charges of each kind (max_crimson_flask_count,
max_cerulean_flask_count). The held inventory has one entry per kind: the
filled flask (odd goods id, quantity = charges left) or, with no charge
left or none allotted, the empty flask (even id below it, quantity 1).
Reallocating at a grace refills both kinds; the kind that gains charges
gets a new acquisition index, as for a picked up item.
EquippedArmamentsAndItems quick and pouch slots hold the goods id of the
entry, so they switch between filled and empty with it. EquippedItems
keeps the +0 filled flask handle at every upgrade level and is not changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from er_save_manager.parser.save import Save

_GOODS_HANDLE = 0xB0000000
_GOODS_ID = 0x40000000
# Empty +0 flask goods id per kind; +2 per upgrade level, filled = empty + 1
CRIMSON = 1000
CERULEAN = 1050
_LEVELS = 13
_KINDS = (CRIMSON, CERULEAN)

_QUICK_FIELDS = tuple(f"quickitem{k}" for k in range(1, 11)) + tuple(
    f"pouch{k}" for k in range(1, 7)
)


@dataclass
class FlaskSplit:
    crimson: int
    cerulean: int

    @property
    def total(self) -> int:
        return self.crimson + self.cerulean


def read(save: Save, slot_idx: int) -> FlaskSplit:
    pgd = save.character_slots[slot_idx].player_game_data
    return FlaskSplit(pgd.max_crimson_flask_count, pgd.max_cerulean_flask_count)


def _kind_entries(slot, base: int) -> list:
    """Held inventory entries of one flask kind, any level, filled or empty."""
    inv = slot.inventory_held
    return [
        item
        for item in (*inv.common_items, *inv.key_items)
        if item.gaitem_handle >> 28 == 0xB
        and base <= (item.gaitem_handle & 0x0FFFFFFF) < base + 2 * _LEVELS
    ]


def split_problem(save: Save, slot_idx: int, split: FlaskSplit) -> str | None:
    """Why split cannot be written, None if it can."""
    current = read(save, slot_idx)
    if split.crimson < 0 or split.cerulean < 0:
        return "Charges cannot be negative."
    if split.total != current.total:
        return (
            f"Crimson and Cerulean charges must add up to {current.total}, "
            "the charges the character owns."
        )
    slot = save.character_slots[slot_idx]
    for base, name in ((CRIMSON, "Crimson"), (CERULEAN, "Cerulean")):
        count = len(_kind_entries(slot, base))
        if count != 1:
            return (
                f"The held inventory has {count} Flask of {name} Tears entries; "
                "the game keeps exactly one."
            )
    return None


def write(save: Save, slot_idx: int, split: FlaskSplit) -> None:
    """Set the charges of both kinds and refill them, as a grace does."""
    from er_save_manager.parser import inventory_ops
    from er_save_manager.parser.equip_ops import _patch_equipment

    problem = split_problem(save, slot_idx, split)
    if problem:
        raise ValueError(problem)
    if isinstance(save._raw_data, bytes):
        save._raw_data = bytearray(save._raw_data)
    slot = save.character_slots[slot_idx]
    pgd = slot.player_game_data
    old = read(save, slot_idx)
    inv = slot.inventory_held
    eq = slot.equipped_armaments_and_items
    equipment_changed = False

    for base, old_count, count in (
        (CRIMSON, old.crimson, split.crimson),
        (CERULEAN, old.cerulean, split.cerulean),
    ):
        item = _kind_entries(slot, base)[0]
        old_id = item.gaitem_handle & 0x0FFFFFFF
        empty_id = old_id & ~1
        new_id = empty_id + 1 if count else empty_id
        old_quantity = item.quantity
        item.gaitem_handle = _GOODS_HANDLE | new_id
        item.quantity = count if count else 1
        if count > old_count or (count and item.quantity > old_quantity):
            index, counter = inventory_ops._next_acq_index(inv)
            item.acquisition_index = index
            inv.acquisition_index_counter = counter
        if new_id != old_id:
            for name in _QUICK_FIELDS:
                if getattr(eq, name) == _GOODS_ID | old_id:
                    setattr(eq, name, _GOODS_ID | new_id)
                    equipment_changed = True

    pgd.max_crimson_flask_count = split.crimson
    pgd.max_cerulean_flask_count = split.cerulean
    buf = BytesIO()
    pgd.write(buf)
    data = buf.getvalue()
    off = slot.player_game_data_offset
    save._raw_data[off : off + len(data)] = data

    inventory_ops._patch_slot(save, slot_idx, slot)
    if equipment_changed:
        _patch_equipment(save, slot_idx, slot)
