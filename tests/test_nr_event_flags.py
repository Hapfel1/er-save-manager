"""Nightreign event flags: buffer located from the loadout chunk end, group
map lookup, most significant bit first."""

from __future__ import annotations

import pytest

from er_save_manager.games.NR import event_flags as ef
from er_save_manager.games.NR import parser as p

CHUNK_SIZE = 0x40


def _slot(guard: bool = True) -> p.NightreignSlot:
    info = p.LoadoutInfo(offset=0x100, chunk_size=CHUNK_SIZE)
    base = info.offset + 8 + CHUNK_SIZE + p._FLAGS_REL
    dec = bytearray(base + ef.buffer_size() + 16)
    if guard:
        for rel, length in p._FLAGS_GUARD:
            dec[base + rel : base + rel + length] = b"\xff" * length
    slot = p.NightreignSlot(decrypted=dec, loadout=info)
    slot.flags_offset = p._find_flags_offset(dec, info)
    return slot


def test_buffer_is_located_only_behind_the_guard_bytes():
    slot = _slot()
    assert slot.flags_offset == 0x100 + 8 + CHUNK_SIZE + p._FLAGS_REL
    assert slot.flags_error is None
    missing = _slot(guard=False)
    assert missing.flags_offset == -1
    assert missing.flags_error
    with pytest.raises(ValueError):
        missing.get_flag(150)


def test_flag_bits_follow_the_group_map_msb_first():
    slot = _slot()
    # Group 1009 holds the Remembrance objectives in the last blocks
    block = ef._groups()[1009]
    slot.set_flag(1009101, True)
    byte = slot.flags_offset + block * ef.block_size() + 101 // 8
    assert slot.decrypted[byte] == 0x80 >> (101 % 8)
    assert slot.get_flag(1009101)
    assert not slot.get_flag(1009100)
    slot.set_flag(1009101, False)
    assert not any(slot.decrypted[slot.flags_offset :])


def test_group_without_a_block_is_not_stored():
    slot = _slot()
    assert ef.flag_stored(150)
    assert not ef.flag_stored(100_000)
    with pytest.raises(ValueError):
        slot.get_flag(100_000)
    assert ef.flag_infos()[150].name == "Gladius defeated"
