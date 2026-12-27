"""
AC6 save container: BND4 with 11 AES-128-CBC entries, each holding a
chain of named sections.

Entry: 16-byte IV, then ciphertext. Plaintext, PKCS7 padded:

  u32 n       byte count of body + digest
  body        n - 16 bytes
  digest      MD5 of body

Section: 16-byte NUL-padded ASCII name, u32 data size, u32 version,
8 bytes (kept as read), then the data. Sizes are not aligned, so every
position comes from walking the chain. A "---- begin ----" marker opens
a group and "----  end  ----" closes it; a section whose data is such a
group (GameDataMan) is parsed into children.

Chain entries (0, 1, 9) start with the begin marker. Their body runs on
past the top-level end marker with bytes the game leaves from earlier
writes; those are kept as the trailer, and the body length stays fixed
when a section changes size.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

from er_save_manager import aes_cbc
from er_save_manager.games import bnd4
from er_save_manager.games.ac6_steamid import _AC6_KEY

IV_SIZE = 16
HEADER_SIZE = 32
_NAME_SIZE = 16
_BLOCK = 16
BEGIN = b"---- begin ----\0"
END = b"----  end  ----\0"


class ContainerError(ValueError):
    """The file or an entry is not in the AC6 save layout."""


@dataclass
class Section:
    name_raw: bytes
    version: int
    reserved: bytes
    data: bytearray | None = None
    children: list[Section] | None = None

    @property
    def name(self) -> str:
        return self.name_raw.split(b"\0", 1)[0].decode("ascii", "replace")

    @property
    def is_marker(self) -> bool:
        return self.name_raw in (BEGIN, END)

    def child(self, name: str) -> Section | None:
        for sec in self.children or ():
            if sec.name == name:
                return sec
        return None

    def to_bytes(self) -> bytes:
        payload = self.data if self.children is None else _chain_bytes(self.children)
        header = self.name_raw + struct.pack("<II", len(payload), self.version)
        return header + self.reserved + bytes(payload)


def _chain_bytes(sections: list[Section]) -> bytes:
    return b"".join(sec.to_bytes() for sec in sections)


def _read_section(buf: bytes, pos: int, end: int) -> tuple[Section, int]:
    if pos + HEADER_SIZE > end:
        raise ContainerError(f"section header past the end at {pos:#x}")
    name_raw = bytes(buf[pos : pos + _NAME_SIZE])
    size, version = struct.unpack_from("<II", buf, pos + _NAME_SIZE)
    reserved = bytes(buf[pos + 24 : pos + HEADER_SIZE])
    start = pos + HEADER_SIZE
    if start + size > end:
        raise ContainerError(f"section {name_raw!r} at {pos:#x} runs past its parent")
    sec = Section(name_raw, version, reserved)
    data = bytes(buf[start : start + size])
    if data[:_NAME_SIZE] == BEGIN:
        try:
            sec.children = _read_group(data, 0, len(data), whole=True)[0]
        except ContainerError:
            sec.children = None
    if sec.children is None:
        sec.data = bytearray(data)
    return sec, start + size


def _read_group(
    buf: bytes, pos: int, end: int, whole: bool
) -> tuple[list[Section], int]:
    """Sections from a begin marker through its end marker. whole: the group
    must fill buf[pos:end] exactly."""
    if bytes(buf[pos : pos + _NAME_SIZE]) != BEGIN:
        raise ContainerError(f"no begin marker at {pos:#x}")
    sections: list[Section] = []
    depth = 0
    while True:
        sec, pos = _read_section(buf, pos, end)
        sections.append(sec)
        if sec.name_raw == BEGIN:
            depth += 1
        elif sec.name_raw == END:
            depth -= 1
            if depth == 0:
                break
    if whole and pos != end:
        raise ContainerError("group does not fill its section")
    return sections, pos


@dataclass
class Entry:
    index: int
    iv: bytes
    body: bytearray
    sections: list[Section] | None = None
    trailer: bytes = b""
    dirty: bool = field(default=False, repr=False)

    def find(self, path: str) -> Section | None:
        """Section by slash path, e.g. "GameDataMan/MissionAchieve"."""
        level = self.sections or []
        found = None
        for part in path.split("/"):
            found = next((s for s in level if s.name == part), None)
            if found is None:
                return None
            level = found.children or []
        return found

    def build_body(self) -> bytes:
        if self.sections is None:
            return bytes(self.body)
        chain = _chain_bytes(self.sections)
        room = len(self.body) - len(chain)
        if room < 0:
            raise ContainerError(f"USER_DATA{self.index:03d} chain does not fit")
        return chain + self.trailer[:room] + bytes(max(0, room - len(self.trailer)))


def decrypt_entry(index: int, raw: bytes) -> Entry:
    if len(raw) < IV_SIZE + _BLOCK or (len(raw) - IV_SIZE) % _BLOCK:
        raise ContainerError(f"USER_DATA{index:03d} has a bad size")
    iv = bytes(raw[:IV_SIZE])
    plain = aes_cbc.decrypt(_AC6_KEY, iv, bytes(raw[IV_SIZE:]))
    pad = plain[-1]
    if not 1 <= pad <= _BLOCK or plain[-pad:] != bytes([pad]) * pad:
        raise ContainerError(f"USER_DATA{index:03d} does not decrypt")
    (n,) = struct.unpack_from("<I", plain, 0)
    if 4 + n != len(plain) - pad or n < 16:
        raise ContainerError(f"USER_DATA{index:03d} has a bad length field")
    body = plain[4 : 4 + n - 16]
    if hashlib.md5(body).digest() != plain[4 + n - 16 : 4 + n]:
        raise ContainerError(f"USER_DATA{index:03d} checksum does not match")
    entry = Entry(index, iv, bytearray(body))
    if body[:_NAME_SIZE] == BEGIN:
        entry.sections, pos = _read_group(body, 0, len(body), whole=False)
        entry.trailer = bytes(body[pos:])
    return entry


def encrypt_entry(entry: Entry) -> bytes:
    body = entry.build_body()
    plain = struct.pack("<I", len(body) + 16) + body + hashlib.md5(body).digest()
    pad = _BLOCK - len(plain) % _BLOCK
    plain += bytes([pad]) * pad
    return entry.iv + aes_cbc.encrypt(_AC6_KEY, entry.iv, plain)


class Container:
    """Decrypted entries of one save; to_bytes keeps the BND4 header and
    re-encrypts only entries marked dirty unless all=True."""

    ENTRY_COUNT = 11

    def __init__(self, raw: bytes) -> None:
        try:
            bnd4.read_entries(raw)
        except ValueError as exc:
            raise ContainerError(str(exc)) from exc
        self._spans = bnd4_spans(raw)
        if len(self._spans) != self.ENTRY_COUNT:
            raise ContainerError(f"{len(self._spans)} entries, an AC6 save has 11")
        self._raw = bytes(raw)
        self.entries = [
            decrypt_entry(i, raw[offset : offset + size])
            for i, (offset, size) in enumerate(self._spans)
        ]

    def to_bytes(self, all: bool = False) -> bytes:
        out = bytearray(self._raw)
        for entry, (offset, size) in zip(self.entries, self._spans, strict=True):
            if not (all or entry.dirty):
                continue
            data = encrypt_entry(entry)
            if len(data) != size:
                raise ContainerError(f"USER_DATA{entry.index:03d} changed size")
            out[offset : offset + size] = data
        return bytes(out)


def bnd4_spans(raw: bytes) -> list[tuple[int, int]]:
    """(file offset, size) of each BND4 entry, in record order."""
    (count,) = struct.unpack_from("<I", raw, 0x0C)
    (header_size,) = struct.unpack_from("<Q", raw, 0x10)
    (record_size,) = struct.unpack_from("<Q", raw, 0x20)
    spans = []
    for i in range(count):
        size, offset = struct.unpack_from("<QI", raw, header_size + i * record_size + 8)
        spans.append((offset, size))
    return spans
