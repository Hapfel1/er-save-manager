"""
Tests for er_save_manager.parser.inventory_ops.

A gaitem insert shifts 13 tracked offsets by the same amount; missing one
corrupts the save. Test item IDs (88880000+) collide with nothing in the
fixture's inventory: _find_gaitem_by_item matches weapons by
base_id // 10000 * 10000.
"""

from __future__ import annotations

import random
from types import SimpleNamespace

import pytest

from er_save_manager.fixes.checksum import check_slot_checksum
from er_save_manager.parser import load_save
from er_save_manager.parser.er_types import Gaitem
from er_save_manager.parser.inventory_ops import (
    UPGRADE_CAP_ASH,
    UPGRADE_CAP_SOMBER,
    UPGRADE_CAP_STANDARD,
    _next_gaitem_handle,
    add_item,
    deferred_inventory_patch,
    owns_item,
    remove_item,
    set_quantity,
    validate_upgrade,
)
from er_save_manager.parser.slot_rebuild import rebuild_slot_with_map

WEAPON = 88880000
ARMOR = 0x10000000 | 88880000
TALISMAN = 0x20000000 | 88880000
GOODS = 0x40000000 | 88880000
SLOT_SIZE = 0x280000

# add/remove rewrite the inventory arrays and the gaitem map; a gaitem insert
# trims the stale serializer buffer after the parsed data (slot.rest)
_INVENTORY_SECTIONS = {"inventory_held", "inventory_storage_box", "gaitem_map", "rest"}


def _slot_bytes(save) -> bytes:
    start = save.character_slots[0].data_start
    return bytes(save._raw_data[start : start + SLOT_SIZE])


def _assert_only_inventory_changed(save, before: bytes):
    after = _slot_bytes(save)
    for s in rebuild_slot_with_map(save.character_slots[0])[1]:
        if s["name"] not in _INVENTORY_SECTIONS:
            assert before[s["start"] : s["end"]] == after[s["start"] : s["end"]], s[
                "name"
            ]


def _live_gaitems(slot) -> int:
    return sum(1 for g in slot.gaitem_map if g.gaitem_handle not in (0, 0xFFFFFFFF))


def test_validate_upgrade():
    assert validate_upgrade(UPGRADE_CAP_STANDARD, "standard") == UPGRADE_CAP_STANDARD
    assert validate_upgrade(UPGRADE_CAP_SOMBER, "somber") == UPGRADE_CAP_SOMBER
    assert validate_upgrade(UPGRADE_CAP_ASH, "ash") == UPGRADE_CAP_ASH
    assert validate_upgrade(15, "standard", convergence=True) == 15
    assert validate_upgrade(15, "somber", convergence=True) == 15
    for args in (
        (UPGRADE_CAP_STANDARD + 1, "standard"),
        (-1, "standard"),
        (1, "nonsense"),
    ):
        with pytest.raises(ValueError):
            validate_upgrade(*args)
    with pytest.raises(ValueError):
        validate_upgrade(20, "standard", convergence=True)


def test_next_gaitem_handle():
    def slot(handles, size=0x1400):
        gaitem_map = [Gaitem() for _ in range(size)]
        for g, h in zip(gaitem_map, handles, strict=False):
            g.gaitem_handle = h
        return SimpleNamespace(gaitem_map=gaitem_map)

    # Index past the map wraps and bumps the generation
    assert (
        _next_gaitem_handle(slot([0x90811234, 0x808113FF, 0xC0800000]), 0x80000000)
        == 0x80820001
    )
    # Used indices are skipped
    assert (
        _next_gaitem_handle(slot([0x80800010, 0x90800011, 0xC07F0012]), 0x90000000)
        == 0x90800013
    )
    # 0xFF wrapped to 0x80, so 0x80 is the newest generation
    assert (
        _next_gaitem_handle(slot([0x80FE1000, 0x80FF1200, 0x80800005]), 0xC0000000)
        == 0xC0800006
    )
    with pytest.raises(ValueError):
        _next_gaitem_handle(
            slot([0x80800000 | i for i in range(8)], size=8), 0x80000000
        )


def test_add_goods_and_talismans(sanitized_save):
    slot = sanitized_save.character_slots[0]
    gaitems = _live_gaitems(slot)
    count = slot.inventory_held.common_item_count

    # Goods and talismans use direct handles, never gaitem entries
    assert (
        add_item(sanitized_save, 0, GOODS, quantity=5, location="held")["quantity"] == 5
    )
    assert _live_gaitems(slot) == gaitems
    assert slot.inventory_held.common_item_count == count + 1
    with pytest.raises(ValueError):
        add_item(sanitized_save, 0, GOODS, quantity=1, location="held")
    add_item(sanitized_save, 0, TALISMAN, quantity=1, location="held")
    add_item(sanitized_save, 0, TALISMAN, quantity=1, location="held")
    with pytest.raises(ValueError):
        add_item(sanitized_save, 0, 0x30000000 | 1, quantity=1)


def test_owns_item(sanitized_save):
    slot = sanitized_save.character_slots[0]
    assert not owns_item(slot, WEAPON)
    assert not owns_item(slot, TALISMAN)
    add_item(sanitized_save, 0, WEAPON + 5, quantity=1, location="storage")
    add_item(sanitized_save, 0, TALISMAN, quantity=1, location="held")
    # A +5 copy in storage counts for the base weapon
    assert owns_item(slot, WEAPON)
    assert owns_item(slot, TALISMAN)
    assert not owns_item(slot, ARMOR)


def test_add_weapon_counters_follow_entry_positions(sanitized_save):
    held = sanitized_save.character_slots[0].inventory_held
    top = len(held.key_items) + len(held.common_items) - 1
    # Drifted state from older versions: count one too high, counter past
    # the last valid index
    held.common_item_count += 1
    held.equip_index_counter = top + 90

    result = add_item(sanitized_save, 0, WEAPON, quantity=1, location="held", upgrade=5)
    slot = sanitized_save.character_slots[0]
    gaitem = slot.gaitem_map[result["gaitem_slot"]]
    assert gaitem.gaitem_handle == result["gaitem_handle"]
    assert gaitem.item_id % 100 == 5
    assert held.common_item_count == sum(
        1 for it in held.common_items if it.gaitem_handle
    )
    assert held.equip_index_counter == top

    held.equip_index_counter = 0
    result = add_item(sanitized_save, 0, WEAPON + 10000, quantity=1, location="held")
    assert held.equip_index_counter == len(held.key_items) + result["inventory_slot"]


def _acq(inv):
    return [
        it.acquisition_index
        for it in (*inv.common_items, *inv.key_items)
        if it.gaitem_handle
    ]


def test_add_follows_game_acquisition_counter(sanitized_save):
    slot = sanitized_save.character_slots[0]
    held, storage = slot.inventory_held, slot.inventory_storage_box
    # Game-written state: next index is 2 * counter, counter grows by 1
    held.acquisition_index_counter = (max(_acq(held)) + 2) // 2
    counter = held.acquisition_index_counter
    storage_counter = storage.acquisition_index_counter

    for k in range(3):
        result = add_item(sanitized_save, 0, GOODS + k, quantity=1, location="held")
        assert result["acquisition_index"] == max(_acq(held))
        assert held.acquisition_index_counter == counter + k + 1
    assert storage.acquisition_index_counter == storage_counter

    # Counter equal to the top index (older editor writes) is not doubled
    held.acquisition_index_counter = max(_acq(held))
    top = max(_acq(held))
    result = add_item(sanitized_save, 0, GOODS + 10, quantity=1, location="held")
    assert result["acquisition_index"] == top + 2
    assert held.acquisition_index_counter == top + 1


def test_add_to_storage_uses_storage_index_space(sanitized_save):
    slot = sanitized_save.character_slots[0]
    held, storage = slot.inventory_held, slot.inventory_storage_box
    held_counter = held.acquisition_index_counter
    storage_top = max(_acq(storage), default=0)

    result = add_item(sanitized_save, 0, GOODS, quantity=1, location="storage")
    assert storage_top < result["acquisition_index"] <= storage_top + 2
    assert held.acquisition_index_counter == held_counter


def test_add_renumbers_wrapped_acquisition_indices(sanitized_save):
    held = sanitized_save.character_slots[0].inventory_held
    live = [it for it in held.common_items if it.gaitem_handle]
    live[0].acquisition_index = 0x86EE5970
    live[1].acquisition_index = 0xFFFFFFFE
    held.acquisition_index_counter = 0x86EE5973
    n = len(_acq(held))

    result = add_item(sanitized_save, 0, GOODS, quantity=1, location="held")
    indices = _acq(held)
    assert sorted(indices) == list(range(2, 2 * (n + 1) + 1, 2))
    assert live[1].acquisition_index == 2 * n
    assert live[0].acquisition_index == 2 * n - 2
    assert result["acquisition_index"] == 2 * n + 2
    assert held.acquisition_index_counter == n + 2


def test_bulk_add_keeps_handle_indices_in_range_and_unique(sanitized_save):
    for k in range(150):
        item = (ARMOR if k % 2 else WEAPON) + k * 10000
        add_item(sanitized_save, 0, item, quantity=1, location="held")
    slot = sanitized_save.character_slots[0]
    indices = [g.gaitem_handle & 0xFFFF for g in slot.gaitem_map if g.gaitem_handle]
    assert max(indices) < len(slot.gaitem_map)
    assert len(set(indices)) == len(indices)


def test_deferred_batch_matches_plain(sanitized_save_path):
    """A batch (deferred writes, kept scan results) gives the same bytes and
    results as single calls, also with removals between the adds."""

    def edit(save):
        rnd = random.Random(7)
        added, log = [], []
        for _ in range(300):
            if added and rnd.random() < 0.35:
                item, location = added.pop(rnd.randrange(len(added)))
                log.append(remove_item(save, 0, item, location))
                continue
            kind = rnd.choice((WEAPON, ARMOR, TALISMAN, GOODS))
            item = kind + rnd.randrange(30) * 10000
            try:
                result = add_item(save, 0, item, 1, rnd.choice(("held", "storage")))
            except ValueError as e:
                log.append(str(e))
                continue
            added.append((item, result["location"]))
            log.append(result)
        stack = GOODS + 99 * 10000
        log.append(add_item(save, 0, stack, 5, "held"))
        log.append(set_quantity(save, 0, stack, 9, log[-1]["location"]))
        return log

    plain, deferred = load_save(sanitized_save_path), load_save(sanitized_save_path)
    expected = edit(plain)
    with deferred_inventory_patch():
        assert edit(deferred) == expected
    assert deferred._raw_data == plain._raw_data


def test_add_to_full_inventory_changes_nothing(sanitized_save):
    slot = sanitized_save.character_slots[0]
    for inv in (slot.inventory_held, slot.inventory_storage_box):
        for it in inv.common_items:
            if it.gaitem_handle == 0:
                it.gaitem_handle = GOODS
    before_map = [g.gaitem_handle for g in slot.gaitem_map]
    before_raw = bytes(sanitized_save._raw_data)
    with pytest.raises(ValueError):
        add_item(
            sanitized_save,
            0,
            WEAPON,
            quantity=1,
            location="held",
            gem_full_id=0x80000000 | 10000,
        )
    assert [g.gaitem_handle for g in slot.gaitem_map] == before_map
    assert bytes(sanitized_save._raw_data) == before_raw


def test_add_then_remove_touches_only_inventory_sections(sanitized_save):
    before = _slot_bytes(sanitized_save)
    for item in (WEAPON, ARMOR):
        result = add_item(sanitized_save, 0, item, quantity=1, location="held")
        remove_item(sanitized_save, 0, item, location=result["location"])
        slot = sanitized_save.character_slots[0]
        assert slot.gaitem_map[result["gaitem_slot"]].gaitem_handle == 0
    _assert_only_inventory_changed(sanitized_save, before)


def test_offsets_hold_after_reload(sanitized_save_copy):
    save = load_save(str(sanitized_save_copy))
    slot = save.character_slots[0]
    before = (
        slot.world_area_weather.area_id,
        slot.world_area_weather.weather_type,
        slot.dlc.preorder_the_ring,
        slot.dlc.shadow_of_erdtree,
        slot.steam_id,
        bytes(slot.event_flags[:200]),
    )
    add_item(save, 0, WEAPON, quantity=1, location="held", upgrade=3)
    save.recalculate_checksums()
    save.to_file(str(sanitized_save_copy))

    reloaded = load_save(str(sanitized_save_copy))
    r = reloaded.character_slots[0]
    assert (
        r.world_area_weather.area_id,
        r.world_area_weather.weather_type,
        r.dlc.preorder_the_ring,
        r.dlc.shadow_of_erdtree,
        r.steam_id,
        bytes(r.event_flags[:200]),
    ) == before
    assert check_slot_checksum(reloaded, 0)[0]


def test_remove_and_set_quantity(sanitized_save):
    with pytest.raises(ValueError):
        remove_item(sanitized_save, 0, GOODS, location="held")
    with pytest.raises(ValueError):
        set_quantity(sanitized_save, 0, GOODS, quantity=5, location="held")

    add_item(sanitized_save, 0, GOODS, quantity=1, location="held")
    before = _slot_bytes(sanitized_save)
    result = set_quantity(sanitized_save, 0, GOODS, quantity=99, location="held")
    assert (result["old_quantity"], result["new_quantity"]) == (1, 99)
    # set_quantity edits the entry in place: no gaitem change, no offset shift
    _assert_only_inventory_changed(sanitized_save, before)
    with pytest.raises(ValueError):
        set_quantity(sanitized_save, 0, GOODS, quantity=0, location="held")

    count = sanitized_save.character_slots[0].inventory_held.common_item_count
    remove_item(sanitized_save, 0, GOODS, location="held")
    assert (
        sanitized_save.character_slots[0].inventory_held.common_item_count == count - 1
    )


def test_unequip_writes_the_game_empty_forms(sanitized_save_path, tmp_path):
    from er_save_manager.parser import equip_ops

    save = load_save(sanitized_save_path)
    # Without a held bare Head entry, unequip adds one as the game does
    remove_item(save, 0, 0x10000000 | equip_ops.ARMOR_PLACEHOLDERS["head"], "held")
    slot = save.character_slots[0]
    worn = {
        h
        for h in vars(slot.equipped_items_gaitem_handle).values()
        if h not in (0, 0xFFFFFFFF)
    }
    assert worn
    done, kept = equip_ops.unequip(save, 0, worn)
    assert not kept
    out = tmp_path / "unequipped.sl2"
    save.recalculate_checksums()
    save.to_file(out)
    slot = load_save(out).character_slots[0]
    ids, handles = slot.equipped_items_item_id, slot.equipped_items_gaitem_handle
    mirror, index = slot.equipped_armaments_and_items, slot.equipped_items_equip_index
    held = {
        it.gaitem_handle: n
        for n, it in enumerate(slot.inventory_held.common_items)
        if it.gaitem_handle
    }
    key_cap = len(slot.inventory_held.key_items)
    for key in equip_ops.WEAPON_SLOTS:
        assert (getattr(ids, key), getattr(mirror, key)) == (110000, 110000)
        assert getattr(index, key) == key_cap + held[getattr(handles, key)]
    for key, bare in equip_ops.ARMOR_PLACEHOLDERS.items():
        assert (getattr(ids, key), getattr(mirror, key)) == (bare, 0x10000000 | bare)
        assert getattr(index, key) == key_cap + held[getattr(handles, key)]
    for key in ("talisman1", "talisman2", "arrows1", "bolts1"):
        assert getattr(handles, key) == 0
        assert getattr(ids, key) == getattr(index, key) == 0xFFFFFFFF
    assert not any(h in worn for h in vars(handles).values())
    for key in equip_ops.WEAPON_SLOTS + tuple(equip_ops.ARMOR_PLACEHOLDERS):
        form = (getattr(ids, key), getattr(mirror, key), getattr(handles, key))
        assert equip_ops.empty_form(slot, key, getattr(handles, key)) == form


def test_equipment_bonus_moves_base_resources(sanitized_save_path, tmp_path):
    from er_save_manager.data.stat_curves import base_resource
    from er_save_manager.parser import equip_ops

    save = load_save(sanitized_save_path)
    slot = save.character_slots[0]
    pgd = slot.player_game_data
    vig, end = pgd.vigor, pgd.endurance
    hp_gap = pgd.max_hp - pgd.base_max_hp
    # Radagon's Soreseal: Vigor and Endurance +5
    slot.equipped_items_item_id.talisman1 = 1051
    equip_ops._patch_equipment(save, 0, slot)
    out = tmp_path / "soreseal.co2"
    save.recalculate_checksums()
    save.to_file(out)
    pgd = load_save(out).character_slots[0].player_game_data
    assert pgd.base_max_hp == base_resource("hp", vig + 5)
    assert pgd.max_hp - pgd.base_max_hp == hp_gap
    assert pgd.base_max_sp == base_resource("sp", end + 5)
