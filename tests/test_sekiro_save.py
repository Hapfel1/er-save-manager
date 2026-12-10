"""
Sekiro save parsing and character operations.

The fixture is a real save with one character in slot 0 and its Steam64 IDs
zeroed (slot and global entry), re-signed with fresh MD5s.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from er_save_manager.games.save_identify import identify_game
from er_save_manager.games.Sekiro import character_ops
from er_save_manager.games.Sekiro.parser import SekiroParser
from er_save_manager.games.Sekiro.save import SekiroSave
from er_save_manager.games.Sekiro.slot import SUMMARY_EMPTY, LayoutError, SekiroSlot

FIXTURE = Path(__file__).parent / "fixtures" / "S0000_sanitized.sl2.zip"
OWNER = 0x0110000100001234


@pytest.fixture(scope="module")
def raw() -> bytes:
    with zipfile.ZipFile(FIXTURE) as zf:
        return zf.read("S0000_sanitized.sl2")


@pytest.fixture
def save(raw) -> SekiroSave:
    return SekiroSave.from_bytes(raw)


def _owned(raw: bytes, steam_id: int) -> SekiroSave:
    """A copy of the fixture owned by steam_id (global entry and slot 0)."""
    s = SekiroSave.from_bytes(raw)
    s._parser.get_entry(10)[0x24:0x2C] = steam_id.to_bytes(8, "little")
    s.characters[0].steam_id = steam_id
    return SekiroSave.from_bytes(s.to_bytes())


def test_round_trip_is_byte_identical(raw, save):
    assert save.to_bytes() == raw
    parser = SekiroParser.from_bytes(raw)
    assert all(parser.checksum_ok(i) for i in range(11))


def test_identify(tmp_path, raw):
    path = tmp_path / "S0000.sl2"
    path.write_bytes(raw)
    assert identify_game(path) == "sekiro"


def test_slot_fields(save):
    char = save.characters[0]
    assert char is not None
    assert save.characters[1:] == [None] * 9
    assert sorted(char.sections) == [*range(1000, 1017), 1018]
    assert char.ng_cycle == 1
    assert char.name == "NG+1"
    assert char.steam_id == 0
    assert char.play_time_seconds > 0
    assert save.summaries.active(0)
    assert not any(save.summaries.active(i) for i in range(1, 10))


def test_broken_chain_raises(save):
    data = bytearray(save.characters[0].get_raw())
    data[4:8] = (999).to_bytes(4, "little")
    with pytest.raises(LayoutError):
        SekiroSlot(0, data)


def test_copy_swap_delete(raw):
    s = _owned(raw, OWNER)
    character_ops.copy_slot(s, 0, 4)
    character_ops.swap_slots(s, 4, 7)
    out = SekiroSave.from_bytes(s.to_bytes())
    assert out.characters[4] is None
    assert out.characters[7].get_raw() == out.characters[0].get_raw()
    assert out.summaries.read(7) == out.summaries.read(0)
    assert out.summaries.read(4) == s.summaries.read(4)
    assert not out.summaries.active(4)
    assert out.summaries.in_use(7) and not out.summaries.in_use(4)

    character_ops.delete_slot(out, 7)
    again = SekiroSave.from_bytes(out.to_bytes())
    assert again.characters[7] is None
    assert again.summaries.read(7) == SUMMARY_EMPTY
    assert not again.summaries.in_use(7)


def test_transfer_takes_target_steam_id(raw):
    source = SekiroSave.from_bytes(raw)
    target = _owned(raw, OWNER)
    character_ops.transfer_slot(source, 0, target, 2)
    out = SekiroSave.from_bytes(target.to_bytes())
    assert out.characters[2].steam_id == OWNER
    assert out.summaries.read(2) == source.summaries.read(0)
    assert source.characters[0].steam_id == 0


def test_export_import(tmp_path, raw):
    source = SekiroSave.from_bytes(raw)
    path = tmp_path / "char.sekc"
    character_ops.export_character(source, 0, path)
    target = _owned(raw, OWNER)
    character_ops.import_character(target, 9, path)
    out = SekiroSave.from_bytes(target.to_bytes())
    assert out.characters[9].steam_id == OWNER
    assert out.characters[9].ng_cycle == 1
    assert out.summaries.read(9) == source.summaries.read(0)

    damaged = bytearray(path.read_bytes())
    damaged[100] ^= 0xFF
    path.write_bytes(damaged)
    with pytest.raises(ValueError, match="Checksum"):
        character_ops.import_character(target, 8, path)


def test_empty_source_rejected(save):
    with pytest.raises(ValueError, match="empty"):
        character_ops.copy_slot(save, 3, 4)


# --- Inventory ---------------------------------------------------------------


def _item(name: str, category: str | None = None) -> dict:
    from er_save_manager.games.Sekiro import catalog

    return next(
        i
        for i in catalog.items()
        if i["name"] == name and (category is None or i["category"] == category)
    )


def _reparse(save: SekiroSave):
    return SekiroSave.from_bytes(save.to_bytes()).characters[0]


def test_inventory_counts_match_headers(save):
    char = save.characters[0]
    _, _, held, storage = char._item_blocks()
    held_items, stored = char.held_items(), char.storage_items()
    assert char._read(held + 4) == sum(1 for e in held_items if not e.is_key)
    assert char._read(held + 8) == sum(1 for e in held_items if e.is_key)
    assert char._read(storage + 4) == sum(1 for e in stored if not e.is_key)


def test_add_goods_stacks_and_caps(save):
    from er_save_manager.games.Sekiro.inventory_tab import spawn_item

    char = save.characters[0]
    pellet = _item("Pellet")
    before = next(
        (e.quantity for e in char.held_items() if e.item_id == pellet["id"]), 0
    )
    assert spawn_item(char, pellet, 999, False) == ""
    char = _reparse(save)
    stack = [e for e in char.held_items() if e.item_id == pellet["id"]]
    assert len(stack) == 1
    assert stack[0].quantity == max(before, pellet["max_quantity"])


def test_add_new_goods_entry_index_and_registry(save):
    char = save.characters[0]
    _, _, held, _ = char._item_blocks()
    count = char._read(held + 4)
    item = next(
        i
        for i in _catalog_items()
        if i["category"] in ("consumables", "materials")
        and i["auto_replenish"]
        and i["id"] not in {e.item_id for e in char.held_items()}
    )
    entry = char.add_item(
        item["id"],
        3,
        sort_id=item["sort_id"],
        max_quantity=item["max_quantity"],
        register_replenish=True,
    )
    char = _reparse(save)
    assert char._read(held + 4) == count + 1
    assert entry.index >> 12 == item["sort_id"]
    assert entry.index & 0xFFF == 0x100 + entry.position
    assert char._read(held) >= entry.index & 0xFFF
    assert item["id"] in char.replenish_ids()
    others = [
        e.index & 0xFFF
        for e in char.held_items()
        if not e.is_key and e.offset != entry.offset
    ]
    assert entry.index & 0xFFF not in others


def _catalog_items():
    from er_save_manager.games.Sekiro import catalog

    return catalog.items()


def test_spawn_skill_adds_companions_and_gaitem(save):
    from er_save_manager.games.Sekiro.inventory_tab import (
        remove_with_companions,
        spawn_item,
    )

    char = save.characters[0]
    held = {e.item_id for e in char.held_items()}
    art = next(
        i
        for i in _catalog_items()
        if i["category"] == "combat_arts" and i["id"] not in held and i["companions"]
    )
    assert spawn_item(char, art, 1, False) == ""
    assert spawn_item(char, art, 1, False).endswith("already held")
    char = _reparse(save)
    ids = {e.item_id for e in char.held_items()}
    assert art["id"] in ids
    assert set(art["companions"]) <= ids
    entry = next(e for e in char.held_items() if e.item_id == art["id"])
    start = char._item_blocks()[0]
    pos = entry.handle & 0xFFFF
    assert entry.handle >> 16 == 0x8080
    assert char._read(start + pos * 0x3C) == entry.handle
    assert char._read(start + pos * 0x3C + 4) == art["id"]

    remove_with_companions(char, entry)
    ids = {e.item_id for e in char.held_items()}
    assert art["id"] not in ids
    assert not set(art["companions"]) & ids


def test_key_item_goes_to_key_list(save):
    char = save.characters[0]
    _, _, held, _ = char._item_blocks()
    key = next(
        i
        for i in _catalog_items()
        if i["key_item"]
        and not i["hidden"]
        and i["id"] not in {e.item_id for e in char.held_items()}
    )
    keys = char._read(held + 8)
    entry = char.add_item(key["id"], 1, sort_id=key["sort_id"], key_item=True)
    assert entry.is_key
    assert entry.index & 0xFFF == entry.position
    assert char._read(held + 8) == keys + 1


def test_move_to_storage_and_back(save):
    char = save.characters[0]
    _, _, held, storage = char._item_blocks()
    goods = next(
        e
        for e in char.held_items()
        if not e.is_key
        and e.item_id >> 28 == 4
        and not char.is_equipped(e)
        and e.item_id not in {s.item_id for s in char.storage_items()}
        and _catalog_items_by_id().get(e.item_id, {}).get("storable")
    )
    item = _catalog_items_by_id()[goods.item_id]
    held_count, stored_count = char._read(held + 4), char._read(storage + 4)
    moved = char.move_item(goods, item["max_storage"])
    assert moved.in_storage
    assert char._read(held + 4) == held_count - 1
    assert char._read(storage + 4) == stored_count + 1
    back = char.move_item(moved, item["max_quantity"])
    assert not back.in_storage
    assert char._read(storage + 4) == stored_count


def _catalog_items_by_id():
    from er_save_manager.games.Sekiro import catalog

    return catalog.by_id()


def test_equipped_item_cannot_be_removed(save):
    char = save.characters[0]
    equipped = next(e for e in char.held_items() if char.is_equipped(e))
    with pytest.raises(ValueError, match="equipped"):
        char.remove_item(equipped)


def test_catalog_icons():
    from er_save_manager.games.Sekiro import catalog

    missing = [
        i["name"] for i in catalog.spawnable() if catalog.get_icon(i["icon_id"]) is None
    ]
    assert not missing
