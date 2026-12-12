"""Tests for er_save_manager.fixes.gaitem_map and unreadable slot reporting."""

from __future__ import annotations

from er_save_manager.fixes.gaitem_map import GaitemMapCutFix, _candidate_ids
from er_save_manager.parser import load_save
from er_save_manager.parser.profile_sync import _PGD_NAME
from er_save_manager.ui.dialogs.character_details import issue_label, scan_character

_SLOT = 1
_SLOT_SIZE = 0x280000
_NAME = "Tester"
_EMPTY_RECORD = bytes(4) + b"\xff" * 4


def _damaged_copy(sanitized_save, tmp_path):
    """
    The slot with its first weapon record cut short by 8 bytes (upper half of
    the item id and 6 zero bytes after it) and an extra empty record at the
    end of the map, plus the original slot bytes.
    """
    save = sanitized_save
    slot = save.character_slots[_SLOT]
    start = save.slot_data_offset(_SLOT)
    pgd = slot.player_game_data_offset - start
    raw = bytearray(save._raw_data[start : start + _SLOT_SIZE])
    name = _NAME.encode("utf-16-le")
    raw[pgd + _PGD_NAME : pgd + _PGD_NAME + len(name)] = name
    original = bytes(raw)

    # A weapon whose id the acquired item types pin down from its low half
    candidates = _candidate_ids(slot, 0x80000000)
    record = next(
        off
        for g, off in zip(slot.gaitem_map, slot.gaitem_offsets, strict=True)
        if g.gaitem_handle >> 28 == 8
        and g.item_id >> 16
        and not g.gem_gaitem_handle
        and [c & 0xFFFF for c in candidates].count(g.item_id & 0xFFFF) == 1
        and g.item_id in candidates
    )
    del raw[record + 6 : record + 14]
    raw[pgd - 8 : pgd - 8] = _EMPTY_RECORD
    save._raw_data[start : start + _SLOT_SIZE] = raw

    path = tmp_path / "damaged.co2"
    path.write_bytes(save._raw_data)
    damaged = load_save(str(path))
    damaged.user_data_10_parsed.profile_summary.profiles[_SLOT].character_name = _NAME
    return damaged, original


def test_cut_record_is_restored(sanitized_save, tmp_path):
    save, original = _damaged_copy(sanitized_save, tmp_path)
    scan = scan_character(save, _SLOT)
    assert scan.unreadable and scan.unreadable_fix_available and scan.has_fix
    assert "cut short" in scan.issue_texts[0]

    result = GaitemMapCutFix().apply(save, _SLOT)
    assert result.applied
    start = save.slot_data_offset(_SLOT)
    assert bytes(save._raw_data[start : start + _SLOT_SIZE]) == original
    assert save.character_slots[_SLOT].player_game_data.character_name == _NAME


def test_unreadable_slot_without_fix(sanitized_save, tmp_path):
    slot = sanitized_save.character_slots[_SLOT]
    count_at = slot.horse_offset - 4 * (slot.unlocked_regions.count + 1)
    sanitized_save._raw_data[count_at : count_at + 4] = b"\xff" * 4
    path = tmp_path / "unreadable.co2"
    path.write_bytes(sanitized_save._raw_data)
    save = load_save(str(path))
    assert save.character_slots[_SLOT].is_unreadable()

    scan = scan_character(save, _SLOT)
    assert scan.unreadable and not scan.has_fix
    assert scan.issues == ["unreadable:"]
    assert "Restore Character" in issue_label(scan.issues[0])
    assert not GaitemMapCutFix().apply(save, _SLOT).applied
