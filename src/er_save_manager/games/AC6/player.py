"""
AC6 PlayerGameData: item instance table followed by a section chain.

Instance table: 4096 slots, no header. An empty slot is 8 bytes of 0xFF,
a used one 16 bytes: u32 handle, u32 item id, u32 (100 on purchase, 0 on
some others), u32 0. The handle
is a category prefix (0x08 weapon, 0x18 frame part) over the slot index.
The game fills slots as one block and gives a new part the slot after
the highest used one; sold parts keep their instance.

Inner chain: PlayerBasicInfo, EquipData, PlayerEmblem, PlayerDesign,
OsReinforce, NamePlate. Field positions below are inside those sections,
which the chain walk locates.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .container import BEGIN, ContainerError, Section, _chain_bytes, _read_group

TABLE_SLOTS = 4096
_EMPTY_SLOT = b"\xff" * 8
_NEW_INSTANCE_TAIL = (100, 0)

HANDLE_WEAPON = 0x08000000
HANDLE_FRAME = 0x18000000
_HANDLE_PREFIX = {0x0: HANDLE_WEAPON, 0x1: HANDLE_FRAME}

# PlayerBasicInfo
_BASIC_SIZE = 0x150
_COAM = 0x6C
_PILOT_NAME = 0x80
_PILOT_NAME_CHARS = 16

# EquipData: u32 count, 1984 inventory rows, 64 reserved rows, then u32 0,
# u32 count + 63, u32 next acquisition index.
_EQUIP_SIZE = 0x8B08
_INV_COUNT = 0x28C
_INV_ROWS = 0x290
_INV_ROW_COUNT = 1984
_INV_ROW = 16
_INV_EMPTY = b"\xff" * 8 + bytes(8)
_INV_COUNT2 = 0x8294
_INV_NEXT_INDEX = 0x8298

OS_LEVELS = 20


def item_category(item_id: int) -> int:
    """High nibble of an item id: 0 weapon, 1 frame, 4 goods, 5 generator,
    6 booster, 7 FCS."""
    return (item_id >> 28) & 0xF


@dataclass
class InventoryRow:
    row: int
    handle: int
    item_id: int
    quantity: int
    index: int


class PlayerData:
    def __init__(self, data: bytes) -> None:
        begin = data.find(BEGIN)
        if begin < 0:
            raise ContainerError("PlayerGameData has no section chain")
        self.slots: list[tuple[int, int, int, int] | None] = []
        pos = 0
        while pos < begin:
            head = data[pos : pos + 8]
            if head == _EMPTY_SLOT:
                self.slots.append(None)
                pos += 8
                continue
            self.slots.append(struct.unpack_from("<IIII", data, pos))
            pos += 16
        if pos != begin or len(self.slots) != TABLE_SLOTS:
            raise ContainerError("instance table does not end at the chain")
        self.sections, end = _read_group(data, begin, len(data), whole=False)
        if end != len(data):
            raise ContainerError("PlayerGameData has bytes after its chain")
        self.basic = self._section("PlayerBasicInfo", _BASIC_SIZE)
        self.equip = self._section("EquipData", _EQUIP_SIZE)
        self.os_reinforce = self._section("OsReinforce", OS_LEVELS * 4)

    def _section(self, name: str, size: int) -> bytearray:
        for sec in self.sections:
            if sec.name == name:
                if len(sec.data) != size:
                    raise ContainerError(f"{name} is {len(sec.data):#x} bytes")
                return sec.data
        raise ContainerError(f"PlayerGameData has no {name}")

    def section(self, name: str) -> Section | None:
        return next((s for s in self.sections if s.name == name), None)

    def to_bytes(self) -> bytes:
        out = bytearray()
        for slot in self.slots:
            if slot is None:
                out += _EMPTY_SLOT
            else:
                out += struct.pack("<IIII", *slot)
        return bytes(out) + _chain_bytes(self.sections)

    # PlayerBasicInfo

    @property
    def coam(self) -> int:
        return struct.unpack_from("<I", self.basic, _COAM)[0]

    @coam.setter
    def coam(self, value: int) -> None:
        struct.pack_into("<I", self.basic, _COAM, value)

    @property
    def pilot_name(self) -> str:
        raw = bytes(self.basic[_PILOT_NAME : _PILOT_NAME + _PILOT_NAME_CHARS * 2])
        return raw.decode("utf-16-le", "replace").split("\0", 1)[0]

    # OsReinforce

    def os_levels(self) -> list[int]:
        return list(struct.unpack(f"<{OS_LEVELS}I", self.os_reinforce))

    def set_os_level(self, index: int, level: int) -> None:
        struct.pack_into("<I", self.os_reinforce, index * 4, level)

    # Inventory

    def inventory(self) -> list[InventoryRow]:
        rows = []
        for i in range(_INV_ROW_COUNT):
            off = _INV_ROWS + i * _INV_ROW
            if self.equip[off : off + _INV_ROW] == _INV_EMPTY:
                continue
            rows.append(InventoryRow(i, *struct.unpack_from("<IIII", self.equip, off)))
        return rows

    def _counts(self) -> tuple[int, int, int]:
        (count,) = struct.unpack_from("<I", self.equip, _INV_COUNT)
        count2, next_index = struct.unpack_from("<II", self.equip, _INV_COUNT2)
        return count, count2, next_index

    def add_item(self, item_id: int, quantity: int = 1) -> InventoryRow:
        """Add one inventory row the way a shop purchase does: weapons and
        frame parts get a new instance, other items use the id as handle.
        Goods stack onto an existing row."""
        category = item_category(item_id)
        if category == 0x4:
            for row in self.inventory():
                if row.item_id == item_id:
                    row.quantity += quantity
                    struct.pack_into(
                        "<I",
                        self.equip,
                        _INV_ROWS + row.row * _INV_ROW + 8,
                        row.quantity,
                    )
                    return row
        count, count2, next_index = self._counts()
        free = next(
            (
                i
                for i in range(_INV_ROW_COUNT)
                if self.equip[_INV_ROWS + i * _INV_ROW : _INV_ROWS + (i + 1) * _INV_ROW]
                == _INV_EMPTY
            ),
            None,
        )
        if free is None:
            raise ContainerError("inventory is full")
        prefix = _HANDLE_PREFIX.get(category)
        if prefix is None:
            handle = item_id
        else:
            used = [i for i, s in enumerate(self.slots) if s is not None]
            slot = (used[-1] + 1) if used else 0
            if slot >= TABLE_SLOTS:
                raise ContainerError("instance table is full")
            handle = prefix | slot
            self.slots[slot] = (handle, item_id, *_NEW_INSTANCE_TAIL)
        row = InventoryRow(free, handle, item_id, quantity, next_index)
        struct.pack_into(
            "<IIII",
            self.equip,
            _INV_ROWS + free * _INV_ROW,
            handle,
            item_id,
            quantity,
            next_index,
        )
        struct.pack_into("<I", self.equip, _INV_COUNT, count + 1)
        struct.pack_into("<II", self.equip, _INV_COUNT2, count2 + 1, next_index + 1)
        return row
