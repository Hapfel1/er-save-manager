"""Older slot layouts (games/NR/parser.py)."""

import struct

from er_save_manager.games.NR.parser import (
    ENTRY_SLOT_COUNT,
    LEGACY_V1_LAYOUT,
    STATE_SLOT_COUNT,
    _parse_slot,
)

E = 0xFFFFFFFF


def _v1_slot() -> bytearray:
    """Slot version 104: two 72-byte relic states, one with an inventory
    entry, chunk version 1 with one hero whose single universal vessel holds
    that relic."""
    dec = bytearray(0x100000)
    struct.pack_into("<HHI", dec, 0, 0x10, 0x10, 104)
    relic_ga, cursor = 0xC0800054, 0x14
    for i in range(STATE_SLOT_COUNT):
        if i in (84, 85):
            ga = relic_ga + i - 84
            struct.pack_into("<IIII", dec, cursor, ga, 0x80000000 | 100, 0, E)
            cursor += 72
        else:
            cursor += 8
    name = cursor + 0x94
    dec[name : name + 8] = "Old".encode("utf-16-le") + b"\0\0"
    struct.pack_into("<3I", dec, name + 0x594 + 4, relic_ga, 1, 1)
    entries_end = name + 0x594 + 4 + ENTRY_SLOT_COUNT * 14
    chunk = entries_end + 0x21A
    struct.pack_into("<HHI5H", dec, chunk, 0xC2, 1, 0xC00, 1, 1, 1, 0, 0)
    struct.pack_into("<BBxxI", dec, chunk + 0x14, 1, 0xFF, 1000)
    struct.pack_into("<4I", dec, chunk + 0x1C, 19000, relic_ga, 0, 0)
    return dec


def test_v1_slot_is_parsed_read_only():
    slot = _parse_slot(_v1_slot(), 0)
    assert slot.layout is LEGACY_V1_LAYOUT and slot.is_legacy
    assert not slot.is_unreadable
    assert slot.player_name == "Old"
    # 0xC0800055 has no inventory entry
    assert list(slot.relic_states) == [0xC0800054]
    vessel = slot.heroes[1].vessels[0]
    assert vessel.relics == [0xC0800054, 0, 0, 0, 0, 0]
    assert slot.flags_error
