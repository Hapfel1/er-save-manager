"""
AC6 AC data (USER_DATA002-006) and emblem (USER_DATA007) record lists.

AC data entry: u32 0, u32 0, u32 next number, u32 record count, then the
records back to back. A record is a group: Category (u8: 1-4 AC data
page, 7 downloaded), DateTime, [CreatorID], Design, Thumbnail. Design is
an ASMC block: "ASMC", u32 version, u32 zlib size, u32 raw size, zlib of a
group with UgcID, DataName, AcName, Assemble, Coloring, UserImage, Decal,
Marking.

Emblem entry: u32 1 (0 before the first emblem), 12 zero bytes, then
record lists, each a u32 count and that many EMBC blocks: user emblems
(Category 1-4, one per page), then Category 11 emblems, then an empty
list. EMBC: "EMBC", u32 version, u32 zlib size, u32 raw size, zlib of a
group with Category, UgcID, [CreatorID], DateTime, Image. Only the user
list is edited; the lists after it move with it.

The rest of each entry body is zero.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .container import BEGIN, END, ContainerError, Entry, Section, _read_group

AC_DATA_ENTRIES = {1: 2, 2: 3, 3: 4, 4: 5}
DOWNLOADED_ENTRY = 6
EMBLEM_ENTRY = 7
CATEGORY_USER = 1

_DESIGN_PREFIX = struct.Struct("<IIII")
_EMBLEM_PREFIX = struct.Struct("<I12xI")
_BLOCK = struct.Struct("<4sIII")
_BLOCK_VERSION = 0x291222
ASMC = b"ASMC"
EMBC = b"EMBC"
AC_FILE_MAGIC = b"AC6DESIGN\0"
EMBLEM_FILE_MAGIC = b"AC6EMBLEM\0"


def _group_end(buf: bytes, pos: int) -> int:
    return _read_group(buf, pos, len(buf), whole=False)[1]


def _child(sections: list[Section], name: str) -> Section | None:
    return next((s for s in sections if s.name == name), None)


def _text(sec: Section | None) -> str:
    if sec is None or sec.data is None:
        return ""
    return bytes(sec.data).decode("utf-16-le", "replace").split("\0", 1)[0]


def unpack_block(block: bytes, magic: bytes) -> list[Section]:
    tag, _version, packed, size = _BLOCK.unpack_from(block)
    if tag != magic:
        raise ContainerError(f"expected {magic!r}, found {tag!r}")
    raw = zlib.decompress(block[_BLOCK.size : _BLOCK.size + packed])
    if len(raw) != size:
        raise ContainerError(f"{magic.decode()} size does not match")
    return _read_group(raw, 0, len(raw), whole=True)[0]


def pack_block(sections: list[Section], magic: bytes) -> bytes:
    raw = b"".join(s.to_bytes() for s in sections)
    packed = zlib.compress(raw)
    return _BLOCK.pack(magic, _BLOCK_VERSION, len(packed), len(raw)) + packed


@dataclass
class DesignRecord:
    raw: bytes

    def _sections(self) -> list[Section]:
        return _read_group(self.raw, 0, len(self.raw), whole=True)[0]

    @property
    def category(self) -> int:
        return self._sections_by_name()["Category"].data[0]

    def _sections_by_name(self) -> dict[str, Section]:
        return {s.name: s for s in self._sections() if not s.is_marker}

    def design(self) -> list[Section]:
        return unpack_block(bytes(self._sections_by_name()["Design"].data), ASMC)

    @property
    def data_name(self) -> str:
        return _text(_child(self.design(), "DataName"))

    @property
    def ac_name(self) -> str:
        return _text(_child(self.design(), "AcName"))

    def assemble(self) -> list[int]:
        sec = _child(self.design(), "Assemble")
        return list(struct.unpack(f"<{len(sec.data) // 4}I", sec.data))

    def with_category(self, category: int) -> DesignRecord:
        sections = self._sections()
        for sec in sections:
            if sec.name == "Category":
                sec.data = bytearray([category])
        return DesignRecord(b"".join(s.to_bytes() for s in sections))


def pack_datetime(when: datetime) -> bytes:
    """DateTime section: u64 FILETIME, then the same UTC time packed as
    year 12 bits, ms 10, month 4, weekday 3 (0 = Sunday), day 5, hour 5,
    minute 6, second 6 from the low bit up."""
    when = when.astimezone(UTC)
    epoch = datetime(1601, 1, 1, tzinfo=UTC)
    filetime = (when - epoch) // timedelta(microseconds=1) * 10
    weekday = (when.weekday() + 1) % 7
    packed = (
        when.year
        | (when.microsecond // 1000) << 12
        | when.month << 22
        | weekday << 26
        | when.day << 29
        | when.hour << 34
        | when.minute << 39
        | when.second << 45
    )
    return struct.pack("<QQ", filetime, packed)


def _plain_section(name: bytes, data: bytes = b"") -> Section:
    return Section(name.ljust(16, b"\0"), 0, bytes(8), bytearray(data))


@dataclass
class EmblemRecord:
    raw: bytes

    @classmethod
    def new(cls, image: bytes, category: int = 1) -> EmblemRecord:
        """User emblem as the game writes one: Category, empty UgcID,
        DateTime of now, Image."""
        sections = [
            _plain_section(BEGIN),
            _plain_section(b"Category", bytes([category])),
            _plain_section(b"UgcID", bytes(2)),
            _plain_section(b"DateTime", pack_datetime(datetime.now(UTC))),
            _plain_section(b"Image", image),
            _plain_section(END),
        ]
        return cls(pack_block(sections, EMBC))

    def sections(self) -> list[Section]:
        return unpack_block(self.raw, EMBC)

    @property
    def category(self) -> int:
        return _child(self.sections(), "Category").data[0]

    def image(self) -> bytes:
        return bytes(_child(self.sections(), "Image").data)

    def with_category(self, category: int) -> EmblemRecord:
        """Copy filed under user page category (1-4)."""
        sections = self.sections()
        _child(sections, "Category").data = bytearray([category])
        return EmblemRecord(pack_block(sections, EMBC))


class _RecordList:
    def __init__(self, entry: Entry) -> None:
        self.entry = entry

    def _parts(self) -> tuple[bytes, list[bytes]]:
        raise NotImplementedError

    def has_room(self, raw: bytes) -> bool:
        prefix, records = self._parts()
        used = len(prefix) + sum(map(len, records))
        return used + len(raw) <= len(self.entry.body)

    def _save(self) -> None:
        self._write(*self._parts())

    def _write(self, prefix: bytes, records: list[bytes]) -> None:
        body = prefix + b"".join(records)
        if len(body) > len(self.entry.body):
            raise ContainerError("no room left in this list")
        self.entry.body[:] = body + bytes(len(self.entry.body) - len(body))
        self.entry.dirty = True


class DesignList(_RecordList):
    def __init__(self, entry: Entry) -> None:
        super().__init__(entry)
        body = bytes(entry.body)
        self.zero_a, self.zero_b, self.next_number, count = _DESIGN_PREFIX.unpack_from(
            body
        )
        self.records: list[DesignRecord] = []
        pos = _DESIGN_PREFIX.size
        for _ in range(count):
            if body[pos : pos + len(BEGIN)] != BEGIN:
                raise ContainerError(f"design record {len(self.records)} not found")
            end = _group_end(body, pos)
            self.records.append(DesignRecord(body[pos:end]))
            pos = end

    def add(self, record: DesignRecord, category: int) -> None:
        self.records.append(record.with_category(category))
        self.next_number += 1
        self._save()

    def remove(self, index: int) -> None:
        del self.records[index]
        self._save()

    def _parts(self) -> tuple[bytes, list[bytes]]:
        prefix = _DESIGN_PREFIX.pack(
            self.zero_a, self.zero_b, self.next_number, len(self.records)
        )
        return prefix, [r.raw for r in self.records]


def _read_embc_list(body: bytes, pos: int) -> tuple[list[EmblemRecord], int]:
    (count,) = struct.unpack_from("<I", body, pos)
    pos += 4
    records = []
    for _ in range(count):
        tag, _v, packed, _size = _BLOCK.unpack_from(body, pos)
        if tag != EMBC:
            raise ContainerError(f"emblem record {len(records)} not found")
        end = pos + _BLOCK.size + packed
        records.append(EmblemRecord(body[pos:end]))
        pos = end
    return records, pos


class EmblemList(_RecordList):
    def __init__(self, entry: Entry) -> None:
        super().__init__(entry)
        body = bytes(entry.body)
        (self.head,) = struct.unpack_from("<I", body)
        self.records, pos = _read_embc_list(body, _EMBLEM_PREFIX.size - 4)
        end = pos
        if any(body[pos:]):
            _, end = _read_embc_list(body, pos)
            end += 4
        self.tail = body[pos:end]

    def add(self, record: EmblemRecord) -> None:
        """Append a user emblem. Refuses one over the game's shape limit,
        which makes the game fail to load the save."""
        from .emblem_image import MAX_SHAPES, parse, total_shapes

        if total_shapes(parse(record.image())) > MAX_SHAPES:
            raise ContainerError(f"emblem has more than {MAX_SHAPES} shapes")
        self.records.append(record)
        self._save()

    def remove(self, index: int) -> None:
        del self.records[index]
        self._save()

    def _parts(self) -> tuple[bytes, list[bytes]]:
        head = self.head or int(bool(self.records))
        prefix = _EMBLEM_PREFIX.pack(head, len(self.records))
        return prefix, [r.raw for r in self.records] + [self.tail]

    def _save(self) -> None:
        if self.records and not self.head:
            self.head = 1
        super()._save()


def export_design(record: DesignRecord) -> bytes:
    return AC_FILE_MAGIC + record.raw


def import_design(data: bytes) -> DesignRecord:
    if not data.startswith(AC_FILE_MAGIC):
        raise ContainerError("not an AC6 AC data file")
    record = DesignRecord(data[len(AC_FILE_MAGIC) :])
    record.design()
    return record


def export_emblem(record: EmblemRecord) -> bytes:
    return EMBLEM_FILE_MAGIC + record.raw


def import_emblem(data: bytes) -> EmblemRecord:
    if not data.startswith(EMBLEM_FILE_MAGIC):
        raise ContainerError("not an AC6 emblem file")
    record = EmblemRecord(data[len(EMBLEM_FILE_MAGIC) :])
    record.sections()
    return record
