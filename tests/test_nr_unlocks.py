"""Nightreign chalice, garb and gesture unlocks (games/NR/unlocks.py)."""

from __future__ import annotations

import struct

import pytest

from er_save_manager.games.NR import mod_data
from er_save_manager.games.NR import parser as p
from er_save_manager.games.NR import unlocks as ul
from er_save_manager.games.NR.icons import goods_icon


def _slot(free: int = 200) -> p.NightreignSlot:
    """Slot with free empty entries, every gesture locked and flags located."""
    info = p.LoadoutInfo(offset=0x2000, chunk_size=0x40)
    size = 0x2000 + 8 + 0x40 + p._FLAGS_REL + p.event_flags.buffer_size()
    dec = bytearray(size)
    slot = p.NightreignSlot(decrypted=dec, loadout=info)
    slot.flags_offset = size - p.event_flags.buffer_size()
    slot.entry_count_offset, slot.acq_counter_offset = 0, 4
    struct.pack_into("<I", dec, 4, 7)
    slot.item_entries = [
        p.ItemEntry.from_bytes(dec, 0x10 + 14 * i) for i in range(free)
    ]
    rows = [u.gesture_row * 4 for u in ul.unlocks(ul.GESTURE)]
    rows += [0xFFFFFFFF] * (64 - len(rows))
    struct.pack_into("<64I", dec, info.offset - 256, *rows)
    return slot


def test_unlock_writes_the_item_and_its_flag():
    slot = _slot()
    for kind in (ul.CHALICE, ul.GARB, ul.GESTURE):
        items = ul.unlocks(kind)
        ul.unlock(slot, items)
        ul.unlock(slot, items)  # owned items get no second entry
        assert ul.owned_ids(slot, kind) == {u.id for u in items}
        assert all(slot.get_flag(u.flag) for u in items if u.flag)
    # 64 chalices besides the starting ones, 60 garbs
    assert slot.entry_count == 124
    assert slot.next_acquisition_id == 7 + 124
    entry = p.ItemEntry.from_bytes(slot.decrypted, 0x10)
    assert (entry.type_bits, entry.item_amount) == (p.ITEM_TYPE_GOODS, 1)


def test_no_room_leaves_the_slot_unchanged():
    slot = _slot(free=1)
    before = bytes(slot.decrypted)
    with pytest.raises(ValueError, match="60 entries needed, 1 free"):
        ul.unlock(slot, ul.unlocks(ul.GARB))
    assert slot.decrypted == before


def test_daybreak_moves_the_hexers_sangraal():
    with mod_data.using(mod_data.DAYBREAK):
        item = next(u for u in ul.unlocks(ul.CHALICE) if u.id == 19000)
    assert (item.name, item.goods_id, item.flag) == ("Hexer's Sangraal", 9655, 60469)


def test_every_garb_and_gesture_has_an_icon():
    for u in (*ul.unlocks(ul.GARB), *ul.unlocks(ul.GESTURE)):
        assert goods_icon(u.id) is not None, u
