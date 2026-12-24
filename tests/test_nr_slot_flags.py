"""Nightreign slot operations keep the global in-use flags, load-screen
summaries and online character ids in step with the slot data."""

from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest

from er_save_manager.games.NR import character_ops as co

SLOT_SIZE = 64
HEADER = bytes.fromhex("10001000")


def _summary(save, i: int) -> bytes:
    return bytes(save.entries[10].decrypted[co._summary_span(i)])


class _Slot:
    """Parsed slot stand-in with the character id at byte 12."""

    player_name = "Hapfel"
    steam_id_offset = -1

    def __init__(self, data, _index):
        self.data = data

    def is_empty(self):
        return not any(self.data[4:])

    @property
    def character_id(self):
        return struct.unpack_from("<I", self.data, 12)[0]

    @character_id.setter
    def character_id(self, value):
        struct.pack_into("<I", self.data, 12, value)


@pytest.fixture
def save(monkeypatch):
    monkeypatch.setattr(co, "_parse_slot", _Slot)
    entries = [
        SimpleNamespace(decrypted=bytearray(HEADER + bytes(SLOT_SIZE - 4)))
        for _ in range(10)
    ]
    entries[0].decrypted[8] = 1
    glob = bytearray(co._summary_span(9).stop)
    glob[co._E10_SLOT_IN_USE] = 1
    glob[co._summary_span(0)] = b"\x01" * co._E10_SUMMARY_STRIDE
    glob[co._summary_span(1)] = b"\x02" * co._E10_SUMMARY_STRIDE
    entries.append(SimpleNamespace(decrypted=glob))
    s = SimpleNamespace(entries=entries, is_ps=False, profile=None)
    s.slots = [co._parse_slot(e.decrypted, i) for i, e in enumerate(entries[:10])]
    return s


def test_copy_marks_the_slot_in_use_and_copies_the_summary(save):
    co.copy_slot(save, 0, 3)
    assert save.entries[10].decrypted[co._E10_SLOT_IN_USE + 3] == 1
    assert _summary(save, 3) == _summary(save, 0)


def test_delete_matches_a_game_made_empty_slot(save):
    empty_summary = _summary(save, 1)
    co.delete_slot(save, 0)
    assert bytes(save.entries[0].decrypted) == HEADER + bytes(SLOT_SIZE - 4)
    assert save.entries[10].decrypted[co._E10_SLOT_IN_USE] == 0
    assert _summary(save, 0) == empty_summary


def test_swap_moves_flags_and_summaries(save):
    first = _summary(save, 0)
    co.swap_slots(save, 0, 4)
    assert save.entries[10].decrypted[co._E10_SLOT_IN_USE + 4] == 1
    assert save.entries[10].decrypted[co._E10_SLOT_IN_USE] == 0
    assert _summary(save, 4) == first


def test_names_end_at_first_nul():
    from er_save_manager.games.NR.parser import _decode_name

    # A shorter name written over a longer one leaves its tail past the NUL
    raw = "Einstein\x00ngler\x00a".encode("utf-16-le").ljust(32, b"\x00")
    assert _decode_name(raw) == "Einstein"


def test_copy_resets_the_character_id_unless_the_overwritten_one_is_kept(save):
    save.slots[0].character_id = 2
    co.copy_slot(save, 0, 1)
    assert save.slots[1].character_id == 0
    save.slots[1].character_id = 7
    co.copy_slot(save, 0, 1, keep_rank=True)
    assert save.slots[1].character_id == 7
    co.copy_slot(save, 0, 2)
    save.slots[2].character_id = 7
    co.copy_slot(save, 0, 1, keep_rank=True)
    assert save.slots[1].character_id == 0
