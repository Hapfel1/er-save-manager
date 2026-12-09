"""
Nightreign event flags.

Each slot stores the game's event flag buffer as it is in memory: block_count
blocks of block_size (125) bytes, 1000 flags per block. A flag id splits
into group = id // 1000 and bit n = id % 1000; the game's group map gives the
block of a group, and bit n is byte n // 8 of the block, most significant bit
first. The group map is not stored in the save. nr_event_flags.json holds it
as the game builds it at run time (255 groups); groups outside it have no
known block and are not stored as far as the editor is concerned.

Named flags come from the regulation params: HeroParam (Nightfarer unlock),
NightBossMenuParam (expedition unlock, Nightlord defeated),
AntiqueStandParam (chalice unlock) and PersonalScenarioParam (Remembrance
objective and flashback flags, numbered per Nightfarer in param order).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_DATA = Path(__file__).parent / "data" / "nr_event_flags.json"
FLAGS_PER_BLOCK = 1000


@dataclass(frozen=True)
class FlagInfo:
    category: str
    name: str


@cache
def _data() -> dict:
    return json.loads(_DATA.read_text(encoding="utf-8"))


def block_size() -> int:
    return _data()["block_size"]


def buffer_size() -> int:
    """Bytes of the flag buffer in a slot."""
    return _data()["block_size"] * _data()["block_count"]


@cache
def _groups() -> dict[int, int]:
    return {int(group): block for group, block in _data()["groups"].items()}


def flag_stored(flag_id: int) -> bool:
    """True when the group of flag_id has a known block."""
    return flag_id >= 0 and flag_id // FLAGS_PER_BLOCK in _groups()


def flag_position(flag_id: int) -> tuple[int, int]:
    """(byte offset in the flag buffer, bit mask) of flag_id. Raises
    ValueError when its group has no known block."""
    block = _groups().get(flag_id // FLAGS_PER_BLOCK) if flag_id >= 0 else None
    if block is None:
        raise ValueError(f"Flag {flag_id} is not stored in the save")
    bit = flag_id % FLAGS_PER_BLOCK
    return block * block_size() + bit // 8, 0x80 >> (bit % 8)


@cache
def flag_infos() -> dict[int, FlagInfo]:
    """Flag id -> category and name, for the flags the game data names."""
    return {fid: FlagInfo(category, name) for fid, category, name in _data()["flags"]}
