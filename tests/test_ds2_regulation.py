"""DS2 regulation fallback for saves whose regulation entry holds no params,
and the base max HP the attributes give."""

from __future__ import annotations

import struct
import zlib

from er_save_manager.games.DS2.regulation import REGULATION_ENTRY, Regulation
from er_save_manager.games.DS2.save import Character


class _Container:
    def __init__(self, entry: bytes) -> None:
        self._entry = entry

    def get_entry(self, index: int) -> bytes:
        assert index == REGULATION_ENTRY
        return self._entry


def _entry(payload: bytes) -> bytes:
    compressed = zlib.compress(payload)
    return struct.pack("<II", len(compressed), len(payload)) + compressed


def test_entry_without_params_falls_back_to_vanilla():
    regulation = Regulation.from_container(_Container(bytes(0x100)))
    assert len(regulation.boss_fights()) == len(Regulation.vanilla().boss_fights())
    # Not a BND4 archive, as read from the SpEffect EMEVD archive some saves hold.
    regulation = Regulation.from_container(_Container(_entry(b"BND3" + bytes(0x40))))
    assert regulation.class_base(30) is not None


def test_vanilla_tables():
    regulation = Regulation.vanilla()
    pursuer = next(f for f in regulation.boss_fights() if f.row_id == 1010000)
    # bonfireId: Cardinal Tower, the bonfire whose Ascetic respawns the Pursuer.
    assert pursuer.bonfire_id == 10655
    assert regulation.class_base(30).level == 13
    assert regulation.max_upgrade(1000000, "weapons") == 10
    # Binoculars: own reinforce row says +10, its cost row names no material.
    assert regulation.max_upgrade(6100000, "weapons") == 0
    assert regulation.durability(1000000) == 60.0


def test_attribute_edit_scales_current_hp():
    regulation = Regulation.vanilla()
    stats = {
        "vigor": 25,
        "endurance": 20,
        "vitality": 6,
        "attunement": 20,
        "strength": 15,
        "dexterity": 11,
        "intelligence": 18,
        "faith": 18,
        "adaptability": 10,
    }
    assert regulation.base_max_hp(stats) == 1436
    assert regulation.base_max_hp(dict.fromkeys(stats, 99)) == 2505
    assert regulation.base_max_hp(stats | {"vigor": 100}) is None

    character = Character(bytearray(0x12000), regulation_source=lambda: regulation)
    for name, value in stats.items():
        character.set_stat(name, value)
    # Full bar with rings: 1785 of 1785; Vigor 26 in game gives 1809
    character.hp = 1785
    character.set_attributes({"vigor": 26})
    assert character.get_stat("vigor") == 26
    assert character.hp == 1809
    # Stored -180 as s32 is left alone
    character.hp = 0xFFFFFF4C
    character.set_attributes({"vigor": 35})
    assert character.hp == 0xFFFFFF4C
