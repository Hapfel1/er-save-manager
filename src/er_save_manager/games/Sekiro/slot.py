"""
Sekiro character slot and load-screen slot summaries.

=== SLOT ===

A slot is 0x100000 bytes: u32 0xFFFFFFFF, then a chain of sections

  [u32 id][u32 version][u32 size][0x14 zero bytes][size bytes of data]

with the next section header directly after the data. Ids run 1000-1016,
then 1018 (size 0) ends the chain; 1017 is not present. Every section has
the same size in every slot, so no edit grows or moves data. Bytes after
the chain are stale serializer buffer. An all-zero slot is empty.

Known section content (offsets relative to the section data):
  1000  event flags (layout not decoded)
  1001  +0x00 u64 Steam64 ID, +0xE0 u32 NG+ cycle, +0x12C u32 play time
        (seconds), +0x130 u32 map id; play time and map are mirrored in
        the slot summary
  1002  character stats
  1003  gaitem table, equipment, inventory, storage (below)
  1007  auto-replenish registry (below)
  1009  appearance block ("FACE", version 3)

=== ITEMS (section 1003) ===

  gaitem table: 6144 entries of 0x3C bytes; entry k holds a handle whose
    low 16 bits equal k, or handle 0 / item id 0xFFFFFFFF when unused.
    Weapons 0x8080xxxx: [handle][id][0][0][1][zeros]
    Armor 0x9080xxxx: [handle][id | 0x10000000][durability][u32][1][zeros]
  equipment, from the table end:
    +0x00 25 x u32 equip slot inventory index (low 12 bits), -1 when empty
    +0x84 25 x u32 handle of each equip slot
  held inventory block, then a quick item block, then the storage block.
  An inventory block is
    [u32 index high-water mark][u32 common count][u32 key count][u32 0]
    common[0x700] key[0x200], entries [u32 handle][u32 id][u32 qty][u32 index]
  with exact counts. Empty entry: handle 0, id 0xFFFFFFFF, qty 0, index 0.
  The storage block ends the section.
  Index: low 12 bits 0x100 + position for common entries, the position for
  key entries; high 20 bits sort key, param sortId (x100 for weapons).
  Goods: handle 0xB0000000 | id, item id 0x40000000 | id, no gaitem entry.
  Quick block: [u32][16 x (u32 handle, u32 index low 12 bits)], empty pairs
  (0, 0xFFFFFFFF).
  Learned skills and prosthetic tools are weapon entries; a combat art, a
  latent skill and an upgraded tool come with same-name companion entries
  (catalog.py).

=== AUTO-REPLENISH REGISTRY (section 1007) ===

  [u32 count][(u32 goods item id, u32 1) x count]: every goods item with
  EquipParamGoods autoReplenishType 2 the character has obtained.

=== SLOT SUMMARIES (global entry 10) ===

The load screen reads one record per slot from the global entry, not the
slots themselves. Records are contiguous; each holds a "FACE" block at a
fixed position, which locates the table:
  +0x04 u32 1 when the slot holds a character
  +0x08 u32 play time (seconds), +0x10 u32 map id (copies of section 1001)
Character copy, swap, transfer and import keep a slot's record with it.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

_CHAIN_START = 4
_SECTION_HEADER = 12
_SECTION_PAD = 0x14
_FIRST_SECTION = 1000
_END_SECTION = 1018

SEC_FLAGS = 1000
SEC_PLAYER = 1001
SEC_STATS = 1002
SEC_ITEMS = 1003
SEC_REPLENISH = 1007

_STEAM_ID_REL = 0x00
_NG_CYCLE_REL = 0xE0
_PLAY_TIME_REL = 0x12C
_MAP_ID_REL = 0x130

GAITEM_COUNT = 6144
_GAITEM_SIZE = 0x3C
_EQUIP_SLOTS = 25
_EQUIP_HANDLES_REL = 0x84
_EQUIP_BLOCK = 0xE8
_COMMON_CAP = 0x700
KEY_CAP = 0x200
_ENTRY_SIZE = 16
_BLOCK_HEADER = 16
_INV_BLOCK = _BLOCK_HEADER + (_COMMON_CAP + KEY_CAP) * _ENTRY_SIZE
_QUICK_BLOCK = 4 + 16 * 8
_COMMON_INDEX_BASE = 0x100
_INDEX_POS_MASK = 0xFFF
_SORT_KEY_MASK = 0xFFFFF
_EMPTY_ID = 0xFFFFFFFF

TYPE_WEAPON = 0x0
TYPE_ARMOR = 0x1
TYPE_GOODS = 0x4
_HANDLE_WEAPON = 0x80800000
_HANDLE_ARMOR = 0x90800000
_HANDLE_GOODS = 0xB0000000
_GAITEM_ONE = 1
_WEAPON_SORT_SCALE = 100

_FACE_MAGIC = b"FACE"
_SUMMARY_FACE_REL = 0x2C
SUMMARY_ACTIVE_REL = 0x04
SUMMARY_PLAY_TIME_REL = 0x08
SUMMARY_MAP_ID_REL = 0x10
# One u8 per slot before the summary table; the load screen lists only
# slots whose byte is 1.
_IN_USE_BEFORE_SUMMARIES = 0x2C

# Record of a slot that never held a character.
SUMMARY_EMPTY = bytes.fromhex(
    "00000000000000000000000000000000ffffffff0000000040749c4201000000"
    "0000000000000000ffffffff4641434503000000f00000000000000000000000"
    "00000000000000000000000000000000000000000000000000000000808080ff"
    "808080ff808080ff808080ff808080ff808080ff808080ff808080ff808080ff"
    "0000000080808080808080000000000000000000000000000000000080808080"
    "8080808080808080808080808080808080808080808080808080808080808080"
    "8080808080808080808080808080808080808080808080808080808080808080"
    "8080808080808080808080808080808080808080808080808080808080808080"
    "8080808080808080808080808080808080808080808080808080808000000000"
    "00000000000000000000000000000000d0eda142010000000100000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000ffffffffffffffff"
    "0000000000000000000000000000000001000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
)


class LayoutError(Exception):
    """Slot or global entry does not have the expected structure."""


def item_type(item_id: int) -> int:
    return item_id >> 28


@dataclass
class InventoryEntry:
    handle: int
    item_id: int
    quantity: int
    index: int
    offset: int
    position: int
    is_key: bool
    in_storage: bool

    @property
    def is_empty(self) -> bool:
        return self.handle == 0


def walk_sections(data: bytes | bytearray) -> dict[int, tuple[int, int]]:
    """Section id -> (data offset, data size), following the header chain."""
    sections: dict[int, tuple[int, int]] = {}
    pos = _CHAIN_START
    expected = _FIRST_SECTION
    while True:
        if pos + _SECTION_HEADER > len(data):
            raise LayoutError(f"Section chain runs past the slot at {pos:#x}")
        sec_id, _version, size = struct.unpack_from("<III", data, pos)
        if sec_id < expected or sec_id > _END_SECTION:
            raise LayoutError(
                f"Unexpected section id {sec_id} at {pos:#x} (expected {expected})"
            )
        start = pos + _SECTION_HEADER + _SECTION_PAD
        if start + size > len(data):
            raise LayoutError(f"Section {sec_id} runs past the slot")
        sections[sec_id] = (start, size)
        if sec_id == _END_SECTION:
            return sections
        expected = sec_id + 1
        pos = start + size


class SekiroSlot:
    """One character slot; edits write through to its bytearray."""

    def __init__(self, slot_index: int, data: bytearray) -> None:
        self.slot_index = slot_index
        self.data = data
        self.sections = {} if self.is_empty else walk_sections(data)

    @property
    def is_empty(self) -> bool:
        return not any(self.data[: _CHAIN_START + _SECTION_HEADER])

    def get_raw(self) -> bytearray:
        return self.data

    def _pos(self, section: int, rel: int, width: int) -> int:
        start, size = self.sections[section]
        if rel + width > size:
            raise LayoutError(f"Field {rel:#x} lies outside section {section}")
        return start + rel

    def _u32(self, section: int, rel: int) -> int:
        return struct.unpack_from("<I", self.data, self._pos(section, rel, 4))[0]

    @property
    def steam_id(self) -> int:
        pos = self._pos(SEC_PLAYER, _STEAM_ID_REL, 8)
        return struct.unpack_from("<Q", self.data, pos)[0]

    @steam_id.setter
    def steam_id(self, value: int) -> None:
        pos = self._pos(SEC_PLAYER, _STEAM_ID_REL, 8)
        struct.pack_into("<Q", self.data, pos, value)

    @property
    def ng_cycle(self) -> int:
        return self._u32(SEC_PLAYER, _NG_CYCLE_REL)

    @property
    def play_time_seconds(self) -> int:
        return self._u32(SEC_PLAYER, _PLAY_TIME_REL)

    @property
    def map_id(self) -> int:
        return self._u32(SEC_PLAYER, _MAP_ID_REL)

    @property
    def name(self) -> str:
        """Display label; Sekiro characters have no name."""
        cycle = self.ng_cycle
        return "NG" if cycle == 0 else f"NG+{cycle}"

    # --- Item layout ------------------------------------------------------- #

    def _item_blocks(self) -> tuple[int, int, int, int]:
        """(gaitem start, equipment start, held block, storage block)."""
        start, size = self.sections[SEC_ITEMS]
        equip = start + GAITEM_COUNT * _GAITEM_SIZE
        held = equip + _EQUIP_BLOCK
        storage = held + _INV_BLOCK + _QUICK_BLOCK
        if storage + _INV_BLOCK != start + size:
            raise LayoutError("Item section does not end with the storage block")
        return start, equip, held, storage

    def _read(self, off: int) -> int:
        return struct.unpack_from("<I", self.data, off)[0]

    def _write(self, off: int, value: int) -> None:
        struct.pack_into("<I", self.data, off, value & 0xFFFFFFFF)

    def _entries(self, block: int, in_storage: bool) -> list[InventoryEntry]:
        out = []
        base = block + _BLOCK_HEADER
        for pos in range(_COMMON_CAP + KEY_CAP):
            off = base + pos * _ENTRY_SIZE
            h, iid, qty, idx = struct.unpack_from("<IIII", self.data, off)
            is_key = pos >= _COMMON_CAP
            out.append(
                InventoryEntry(
                    h,
                    iid,
                    qty,
                    idx,
                    off,
                    pos - _COMMON_CAP if is_key else pos,
                    is_key,
                    in_storage,
                )
            )
        return out

    def held_items(self) -> list[InventoryEntry]:
        """Held common and key entries that hold an item."""
        return [e for e in self._entries(self._item_blocks()[2], False) if e.handle]

    def storage_items(self) -> list[InventoryEntry]:
        return [e for e in self._entries(self._item_blocks()[3], True) if e.handle]

    def entry_at(self, offset: int) -> InventoryEntry | None:
        return next(
            (e for e in self.held_items() + self.storage_items() if e.offset == offset),
            None,
        )

    def is_equipped(self, entry: InventoryEntry) -> bool:
        """True when an equip slot or a quick slot references the entry."""
        if entry.in_storage:
            return False
        _, equip, held, _ = self._item_blocks()
        low = entry.index & _INDEX_POS_MASK
        for k in range(_EQUIP_SLOTS):
            if self._read(equip + 4 * k) == low and (
                self._read(equip + _EQUIP_HANDLES_REL + 4 * k) == entry.handle
            ):
                return True
        quick = held + _INV_BLOCK
        pair = struct.pack("<II", entry.handle, low)
        return self.data.find(pair, quick + 4, quick + _QUICK_BLOCK) != -1

    # --- Gaitem table ------------------------------------------------------ #

    def _alloc_gaitem(self, item_id: int) -> int:
        """Fill a free gaitem entry for a weapon id; returns its handle.
        Positions continue after the highest one in use and wrap around."""
        if item_type(item_id) != TYPE_WEAPON:
            raise ValueError("Only weapon-type items get a gaitem entry")
        start = self._item_blocks()[0]
        handles = [self._read(start + k * _GAITEM_SIZE) for k in range(GAITEM_COUNT)]
        top = next((k + 1 for k in range(GAITEM_COUNT - 1, -1, -1) if handles[k]), 0)
        order = list(range(top, GAITEM_COUNT)) + list(range(top))
        pos = next((k for k in order if not handles[k]), None)
        if pos is None:
            raise ValueError("Gaitem table is full")
        handle = _HANDLE_WEAPON | pos
        body = struct.pack("<IIIII", handle, item_id, 0, 0, _GAITEM_ONE)
        off = start + pos * _GAITEM_SIZE
        self.data[off : off + _GAITEM_SIZE] = body.ljust(_GAITEM_SIZE, b"\0")
        return handle

    # --- Adding and editing ------------------------------------------------ #

    @staticmethod
    def _free_low(entries: list[InventoryEntry], position: int, hwm: int) -> int:
        """Index low bits for a new common entry: 0x100 + position, or past the
        high-water mark when another entry already uses that value."""
        low = _COMMON_INDEX_BASE + position
        used = {e.index & _INDEX_POS_MASK for e in entries[:_COMMON_CAP] if e.handle}
        return low if low not in used else max(hwm, *used) + 1

    def add_item(
        self,
        item_id: int,
        quantity: int = 1,
        *,
        sort_id: int = 0,
        key_item: bool = False,
        max_quantity: int = 1,
        to_storage: bool = False,
        register_replenish: bool = False,
    ) -> InventoryEntry:
        """
        Add an item the way the game stores a pickup.

        Goods merge into an existing stack of the same id, capped at
        max_quantity (a stack already above it keeps its quantity). Weapon
        ids get a gaitem entry. Key items go to the key list. A goods item
        with register_replenish is added to the auto-replenish registry.
        Raises ValueError when the item cannot be placed.
        """
        kind = item_type(item_id)
        if kind not in (TYPE_WEAPON, TYPE_GOODS):
            raise ValueError(f"Unsupported item id {item_id:#010x}")
        _, _, held, storage = self._item_blocks()
        block = storage if to_storage else held
        entries = self._entries(block, to_storage)
        quantity = max(1, min(quantity, max_quantity))
        section = entries[_COMMON_CAP:] if key_item else entries[:_COMMON_CAP]

        if kind == TYPE_GOODS:
            stack = next(
                (e for e in section if e.handle and e.item_id == item_id), None
            )
            if stack is not None:
                new_qty = max(
                    stack.quantity, min(stack.quantity + quantity, max_quantity)
                )
                self._write(stack.offset + 8, new_qty)
                stack.quantity = new_qty
                if register_replenish:
                    self.register_replenish(item_id)
                return stack
        free = next((e for e in section if not e.handle), None)
        if free is None:
            raise ValueError("No free inventory slot")

        if kind == TYPE_WEAPON:
            handle = self._alloc_gaitem(item_id)
            sort_key = sort_id * _WEAPON_SORT_SCALE
        else:
            handle = _HANDLE_GOODS | (item_id & 0x0FFFFFFF)
            sort_key = sort_id

        hwm = self._read(block)
        if key_item:
            low = free.position
            self._write(block + 8, self._read(block + 8) + 1)
        else:
            low = self._free_low(entries, free.position, hwm)
            self._write(block, max(hwm, low))
            self._write(block + 4, self._read(block + 4) + 1)
        index = ((sort_key & _SORT_KEY_MASK) << 12) | low
        struct.pack_into(
            "<IIII", self.data, free.offset, handle, item_id, quantity, index
        )
        if register_replenish:
            self.register_replenish(item_id)
        return InventoryEntry(
            handle,
            item_id,
            quantity,
            index,
            free.offset,
            free.position,
            key_item,
            to_storage,
        )

    def set_quantity(self, entry: InventoryEntry, quantity: int) -> None:
        quantity = max(1, quantity)
        self._write(entry.offset + 8, quantity)
        entry.quantity = quantity

    def remove_item(self, entry: InventoryEntry) -> None:
        """Clear an entry; equipped items are refused. A weapon's gaitem
        entry is left in place."""
        if self.is_equipped(entry):
            raise ValueError("Item is equipped; unequip it in game first")
        _, _, held, storage = self._item_blocks()
        block = storage if entry.in_storage else held
        struct.pack_into("<IIII", self.data, entry.offset, 0, _EMPTY_ID, 0, 0)
        count_off = block + (8 if entry.is_key else 4)
        self._write(count_off, max(0, self._read(count_off) - 1))

    def move_item(self, entry: InventoryEntry, max_quantity: int) -> InventoryEntry:
        """
        Move a common goods entry between the held inventory and storage.
        The stack merges into one of the same id at the destination, capped
        at max_quantity; without one it takes a free entry and keeps its
        sort key.
        """
        if entry.is_key or item_type(entry.item_id) != TYPE_GOODS:
            raise ValueError("Only common goods can be moved to or from storage")
        if self.is_equipped(entry):
            raise ValueError("Item is equipped; unequip it in game first")
        _, _, held, storage = self._item_blocks()
        dest = held if entry.in_storage else storage
        entries = self._entries(dest, not entry.in_storage)
        common = entries[:_COMMON_CAP]
        target = next(
            (e for e in common if e.handle and e.item_id == entry.item_id), None
        )
        if target is not None:
            moved = min(entry.quantity, max_quantity - target.quantity)
            if moved <= 0:
                raise ValueError("The destination stack is already full")
            self._write(target.offset + 8, target.quantity + moved)
            if moved < entry.quantity:
                self._write(entry.offset + 8, entry.quantity - moved)
            else:
                self.remove_item(entry)
            return self.entry_at(target.offset)
        if entry.quantity > max_quantity:
            raise ValueError(
                f"the destination holds at most {max_quantity}; "
                "lower the quantity first"
            )
        free = next((e for e in common if not e.handle), None)
        if free is None:
            raise ValueError("No free slot at the destination")
        hwm = self._read(dest)
        low = self._free_low(entries, free.position, hwm)
        index = (entry.index & ~_INDEX_POS_MASK & 0xFFFFFFFF) | low
        self.remove_item(entry)
        struct.pack_into(
            "<IIII",
            self.data,
            free.offset,
            entry.handle,
            entry.item_id,
            entry.quantity,
            index,
        )
        self._write(dest, max(hwm, low))
        self._write(dest + 4, self._read(dest + 4) + 1)
        return self.entry_at(free.offset)

    # --- Auto-replenish registry ------------------------------------------- #

    def replenish_ids(self) -> list[int]:
        start, size = self.sections[SEC_REPLENISH]
        count = min(self._read(start), (size - 4) // 8)
        return [self._read(start + 4 + 8 * k) for k in range(count)]

    def register_replenish(self, item_id: int) -> None:
        """Add a goods id to the auto-replenish registry if it is not there."""
        start, size = self.sections[SEC_REPLENISH]
        ids = self.replenish_ids()
        if item_id in ids:
            return
        if 4 + 8 * (len(ids) + 1) > size:
            raise ValueError("Auto-replenish registry is full")
        struct.pack_into("<II", self.data, start + 4 + 8 * len(ids), item_id, 1)
        self._write(start, len(ids) + 1)


class SlotSummaries:
    """The load-screen slot records in the global entry."""

    def __init__(self, entry: bytearray, count: int) -> None:
        self.entry = entry
        first = entry.find(_FACE_MAGIC)
        second = entry.find(_FACE_MAGIC, first + 1)
        if first < _SUMMARY_FACE_REL or second < 0:
            raise LayoutError("Slot summary table not found")
        self.base = first - _SUMMARY_FACE_REL
        self.stride = second - first
        for k in range(count):
            face = self.base + k * self.stride + _SUMMARY_FACE_REL
            if entry[face : face + 4] != _FACE_MAGIC:
                raise LayoutError(f"Slot summary {k} has no appearance block")
        if self.stride != len(SUMMARY_EMPTY):
            raise LayoutError(f"Unexpected slot summary size {self.stride:#x}")
        self.count = count

    def _span(self, index: int) -> tuple[int, int]:
        if not 0 <= index < self.count:
            raise IndexError(f"Summary {index} out of range")
        start = self.base + index * self.stride
        return start, start + self.stride

    def read(self, index: int) -> bytes:
        start, end = self._span(index)
        return bytes(self.entry[start:end])

    def write(self, index: int, record: bytes) -> None:
        if len(record) != self.stride:
            raise ValueError(
                f"Summary record must be {self.stride} bytes, got {len(record)}"
            )
        start, end = self._span(index)
        self.entry[start:end] = record

    def in_use(self, index: int) -> bool:
        self._span(index)
        return self.entry[self.base - _IN_USE_BEFORE_SUMMARIES + index] != 0

    def set_in_use(self, index: int, value: bool) -> None:
        self._span(index)
        self.entry[self.base - _IN_USE_BEFORE_SUMMARIES + index] = int(value)

    def active(self, index: int) -> bool:
        start, _ = self._span(index)
        return struct.unpack_from("<I", self.entry, start + SUMMARY_ACTIVE_REL)[0] != 0
