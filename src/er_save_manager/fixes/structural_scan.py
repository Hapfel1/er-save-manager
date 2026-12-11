"""
Structural integrity checks for character slot data.

These look at internal consistency of
gaitem_map handle uniqueness, dangling inventory rows,
storage counters, and the size of the world-state struct chain.

RebuildRoundtripFix, DuplicateGaitemHandleFix, and WorldStructSizeFix
are report-only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from er_save_manager.parser.inventory_ops import _patch_slot, _select_inventory
from er_save_manager.parser.slot_rebuild import rebuild_slot_with_map

from .base import BaseFix, FixResult

if TYPE_CHECKING:
    from er_save_manager.parser import Save

# Handle prefixes that identify a real gaitem_map entry. Talisman and
# goods items use a direct handle computed from the item id instead and
# are expected to repeat across stacks, they are excluded everywhere in
# this module that compares against gaitem_map.
_GAITEM_PREFIXES = (0x80000000, 0x90000000, 0xC0000000)

# The five variable structs between event_flags and coordinates stay
# in the low thousands of bytes at most. Absolute sanity bound, not a precise expected value.
_WORLD_STRUCT_SIZE_WARN = 20000

_WORLD_STRUCT_NAMES = (
    "field_area",
    "world_area",
    "world_geom_man",
    "world_geom_man2",
    "rend_man",
)


# Sections rebuild_slot() cannot round-trip.
_UNRELIABLE_SECTIONS = {"padding_after_player_coordinates"}


class RebuildRoundtripFix(BaseFix):
    """
    Re-serializes the slot from its parsed fields and compares against
    the raw bytes on disk. A mismatch outside
    those means some size-prefixed struct's declared size no longer
    matches its actual content, or a tracked offset is stale.

    slot.rest (whatever follows player_data_hash) is excluded on
    purpose, rebuild_slot() itself never writes it, treating it as
    discardable padding.
    """

    name = "Rebuild Round-trip"
    description = (
        "Checks that the slot re-serializes byte-for-byte up through player_data_hash"
    )

    def _compare(self, save: Save, slot) -> tuple[bytes, bytes, int]:
        data_start = slot.data_start
        rebuilt, sections = rebuild_slot_with_map(slot)
        end = sections[-1]["end"] if sections else len(rebuilt)
        raw = bytearray(save._raw_data[data_start : data_start + end])
        rebuilt = bytearray(rebuilt[:end])

        # Mask out unreliable sections identically in both buffers so
        # they can never contribute a difference.
        for section in sections:
            if section["name"] in _UNRELIABLE_SECTIONS:
                s, e = section["start"], section["end"]
                raw[s:e] = b"\x00" * (e - s)
                rebuilt[s:e] = b"\x00" * (e - s)

        return bytes(raw), bytes(rebuilt), end

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        raw, rebuilt, _ = self._compare(save, slot)
        return raw != rebuilt

    def apply(self, save: Save, slot_index: int) -> FixResult:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")

        raw, rebuilt, end = self._compare(save, slot)

        if raw == rebuilt:
            return FixResult(applied=False, description="Rebuild matches raw data")

        first_diff = next(
            (i for i in range(len(raw)) if raw[i] != rebuilt[i]), len(raw)
        )
        return FixResult(
            applied=False,
            description="Rebuild mismatch detected, no automatic correction available",
            details=[
                f"First difference at slot offset 0x{first_diff:x}",
                f"Compared 0x{end:x} bytes, excluding the slot.rest tail and known-unreliable sections",
            ],
        )


class DuplicateGaitemHandleFix(BaseFix):
    """
    Checks gaitem_map only for a handle used by more than one entry.
    Talisman and goods rows are not part of gaitem_map and are not
    checked here, they use a direct handle and duplicate by design.
    Report-only, reassigning a handle would also require finding and
    updating whichever inventory row points at it, which needs manual
    review to do safely.
    """

    name = "Duplicate Gaitem Handle"
    description = "Checks gaitem_map for a handle used by more than one entry"

    def _find_duplicates(self, slot) -> list[str]:
        seen: dict[int, int] = {}
        details = []
        for idx, g in enumerate(slot.gaitem_map):
            if g.gaitem_handle == 0:
                continue
            if g.gaitem_handle in seen:
                details.append(
                    f"handle 0x{g.gaitem_handle:08X} used by gaitem_map "
                    f"entries {seen[g.gaitem_handle]} and {idx}"
                )
            else:
                seen[g.gaitem_handle] = idx
        return details

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        return bool(self._find_duplicates(slot))

    def apply(self, save: Save, slot_index: int) -> FixResult:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")

        details = self._find_duplicates(slot)
        if not details:
            return FixResult(applied=False, description="No duplicate gaitem handles")

        return FixResult(
            applied=False,
            description="Duplicate gaitem handles found, no automatic correction available",
            details=details,
        )


class WorldStructSizeFix(BaseFix):
    """
    Absolute-bound sanity check on the five variable-size structs between
    event_flags and coordinates (field_area, world_area, world_geom_man,
    world_geom_man2, rend_man). Report-only,
    the correct content cannot be reconstructed from the size alone.
    """

    name = "World Struct Size"
    description = "Checks field_area/world_area/world_geom_man/world_geom_man2/rend_man for implausible sizes"

    def _oversized(self, slot) -> list[str]:
        details = []
        for name in _WORLD_STRUCT_NAMES:
            struct_obj = getattr(slot, name, None)
            if struct_obj is None:
                continue
            size = struct_obj.size
            if size < 0 or size > _WORLD_STRUCT_SIZE_WARN:
                details.append(
                    f"{name}.size is {size}, outside expected range "
                    f"(0-{_WORLD_STRUCT_SIZE_WARN})"
                )
        return details

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        return bool(self._oversized(slot))

    def apply(self, save: Save, slot_index: int) -> FixResult:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")

        details = self._oversized(slot)
        if not details:
            return FixResult(
                applied=False, description="World struct sizes look plausible"
            )

        return FixResult(
            applied=False,
            description="World struct size out of range, no automatic correction available",
            details=details,
        )


class DanglingInventoryHandleFix(BaseFix):
    """
    Inventory rows carrying a gaitem-style handle (weapon, armor, or gem
    prefix) with no matching gaitem_map entry. The item this row pointed
    to no longer exists, so clearing the row loses nothing recoverable.
    Checks held and storage, common and key items.
    """

    name = "Dangling Inventory Handle"
    description = (
        "Clears inventory rows referencing a gaitem handle that no longer exists"
    )

    def _find(self, slot) -> list[tuple[str, str, int]]:
        gaitem_handles = {
            g.gaitem_handle for g in slot.gaitem_map if g.gaitem_handle != 0
        }
        found = []
        for location in ("held", "storage"):
            inv = _select_inventory(slot, location)
            for kind, items in (("common", inv.common_items), ("key", inv.key_items)):
                for i, it in enumerate(items):
                    h = it.gaitem_handle
                    if (
                        h != 0
                        and (h & 0xF0000000) in _GAITEM_PREFIXES
                        and h not in gaitem_handles
                    ):
                        found.append((location, kind, i))
        return found

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        return bool(self._find(slot))

    def apply(self, save: Save, slot_index: int) -> FixResult:
        from er_save_manager.parser.equipment import InventoryItem

        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")

        found = self._find(slot)
        if not found:
            return FixResult(applied=False, description="No dangling inventory handles")

        details = []
        for location, kind, i in found:
            inv = _select_inventory(slot, location)
            items = inv.common_items if kind == "common" else inv.key_items
            h = items[i].gaitem_handle
            items[i] = InventoryItem()
            if kind == "common":
                inv.common_item_count = max(0, inv.common_item_count - 1)
            else:
                inv.key_item_count = max(0, inv.key_item_count - 1)
            details.append(f"{location} {kind}_items[{i}]: cleared handle 0x{h:08X}")

        _patch_slot(save, slot_index, slot)

        return FixResult(
            applied=True,
            description=f"Cleared {len(found)} dangling inventory row(s)",
            details=details,
        )


class StorageInventoryCountersFix(BaseFix):
    """
    Same check as InventoryCountersFix, for storage instead of held.
    InventoryCountersFix only covers slot.inventory_held, storage box
    counters are not checked anywhere else.
    """

    name = "Storage Inventory Counters"
    description = "Repairs corrupted storage box item counters"

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        inv = slot.inventory_storage_box
        actual_common = sum(1 for it in inv.common_items if it.gaitem_handle != 0)
        actual_key = sum(1 for it in inv.key_items if it.gaitem_handle != 0)
        return (
            inv.common_item_count != actual_common or inv.key_item_count != actual_key
        )

    def apply(self, save: Save, slot_index: int) -> FixResult:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")

        inv = slot.inventory_storage_box
        actual_common = sum(1 for it in inv.common_items if it.gaitem_handle != 0)
        actual_key = sum(1 for it in inv.key_items if it.gaitem_handle != 0)

        details = []
        changed = False

        if inv.common_item_count != actual_common:
            details.append(
                f"common_item_count: {inv.common_item_count} -> {actual_common}"
            )
            inv.common_item_count = actual_common
            changed = True

        if inv.key_item_count != actual_key:
            details.append(f"key_item_count: {inv.key_item_count} -> {actual_key}")
            inv.key_item_count = actual_key
            changed = True

        if not changed:
            return FixResult(applied=False, description="Storage counters are correct")

        _patch_slot(save, slot_index, slot)

        return FixResult(
            applied=True,
            description="Storage counters repaired",
            details=details,
        )


# Unreferenced Dagger +0 weapon records the game adds to a character loaded
# after another one in the same session, about this many per load.
_LEAKED_ITEM_ID = 1000000
_LEAKED_PER_LOAD = 2600


def leaked_gaitem_indices(slot) -> list[int]:
    """gaitem_map positions of Dagger +0 weapon records that no inventory
    row, equip slot or weapon's Ash of War handle points at."""
    refs = set()
    for location in ("held", "storage"):
        inv = _select_inventory(slot, location)
        for it in inv.common_items + inv.key_items:
            if it.quantity:
                refs.add(it.gaitem_handle)
    refs |= {g.gem_gaitem_handle for g in slot.gaitem_map if g.gem_gaitem_handle}
    equipped = getattr(slot, "equipped_items_gaitem_handle", None)
    if equipped is not None:
        refs |= {v for v in vars(equipped).values() if isinstance(v, int)}
    return [
        k
        for k, g in enumerate(slot.gaitem_map)
        if g.item_id == _LEAKED_ITEM_ID
        and g.gaitem_handle & 0xF0000000 == 0x80000000
        and g.gaitem_handle not in refs
    ]


class LeakedGaitemRecordsFix(BaseFix):
    """
    Dagger +0 records nothing points at, which the game carries from one
    character into the next when a second character loads in the same
    session. They count against the gaitem table: a character whose records
    plus one more batch exceed the table crashes when it is loaded after
    another character, and loads fine as the first load.
    """

    name = "Leaked Item Records"
    description = (
        "Removes unused Dagger records the game leaks between characters,"
        " which can crash the game when the character is loaded second"
    )

    def _leaked(self, slot) -> list[int]:
        leaked = leaked_gaitem_indices(slot)
        if not leaked:
            return []
        live = sum(1 for g in slot.gaitem_map if g.gaitem_handle not in (0, 0xFFFFFFFF))
        if live + _LEAKED_PER_LOAD <= len(slot.gaitem_map):
            return []
        return leaked

    def detect(self, save: Save, slot_index: int) -> bool:
        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return False
        return bool(self._leaked(slot))

    def apply(self, save: Save, slot_index: int) -> FixResult:
        from er_save_manager.parser.inventory_ops import _remove_gaitem

        slot = self.get_slot(save, slot_index)
        if slot.is_empty():
            return FixResult(applied=False, description="Slot is empty")
        leaked = self._leaked(slot)
        if not leaked:
            return FixResult(applied=False, description="No leaked item records")
        for k in reversed(leaked):
            _remove_gaitem(save, slot_index, slot, k)
        return FixResult(
            applied=True,
            description=f"Removed {len(leaked)} leaked item records",
        )
