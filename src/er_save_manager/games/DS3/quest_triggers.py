"""
Flags that move a DS3 quest on by themselves.

Map events check each NPC's quest state on load and write the next state once
its condition holds. A talk or reward flag left over from later in the quest
makes the game leave an earlier state again right away.

quest_triggers.json "transitions": NPC -> [state written, condition]. A
condition is ["and", ...], ["or", ...], [flag, 0 or 1], or null for a part no
event flag shows (item held, player position, NPC alive).
"names": labels of flags whose effect a quest step does not describe.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path

_DATA_FILE = Path(__file__).parent / "data" / "quest_triggers.json"
# Leading digit of talk (7AABxxxx) and one-time reward (5AABxxxx) flags. Other
# flags in a condition are bosses, bonfires or other NPCs' states.
_CLEARABLE = (5, 7)


@cache
def _data() -> dict:
    return json.loads(_DATA_FILE.read_text(encoding="utf-8"))


def _is_clearable(flag: int) -> bool:
    return flag // 10_000_000 in _CLEARABLE


def _leaves(cond) -> Iterator[list[int]]:
    if cond is None:
        return
    if isinstance(cond[0], str):
        for part in cond[1:]:
            yield from _leaves(part)
    else:
        yield cond


def trigger_flags() -> Iterator[tuple[int, str, int]]:
    """(flag, NPC, state it is needed for) of every clearable flag."""
    for npc, transitions in _data()["transitions"].items():
        for state, cond in transitions:
            for flag, value in _leaves(cond):
                if value and _is_clearable(flag):
                    yield flag, npc, state


def trigger_names() -> dict[int, tuple[str, str]]:
    """flag -> (NPC, label) of the flags with a label of their own."""
    return {int(f): (npc, label) for f, (npc, label) in _data()["names"].items()}


def _stoppers(cond, is_on: Callable[[int], bool]) -> tuple[bool | None, list[int]]:
    """(result, flags) of a condition: True, False or None (depends on a part
    flags do not show), and the fewest flags to clear to make it false, empty
    when clearing cannot."""
    if cond is None:
        return None, []
    kind = cond[0]
    if not isinstance(kind, str):
        flag, value = cond
        met = is_on(flag) == bool(value)
        return met, [flag] if met and value and _is_clearable(flag) else []
    parts = [_stoppers(part, is_on) for part in cond[1:]]
    if kind == "and":
        if any(result is False for result, _ in parts):
            return False, []
        options = [flags for _, flags in parts if flags]
        result = None if any(r is None for r, _ in parts) else True
        return result, min(options, key=len, default=[])
    live = [(result, flags) for result, flags in parts if result is not False]
    if not live:
        return False, []
    result = True if any(r for r, _ in live) else None
    if any(r and not flags for r, flags in live):
        return result, []
    return result, [f for _, flags in live for f in flags]


def flags_moving_on(npc: str, is_on: Callable[[int], bool]) -> list[int]:
    """Flags to clear so the game does not move npc on from the quest state
    is_on reports. Conditions met without such a flag (a defeated boss) are
    left out."""
    cleared: list[int] = []

    def now(flag: int) -> bool:
        return flag not in cleared and is_on(flag)

    pending = True
    while pending:
        pending = False
        for state, cond in _data()["transitions"].get(npc, []):
            if is_on(state):
                continue
            result, flags = _stoppers(cond, now)
            if result is not False and flags:
                cleared += flags
                pending = True
    return cleared
