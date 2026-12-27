"""
DS2 doors, fog gates, other named event flags and area names from
data/world_flags.json, and the door open/close writes.

A door is open when its event flag is set and its map object holds the open
state; the game needs both. The open state is 30 for key and one-way doors
and 20 for bridges, golem gates and lever doors, as listed per door.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from er_save_manager.games.DS2.boss_database import BOSS_NAMES
from er_save_manager.games.DS2.regulation_vanilla import BOSS_FIGHTS
from er_save_manager.games.DS2.save import DOOR_CLOSED_STATE, EventFlags, WorldObjects

_DATA_FILE = Path(__file__).parent / "data" / "world_flags.json"

# A boss fog gate passes on the fight's killedEventId or the map flag after
# it, both set by the kill.
_BOSS_BY_KILLED_FLAG = {
    killed + step: BOSS_NAMES[row]
    for row, killed, *_ in BOSS_FIGHTS
    if row in BOSS_NAMES
    for step in (1, 0)
}


@dataclass(frozen=True)
class Door:
    map_id: int
    flag: int
    object_id: int
    open_state: int
    label: str
    near: str | None
    event: str | None = None
    """Flags page label when "<label> opened" does not fit the object."""


@dataclass(frozen=True)
class FogGate:
    map_id: int
    flag: int
    object_id: int
    boss: bool
    near: str | None

    @property
    def label(self) -> str:
        if not self.boss:
            return "Fog gate passed"
        boss = _BOSS_BY_KILLED_FLAG.get(self.flag)
        return f"Boss fog gate ({boss})" if boss else "Boss fog gate passed"


@dataclass(frozen=True)
class NamedFlag:
    """An event flag listed by itself. map_id is the area of a global flag
    whose scripts all belong to one map, None for other globals and for map
    flags (their map comes from the id)."""

    flag: int
    map_id: int | None
    kind: str
    label: str


@dataclass(frozen=True)
class FlagInfo:
    kind: str
    label: str
    map_id: int | None


INTERNAL_KIND = "Internal"


class DoorStatus(Enum):
    """The values double as display labels."""

    OPEN = "Open"
    CLOSED = "Closed"
    PARTLY_OPEN = "Partly open"
    MISSING = "Not in this save"


def _load() -> tuple[
    dict[int, str], tuple[Door, ...], tuple[FogGate, ...], tuple[NamedFlag, ...]
]:
    data = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
    areas = {int(k): v for k, v in data["areas"].items()}
    doors = tuple(
        Door(
            d["map"],
            d["flag"],
            d["object"],
            d["open"],
            d["label"],
            d["near"],
            d.get("event"),
        )
        for d in data["doors"]
    )
    fog = tuple(
        FogGate(f["map"], f["flag"], f["object"], f["boss"], f["near"])
        for f in data["fog_gates"]
    )
    named = tuple(
        NamedFlag(f["flag"], f["map"], f["kind"], f["label"]) for f in data["flags"]
    )
    return areas, doors, fog, named


AREAS, DOORS, FOG_GATES, NAMED_FLAGS = _load()


def area_name(map_id: int) -> str:
    return AREAS.get(map_id, f"m{map_id >> 24:02d}_{map_id >> 16 & 0xFF:02d}")


def flag_map(flag_id: int) -> int | None:
    """Map id of a map event flag (A BB LLLLLL), None for a global flag."""
    if flag_id < 100_000_000:
        return None
    return (flag_id // 100_000_000 * 10) << 24 | (flag_id // 1_000_000 % 100) << 16


def flag_infos() -> dict[int, FlagInfo]:
    """Flag id -> kind, label and area for every door, fog gate and named flag."""
    infos = {}
    for gate in FOG_GATES:
        near = f" near {gate.near}" if gate.near else ""
        infos.setdefault(
            gate.flag, FlagInfo("Fog gate", f"{gate.label}{near}", flag_map(gate.flag))
        )
    for door in DOORS:
        near = f" near {door.near}" if door.near else ""
        event = door.event or f"{door.label} opened"
        infos[door.flag] = FlagInfo("Door", f"{event}{near}", flag_map(door.flag))
    for named in NAMED_FLAGS:
        map_id = named.map_id if named.map_id is not None else flag_map(named.flag)
        infos.setdefault(named.flag, FlagInfo(named.kind, named.label, map_id))
    return infos


def door_status(door: Door, flags: EventFlags, objects: WorldObjects) -> DoorStatus:
    state = objects.object_state(door.object_id)
    if state is None or not flags.is_stored(door.flag):
        return DoorStatus.MISSING
    flag = flags.get_flag(door.flag)
    if flag and state == door.open_state:
        return DoorStatus.OPEN
    if not flag and state == DOOR_CLOSED_STATE:
        return DoorStatus.CLOSED
    return DoorStatus.PARTLY_OPEN


def set_doors(
    doors: list[Door], opened: bool, flags: EventFlags, objects: WorldObjects
) -> int:
    """Open or close doors (flag and object state). Returns how many changed."""
    changed = 0
    for door in doors:
        target = DoorStatus.OPEN if opened else DoorStatus.CLOSED
        status = door_status(door, flags, objects)
        if status in (DoorStatus.MISSING, target):
            continue
        flags.set_flag(door.flag, opened)
        objects.set_object_state(
            door.object_id, door.open_state if opened else DOOR_CLOSED_STATE
        )
        changed += 1
    return changed
