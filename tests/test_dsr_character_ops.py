"""DSR character transfer between slot formats."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from er_save_manager.games.DSR import character_ops as co
from er_save_manager.games.DSR.save import CHARACTER_SLOTS, DSRCharacter


def _save(slot_format: int):
    data = bytearray(0x400)
    data[co.SLOT_FORMAT_OFFSET] = slot_format
    characters = [DSRCharacter(slot_index=0, _data=data)]
    characters += [None] * (CHARACTER_SLOTS - 1)
    return SimpleNamespace(
        is_ps=True, characters=characters, system_data=bytearray(0x1000)
    )


def test_transfer_refuses_newer_slot_format():
    old, new = _save(0x46), _save(0x47)
    with pytest.raises(ValueError, match="newer game version"):
        co.transfer_slot(new, 0, old, 1)
    assert old.characters[1] is None

    co.transfer_slot(old, 0, new, 1)
    assert new.characters[1].get_raw()[co.SLOT_FORMAT_OFFSET] == 0x46
