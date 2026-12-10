"""
Sekiro BND4 container parser.

File layout:
  [0x0000:0x0004]  Magic "BND4"
  [0x000C:0x0010]  Entry count u32 LE (12)
  [0x0040:0x0040+N*32]  Entry table, 32 bytes per entry

Entry table row (32 bytes at ENTRIES_START + index * ENTRY_STRIDE):
  +0x08  u32  Entry size in file (MD5 + data)
  +0x10  u32  Absolute data offset in file
  +0x14  u32  Name string offset in file (UTF-16LE "USER_DATA0NN")

Entries are not encrypted:
  [0x00:0x10]  MD5 of the data that follows
  [0x10:end]   Data
Entries 0-9 are the character slots (0x100000 bytes of data), entry 10 holds
the settings and the load-screen slot summaries, entry 11 is not used by the
editor and is written back unchanged.
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from er_save_manager.own_writes import record_write

_BND4_MAGIC = b"BND4"
_ENTRY_COUNT_OFFSET = 0x0C
_ENTRIES_START = 0x40
_ENTRY_STRIDE = 32
_ENTRY_SIZE_FIELD = 0x08
_ENTRY_OFFSET_FIELD = 0x10
_MD5_SIZE = 16

CHARACTER_SLOTS = 10
GLOBAL_ENTRY = 10
_ENTRIES_USED = 11


class SekiroParser:
    """BND4 container of a Sekiro save; entries are plain data behind an MD5."""

    CHARACTER_SLOTS = CHARACTER_SLOTS

    def __init__(self, raw: bytearray, entries: list[tuple[int, int]]) -> None:
        self._raw = raw
        # (data offset, data size) per entry, MD5 excluded
        self._spans = entries
        self._data = [bytearray(raw[off : off + size]) for off, size in entries]

    @classmethod
    def from_file(cls, path: str | Path) -> SekiroParser:
        return cls.from_bytes(Path(path).read_bytes())

    @classmethod
    def from_bytes(cls, raw: bytes) -> SekiroParser:
        raw = bytearray(raw)
        if raw[:4] != _BND4_MAGIC:
            raise ValueError("Not a BND4 file")
        count = struct.unpack_from("<I", raw, _ENTRY_COUNT_OFFSET)[0]
        if count < _ENTRIES_USED:
            raise ValueError(
                f"Expected at least {_ENTRIES_USED} entries, found {count}"
            )
        spans = []
        for i in range(_ENTRIES_USED):
            row = _ENTRIES_START + i * _ENTRY_STRIDE
            size = struct.unpack_from("<I", raw, row + _ENTRY_SIZE_FIELD)[0]
            offset = struct.unpack_from("<I", raw, row + _ENTRY_OFFSET_FIELD)[0]
            if size <= _MD5_SIZE or offset + size > len(raw):
                raise ValueError(f"Entry {i} lies outside the file")
            spans.append((offset + _MD5_SIZE, size - _MD5_SIZE))
        return cls(raw, spans)

    def get_entry(self, index: int) -> bytearray:
        return self._data[index]

    def set_entry(self, index: int, data: bytearray) -> None:
        if len(data) != self._spans[index][1]:
            raise ValueError(
                f"Entry {index} must be {self._spans[index][1]} bytes, got {len(data)}"
            )
        self._data[index] = data

    def entry_size(self, index: int) -> int:
        return self._spans[index][1]

    def checksum_ok(self, index: int) -> bool:
        """True when the stored MD5 matches the entry data in the file."""
        off, size = self._spans[index]
        stored = bytes(self._raw[off - _MD5_SIZE : off])
        return stored == hashlib.md5(self._raw[off : off + size]).digest()

    def to_bytes(self) -> bytes:
        out = bytearray(self._raw)
        for (off, size), data in zip(self._spans, self._data, strict=True):
            out[off : off + size] = data
            out[off - _MD5_SIZE : off] = hashlib.md5(data).digest()
        return bytes(out)

    def save_to_file(self, path: str | Path) -> None:
        """Write every entry with a fresh MD5 (atomic replace)."""
        target = Path(path)
        tmp_path = target.with_suffix(target.suffix + ".tmp")
        tmp_path.write_bytes(self.to_bytes())
        tmp_path.replace(target)
        record_write(target)
