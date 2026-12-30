"""
Quest steps the game does not keep.

Map events check each NPC's quest state on load and write another state once
its condition holds. A talk flag left over from later in the quest, or a boss
defeated since, makes the game leave an earlier state again right away.

quest_triggers.json, one per game:
"conditions": flag -> label, for flags only the conditions name.
"states": NPC -> [first flag of the NPC, first state, last state] ranges.
"transitions": NPC -> [state written, condition] in the order the events check
them. A condition is ["and", ...], ["or", ...], [flag, 0 or 1], or null for a
part no event flag shows (item held, player position).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

IsOn = Callable[[int], bool]


@dataclass
class MoveOn:
    """How the game leaves a quest state by itself."""

    # Flags that keep the state in place once cleared
    clear: list[int] = field(default_factory=list)
    # State the game moves to when clearing cannot prevent it, else None
    to: int | None = None
    # (flag, is on) conditions of that move, outside the NPC's own flags
    because: list[tuple[int, bool]] = field(default_factory=list)


@dataclass(frozen=True)
class Fix:
    """An edit that turns a condition of a move off."""

    # What it does, such as "Revive Vordt"
    text: str
    # Flags it clears
    flags: tuple[int, ...]
    boss: bool = False


def leaves(cond) -> Iterator[list[int]]:
    """[flag, value] parts of a condition."""
    if cond is None:
        return
    if isinstance(cond[0], str):
        for part in cond[1:]:
            yield from leaves(part)
    else:
        yield cond


def state_name(state: int, steps: list[dict]) -> str | None:
    """Description of the step that sets a state flag."""
    for step in steps:
        if any(f["id"] == state and f["value"] for f in step["flags"]):
            return _short(step["description"])
    return None


def _short(text: str) -> str:
    return text if len(text) <= 80 else text[:77] + "..."


class QuestMoves:
    def __init__(self, path: Path, is_clearable: Callable[[int], bool]):
        """is_clearable(flag): a talk or reward flag, as opposed to a boss, a
        bonfire or another NPC's state."""
        self.data = json.loads(path.read_text(encoding="utf-8"))
        self.is_clearable = is_clearable

    def label(self, flag: int, steps: dict[str, list[dict]]) -> str:
        """Name of a flag in a condition. steps: the game's quest table."""
        if label := self.data["conditions"].get(str(flag)):
            return label
        # Some steps set flags of many NPCs; the narrowest one describes flag.
        found = [
            (sum(f["value"] for f in step["flags"]), npc, step["description"])
            for npc, rows in steps.items()
            for step in rows
            if any(f["id"] == flag and f["value"] for f in step["flags"])
        ]
        if found:
            _, npc, text = min(found, key=lambda row: row[0])
            return f"{npc}: {_short(text)}"
        for npc, moves in self.data["transitions"].items():
            for state, cond in moves:
                step = state_name(state, steps.get(npc, []))
                if step and [flag, 1] in leaves(cond):
                    return f'{npc}: needed for "{step}"'
        return "Event flag"

    def first_states(self, npc: str, steps: list[dict]) -> dict[int, bool]:
        """State flags the game starts npc's quest with after a reset."""
        out = {}
        for _, lo, hi in self.data["states"].get(npc, []):
            on = (f["id"] for step in steps for f in step["flags"] if f["value"])
            first = next((f for f in on if lo <= f <= hi), None)
            if first is not None:
                out[first] = True
        return out

    def _check(self, cond, is_on: IsOn, can_clear: IsOn):
        """(result, flags) of a condition: True, False or None (depends on a
        part flags do not show), and the fewest flags to clear to make it
        false, empty when clearing cannot."""
        if cond is None:
            return None, []
        kind = cond[0]
        if not isinstance(kind, str):
            flag, value = cond
            met = is_on(flag) == bool(value)
            return met, [flag] if met and value and can_clear(flag) else []
        parts = [self._check(part, is_on, can_clear) for part in cond[1:]]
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

    def _reasons(self, cond, is_on: IsOn) -> list[tuple[int, bool]]:
        """Flag values that make a met condition true."""
        if cond is None:
            return []
        if not isinstance(cond[0], str):
            return [(cond[0], bool(cond[1]))]
        parts = cond[1:]
        if cond[0] == "or":
            parts = [next(p for p in parts if self._check(p, is_on, is_on)[0])]
        return [reason for p in parts for reason in self._reasons(p, is_on)]

    def _settle(self, npc: str, lo: int, hi: int, is_on: IsOn, can_clear: IsOn):
        """Run the transitions of the states lo..hi until nothing changes.
        Returns the states then on, the flags whose clearing prevents the
        first move and the reasons of all moves."""
        states = {f for f in range(lo, hi + 1) if is_on(f)}
        moves = [m for m in self.data["transitions"][npc] if lo <= m[0] <= hi]
        to_clear = None
        reasons = []

        def now(flag: int) -> bool:
            return flag in states if lo <= flag <= hi else is_on(flag)

        seen = []
        while states not in seen:
            seen.append(states)
            for target, cond in moves:
                if target in states:
                    continue
                result, flags = self._check(cond, now, can_clear)
                # An uncertain move counts only where clearing prevents it.
                if result or (result is None and to_clear is None and flags):
                    if to_clear is None:
                        to_clear = flags
                    if result:
                        reasons += self._reasons(cond, now)
                    states = {target}
        return states, to_clear, reasons

    def move_on(self, npc: str, states: dict[int, bool], is_on: IsOn) -> MoveOn:
        """What happens to npc's quest after writing states (flag -> on).
        is_on reports the flags with them written."""
        out = MoveOn()

        def now(flag: int) -> bool:
            return flag not in out.clear and is_on(flag)

        def can_clear(flag: int) -> bool:
            return self.is_clearable(flag) and not states.get(flag)

        for own, lo, hi in self.data["states"].get(npc, []):
            on = [f for f, value in states.items() if value and lo <= f <= hi]
            if not on:
                continue
            chosen = max(on)
            while True:
                end, to_clear, reasons = self._settle(npc, lo, hi, now, can_clear)
                if chosen in end:
                    break
                if to_clear:
                    out.clear += to_clear
                    continue
                # Reasons the save already holds, not the edit itself
                outside = [
                    r
                    for r in dict.fromkeys(reasons)
                    if not own <= r[0] <= hi and r[0] not in states
                ]
                because = [r for r in outside if r[1]]
                if not because and max(end) < chosen:
                    because = outside
                # Without any, moving on is the normal course of the quest.
                if because:
                    return MoveOn(to=max(end), because=because)
                break
        return out

    def fixes_for(
        self,
        npc: str,
        states: dict[int, bool],
        is_on: IsOn,
        fixes: dict[int, Fix],
    ) -> tuple[list[Fix], list[int]] | None:
        """(fixes, talk flags to clear) that keep the quest at states, None
        when they cannot. fixes: flag -> what turns it off."""

        def move_with(chosen: list[Fix]) -> MoveOn:
            off = {f for fix in chosen for f in fix.flags} - set(states)
            return self.move_on(npc, states, lambda f: f not in off and is_on(f))

        chosen: list[Fix] = []
        while (move := move_with(chosen)).to is not None:
            found = [fixes[f] for f, on in move.because if on and f in fixes]
            found = [fix for fix in found if fix not in chosen]
            if not found:
                return None
            # A condition can need several flags; one of them off is enough.
            chosen.append(min(found, key=lambda fix: fix.boss))
        for fix in list(chosen):
            rest = [other for other in chosen if other is not fix]
            if move_with(rest).to is None:
                chosen = rest
        return chosen, move_with(chosen).clear
