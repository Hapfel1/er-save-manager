"""DS2 bonfire lit states and intensities (layout documented above Bonfires in
DS2/save.py)."""

from __future__ import annotations

import struct

import pytest

from er_save_manager.games.DS2.bonfire_database import BONFIRES
from er_save_manager.games.DS2.save import (
    BIG_ENTRY_START,
    POSITION_OFFSET,
    PROFILE_ENTRY_START,
    Bonfires,
    DS2Save,
)

IDS = list(BONFIRES)
ARRAY = 0x100
CARDINAL_TOWER = 10655


def _data() -> bytearray:
    data = bytearray(ARRAY + 0x600)
    struct.pack_into(f"<{len(IDS)}H", data, ARRAY, *IDS)
    return data


def _byte(data: bytearray, offset: int, bonfire_id: int) -> int:
    return data[ARRAY + offset + IDS.index(bonfire_id)]


def test_intensity_is_ascetic_count_plus_one():
    data = _data()
    data[ARRAY + 0x200 + IDS.index(CARDINAL_TOWER)] = 1
    data[ARRAY + 0x300 + IDS.index(CARDINAL_TOWER)] = 1
    bonfires = Bonfires(data)
    assert bonfires.lit()[CARDINAL_TOWER] is True
    assert bonfires.intensities()[CARDINAL_TOWER] == 2


def test_set_intensity():
    data = _data()
    bonfires = Bonfires(data)
    assert bonfires.set_intensity([CARDINAL_TOWER], 4) == 1
    assert _byte(data, 0x200, CARDINAL_TOWER) == 1
    assert _byte(data, 0x300, CARDINAL_TOWER) == 3
    assert bonfires.set_intensity([CARDINAL_TOWER], 4) == 0
    # Unlighting keeps the intensity
    assert bonfires.set_lit([CARDINAL_TOWER], False) == 1
    assert bonfires.intensities()[CARDINAL_TOWER] == 4
    with pytest.raises(ValueError):
        bonfires.set_intensity([CARDINAL_TOWER], 9)

    # An old editor wrote the level into the lit byte
    data = _data()
    data[ARRAY + 0x200 + IDS.index(CARDINAL_TOWER)] = 3
    bonfires = Bonfires(data)
    assert bonfires.lit()[CARDINAL_TOWER] is True
    assert bonfires.set_intensity([CARDINAL_TOWER], 1) == 1
    assert _byte(data, 0x200, CARDINAL_TOWER) == 1


def test_ng_plus_cycle_adds_to_intensity():
    data = _data()
    data[ARRAY + 0x300 + IDS.index(CARDINAL_TOWER)] = 1
    bonfires = Bonfires(data, cycle=1)
    assert bonfires.min_intensity == 2
    assert bonfires.intensities()[CARDINAL_TOWER] == 3
    assert bonfires.set_intensity([CARDINAL_TOWER], 5) == 1
    assert _byte(data, 0x300, CARDINAL_TOWER) == 3
    with pytest.raises(ValueError):
        bonfires.set_intensity([CARDINAL_TOWER], 1)
    # Intensity stops at eight
    assert Bonfires(data, cycle=6).intensities()[CARDINAL_TOWER] == 8


MAJULA = 4650
MAPS = {CARDINAL_TOWER: 0x0A0A0000, MAJULA: 0x0A040000}


def _rested_data() -> bytearray:
    """A slot that last rested at Cardinal Tower, as the game writes it."""
    data = bytearray(ARRAY + 0x1000)
    struct.pack_into(f"<{len(IDS)}H", data, ARRAY, *IDS)
    data[ARRAY + 0x200 + IDS.index(CARDINAL_TOWER)] = 1
    struct.pack_into("<3I", data, ARRAY + 0xC00, 0x0A0A0000, CARDINAL_TOWER, 0)
    return data


def test_last_rested():
    data = _rested_data()
    bonfires = Bonfires(data, bonfire_maps=MAPS)
    assert bonfires.last_rested == CARDINAL_TOWER
    assert bonfires.set_last_rested(MAJULA)
    assert struct.unpack_from("<3I", data, ARRAY + 0xC00) == (0x0A040000, MAJULA, 0)
    assert bonfires.last_rested == MAJULA
    assert bonfires.lit()[MAJULA] is True
    assert not bonfires.set_last_rested(MAJULA)
    # A bonfire without a known map cannot be set
    assert not bonfires.can_set_last_rested(2650)
    with pytest.raises(ValueError):
        bonfires.set_last_rested(2650)


class _Container:
    def __init__(self, big: bytearray) -> None:
        self.entries = {i: bytearray(0x2000) for i in range(23)}
        self.entries[BIG_ENTRY_START] = big

    def get_entry(self, index: int) -> bytearray:
        return self.entries[index]


def test_teleport_to_bonfire():
    """Arrival is 1.1 units behind the bonfire object, facing it; both
    position copies and the last rested record change, and both map id
    copies when the bonfire is in another map."""
    big = _rested_data()
    struct.pack_into("<3I", big, ARRAY + 0xC00, 0x0A0A0000, 10670, 0)
    container = _Container(big)
    save = DS2Save(container)
    profile = container.entries[PROFILE_ENTRY_START]
    struct.pack_into("<I4f", profile, POSITION_OFFSET, 0x0A0A0000, -112, -17, -164, 0)
    struct.pack_into("<I", profile, 0x3BC, 0x0A0A0000)
    before = bytes(profile)

    assert save.can_teleport(0, CARDINAL_TOWER)
    save.teleport_to_bonfire(0, CARDINAL_TOWER)
    map_id, *pos = save.characters[0].location
    assert map_id == 0x0A0A0000
    assert [round(v, 4) for v in pos] == [78.7429, 1.6105, -183.1576, 1.5708]
    assert struct.unpack_from("<3f", profile, 0x39C) == tuple(
        struct.unpack_from("<3f", profile, POSITION_OFFSET + 4)
    )
    assert round(struct.unpack_from("<f", profile, 0x3AC)[0], 4) == 1.0
    changed = {
        k for k, (a, b) in enumerate(zip(before, profile, strict=True)) if a != b
    }
    assert changed <= set(range(POSITION_OFFSET + 4, POSITION_OFFSET + 20)) | set(
        range(0x39C, 0x3B8)
    )
    assert save.bonfires(0).last_rested == CARDINAL_TOWER
    assert save.at_bonfire(0, CARDINAL_TOWER)

    assert save.can_teleport(0, MAJULA)
    # A game-written load screen record (appearance byte set) follows the map
    container.entries[0][892] = 1
    save.teleport_to_bonfire(0, MAJULA)
    majula_map = save.bonfire_arrival(MAJULA)[0]
    assert majula_map != 0x0A0A0000
    assert save.characters[0].location[0] == majula_map
    assert struct.unpack_from("<I", profile, 0x3BC)[0] == majula_map
    record = save.load_screen_records(0)[0]
    assert struct.unpack_from("<I", record, 0x18A + 0x46)[0] == int(
        "".join(f"{majula_map >> s & 0xFF:02d}" for s in (24, 16, 8, 0))
    )
    assert not any(save.load_screen_records(0)[1])
    assert save.at_bonfire(0, MAJULA)
