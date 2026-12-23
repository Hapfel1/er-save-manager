"""Whether the game can roll a set of relic effects, and on which relic types.

Uses the roll rules of the active mod (relic_rules). Rows are (effect,
curse) pairs in the order the user picked them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from er_save_manager.games.NR import relic_rules as rr

EMPTY = 0xFFFFFFFF

# relic_rules.check numbers rows in the game's stored order, not the order
# of the rows passed in
_ROW_SUFFIX = re.compile(r" in row \d+\.$")


@dataclass(frozen=True)
class Verdict:
    relics: tuple[int, ...]  # relic types that roll the rows, empty on a fail
    reasons: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return bool(self.relics)


def _rows(effects: list[int], curses: list[int], deep: bool) -> list[tuple[int, int]]:
    pairs = zip(
        (list(effects) + [EMPTY] * 3)[:3], (list(curses) + [EMPTY] * 3)[:3], strict=True
    )
    return [(e, c if deep else EMPTY) for e, c in pairs if e != EMPTY]


def _messages(issues: list[rr.Issue]) -> list[str]:
    return list(dict.fromkeys(_ROW_SUFFIX.sub(".", i.message) for i in issues))


def _relic_types(kind: str) -> list[int]:
    return [
        rid for rid, _label, _deep in rr.picker_relics() if rr.relic_kind(rid) == kind
    ]


def _rolls(relic_id: int, effect: int) -> bool:
    return effect in (rr.rollable_effects(relic_id) or ())


def _effect_reason(effect: int, deep: bool, size: int) -> str | None:
    """Why no relic type of this kind and size rolls effect, or None when one does."""
    from er_save_manager.games.NR.item_db import effect_name, relic_name

    kind = "deep" if deep else "random"
    if any(rr.slot_count(r) == size and _rolls(r, effect) for r in _relic_types(kind)):
        return None
    name = effect_name(effect)
    if any(_rolls(r, effect) for r in _relic_types("random" if deep else "deep")):
        return f"{name} rolls only on {'normal' if deep else 'deep'} relics."
    sizes = sorted({rr.slot_count(r) for r in _relic_types(kind) if _rolls(r, effect)})
    if sizes:
        counts = " or ".join(map(str, sizes))
        return f"{name} rolls only on relics with {counts} effects, not {size}."
    fixed = sorted(
        {relic_name(r) for r in _relic_types("fixed") if effect in rr.fixed_effects(r)}
    )
    if len(fixed) == 1:
        return f"{name} does not roll. Only the fixed relic {fixed[0]} has it."
    if fixed:
        return (
            f"{name} does not roll. Only the fixed relics "
            f"{', '.join(fixed[:-1])} and {fixed[-1]} have it."
        )
    return f"{name} does not roll on any relic."


def check_roll(
    effects: list[int],
    curses: list[int],
    deep: bool,
    relic_id: int | None = None,
) -> Verdict | None:
    """Verdict for the rows on relic_id, or on every random (deep=False) or
    deep relic type with as many effect slots as there are effects. None
    when no effect is set."""
    if relic_id is not None:
        from er_save_manager.games.NR.item_db import get_relic

        row = get_relic(relic_id)
        deep = bool(row and row["deep"])
    rows = _rows(effects, curses, deep)
    if not rows:
        return None
    eff = [e for e, _ in rows]
    cur = [c for _, c in rows]
    if relic_id is not None:
        issues = rr.check(relic_id, eff, cur)
        return (
            Verdict((), tuple(_messages(issues)))
            if issues
            else Verdict((relic_id,), ())
        )

    size = len(rows)
    types = [
        r
        for r in _relic_types("deep" if deep else "random")
        if rr.slot_count(r) == size
    ]
    found = {r: rr.check(r, eff, cur) for r in types}
    passing = tuple(r for r in types if not found[r])
    if passing:
        return Verdict(passing, ())
    if not types:
        return Verdict((), ("No relic holds that many effects.",))
    # Issues every relic type shares are about the rows themselves; pool
    # issues are explained per effect.
    shared = set.intersection(
        *({(i.code, i.message) for i in v} for v in found.values())
    )
    rules = _messages(
        [rr.Issue(code, msg) for code, msg in sorted(shared) if code != "pool"]
    )
    per_effect = [m for m in (_effect_reason(e, deep, size) for e in eff) if m]
    if rules or per_effect:
        return Verdict((), tuple(rules + per_effect))
    if shared:
        return Verdict(
            (), tuple(_messages([rr.Issue(c, m) for c, m in sorted(shared)]))
        )
    # Every effect rolls on some relic type, but no type holds them together
    from er_save_manager.games.NR.item_db import relic_name

    closest = min(types, key=lambda r: len(found[r]))
    return Verdict(
        (),
        (
            "No relic type holds these effects together. "
            f"Closest: {relic_name(closest)}.",
            *_messages(found[closest]),
        ),
    )
