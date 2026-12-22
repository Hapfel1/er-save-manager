"""
Relic roll rules from the game's params (relic_rules.json).

EquipParamAntique names one AttachEffectTableParam table per effect slot;
a table lists the effects that slot can roll. Rules for a relic the game
can roll:

  Normal relics: one effect per slot table, each effect assignable to a
  different slot whose table holds it, no curses. A fixed relic (boss and
  event relics) has single-effect tables, so its effects never change.
  Deep relics: one effect per slot from the deep pools. An effect from the
  "needs curse" pool carries a curse from the curse pool in the same row;
  any other effect carries none. No curse appears twice. Mod deep
  relics name their own slot tables (subsets of the deep pools); their
  effects must also be assignable one-to-one to those slots. A fixed deep
  relic (mod data) carries the single curse of each slot's curse table.
  Under a mod's rules a fixed relic whose rows match the fixed ones only by
  effect and curse name gets a "fixed" issue that is not hard: older mod
  versions (the Daybreak beta) gave it effects of the same name under
  other ids, some with other values, so it is marked but never removed.
  All relics: no effect twice, and no two effects that share a
  compatibilityId (AttachEffectParam). Hero-specific effects all share one,
  so a relic holds at most one of them.

The game stores effects sorted by (overrideEffectId, effectId); canonical()
gives that order, with each deep curse kept in its effect's row.

Pool contents change between game versions. A mod's rules replace the
vanilla file while its saves are loaded (mod_data).
"""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from pathlib import Path

_DATA_FILE = Path(__file__).parent / "data" / "relic_rules.json"
_EMPTY = 0xFFFFFFFF
_rules: dict[str | None, dict] = {}

# Issue codes a relic from an older game version can trigger.
VERSION_SENSITIVE = frozenset({"pool", "pairing", "fixed"})
# Effect combinations no game or mod version rolls. Unknown effects and the
# version-sensitive codes depend on game data that changes between releases.
HARD_ISSUES = frozenset({"compat", "duplicate", "count", "curse", "unobtainable"})


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    # Effect and curse ids the issue is about; empty for the relic as a whole
    effects: tuple[int, ...] = ()


def _load() -> dict:
    from er_save_manager.games.NR import mod_data

    mod = mod_data.active()
    if mod not in _rules:
        overlay = mod_data.data(mod)
        _rules[mod] = (
            overlay["rules"]
            if overlay is not None
            else json.loads(_DATA_FILE.read_text(encoding="utf-8"))
        )
    return _rules[mod]


def _pool(table_id: int) -> frozenset[int] | None:
    """Rollable effects of a table, or None when the table does not exist."""
    data = _load()
    index = data["tables"].get(str(table_id))
    if index is None:
        return None
    return frozenset(data["pools"][index])


def _slot_tables(real_item_id: int) -> list[int] | None:
    return _load()["relics"].get(str(real_item_id))


def _curse_tables(real_item_id: int) -> list[int]:
    """Curse table per slot (-1 = none); empty when the data has none."""
    return _load().get("curse_tables", {}).get(str(real_item_id), [])


def _deep_tables() -> set[int]:
    deep = _load()["deep_pools"]
    return {deep["needs_curse"], *deep["other"]}


def _mod_deep_pools(real_item_id: int) -> list[frozenset[int]] | None:
    """Slot pools of a deep relic that names tables other than the vanilla
    deep pools, else None."""
    tables = _slot_tables(real_item_id) or []
    if set(tables) <= _deep_tables():
        return None
    return [_pool(t) for t in tables]


def _is_deep(real_item_id: int) -> bool:
    from er_save_manager.games.NR.item_db import get_relic

    row = get_relic(real_item_id)
    return bool(row and row["deep"])


def relic_kind(real_item_id: int) -> str:
    """Relic category: unknown, unobtainable, deep, fixed or random.

    Unobtainable relics name a slot table that does not exist (placeholder
    rows such as the 20000 and 30000 scene relics).
    """
    tables = _slot_tables(real_item_id)
    if tables is None:
        return "unknown"
    pools = [_pool(t) for t in tables]
    if any(p is None for p in pools):
        return "unobtainable"
    if all(len(p) == 1 for p in pools) and not set(tables) & _deep_tables():
        return "fixed"
    if _is_deep(real_item_id):
        return "deep"
    return "random"


def slot_count(real_item_id: int) -> int:
    return len(_slot_tables(real_item_id) or [])


def fixed_rows(real_item_id: int) -> tuple[list[int], list[int]]:
    """(effects, curses) of a fixed relic in canonical order, else two
    empty lists. Curses come from single-curse tables (fixed deep relics)."""
    if relic_kind(real_item_id) != "fixed":
        return [], []
    effects = [next(iter(_pool(t))) for t in _slot_tables(real_item_id)]
    curses = []
    for t in _curse_tables(real_item_id)[: len(effects)]:
        pool = _pool(t) if t != -1 else None
        curses.append(next(iter(pool)) if pool and len(pool) == 1 else _EMPTY)
    return canonical(effects, curses)


def fixed_effects(real_item_id: int) -> list[int]:
    """Effects of a fixed relic in canonical order, else an empty list."""
    return [e for e in fixed_rows(real_item_id)[0] if e != _EMPTY]


def _deep_pools() -> tuple[frozenset[int], frozenset[int], frozenset[int]]:
    """(needs-curse effects, other deep effects, curses)."""
    deep = _load()["deep_pools"]
    other = frozenset().union(*(_pool(t) or frozenset() for t in deep["other"]))
    return _pool(deep["needs_curse"]), other, _pool(deep["curses"])


def rollable_effects(real_item_id: int) -> frozenset[int] | None:
    """Every effect the relic type can roll, or None when unknown."""
    kind = relic_kind(real_item_id)
    if kind == "deep":
        needs_curse, other, _ = _deep_pools()
        slots = _mod_deep_pools(real_item_id)
        if slots is not None:
            return (needs_curse | other) & frozenset().union(*slots)
        return needs_curse | other
    if kind in ("fixed", "random"):
        return frozenset().union(*(_pool(t) for t in _slot_tables(real_item_id)))
    return None


def curse_pool() -> frozenset[int]:
    return _deep_pools()[2]


def _effect_info(effect_id: int) -> list[int] | None:
    """[compatibilityId, overrideEffectId], or None for an unknown effect."""
    return _load()["effects"].get(str(effect_id))


def same_effects(effect_id: int) -> tuple[int, ...]:
    """Ids the game treats as this one effect (same name, same rows, same
    roll weights), effect_id included; a mod can give one effect several ids."""
    for group in _load().get("same_effects", []):
        if effect_id in group:
            return tuple(group)
    return (effect_id,)


def canonical(effects: list[int], curses: list[int]) -> tuple[list[int], list[int]]:
    """Effects in the game's stored order, curses moved with their rows,
    empty rows last. Both lists come back with 3 entries."""
    effects = (list(effects) + [_EMPTY] * 3)[:3]
    curses = (list(curses) + [_EMPTY] * 3)[:3]
    rows = list(zip(effects, curses, strict=True))

    def key(row: tuple[int, int]) -> tuple:
        effect = row[0]
        if effect == _EMPTY:
            return (2, 0, 0)
        info = _effect_info(effect)
        if info is None:
            return (1, 0, 0)
        return (0, info[1], effect)

    rows.sort(key=key)
    return [r[0] for r in rows], [r[1] for r in rows]


def conflicts(effect_id: int, others: list[int]) -> bool:
    """Whether effect_id cannot share a relic with any of others: the same
    effect, or the same compatibilityId."""
    info = _effect_info(effect_id)
    group = info[0] if info else -1
    for other in others:
        if other == _EMPTY:
            continue
        if other == effect_id:
            return True
        other_info = _effect_info(other)
        if group != -1 and other_info and other_info[0] == group:
            return True
    return False


def picker_relics() -> list[tuple[int, str, bool]]:
    """(relic id, label, deep) per relic type a player can get, sorted by
    label.

    Random and deep relics of one name share their rules, so each name is
    listed once (lowest id). Relics on the pre-1.03 tables only, relics
    without effect slots (Murk, Sovereign Sigil, Scenic Flatstone), the
    "Antique" rows 1-6 (placeholders whose tables hold effects no other
    relic uses) and unobtainable placeholders are left out. A fixed relic whose name other
    entries share gets its effects in the label.
    """
    from er_save_manager.games.NR.item_db import all_relics, effect_name

    legacy = set(_load()["legacy_tables"])
    groups: dict[tuple, int] = {}
    for rid_str, row in all_relics().items():
        rid = int(rid_str)
        kind = relic_kind(rid)
        tables = _slot_tables(rid) or []
        if kind in ("unknown", "unobtainable") or not tables:
            continue
        if row["name"] == "Antique":
            continue
        if kind == "random" and set(tables) <= legacy:
            continue
        key = (row["name"], kind, tuple(fixed_effects(rid)) if kind == "fixed" else ())
        groups[key] = min(groups.get(key, rid), rid)

    per_name: dict[str, int] = {}
    for name, _kind, _fixed in groups:
        per_name[name] = per_name.get(name, 0) + 1
    out = []
    for (name, kind, fixed), rid in groups.items():
        label = name
        if kind == "fixed" and per_name[name] > 1:
            label = f"{name} ({', '.join(effect_name(e) for e in fixed)})"
        out.append((rid, label, kind == "deep"))
    return sorted(out, key=lambda x: x[1])


def needs_curse(effect_id: int) -> bool:
    """Whether a deep relic effect always comes with a curse."""
    return effect_id in _deep_pools()[0]


def can_add(real_item_id: int, effect_id: int, others: list[int]) -> bool:
    """Whether effect_id fits next to the effects in the other rows: no
    conflict, and the relic's slot tables can still hold all of them."""
    if conflicts(effect_id, others):
        return False
    kind = relic_kind(real_item_id)
    filled = [e for e in others if e != _EMPTY]
    if kind == "deep":
        if effect_id not in rollable_effects(real_item_id):
            return False
        pools = _mod_deep_pools(real_item_id)
        if pools is None or len(filled) >= len(pools) or not _assignable(filled, pools):
            return True
        return _assignable([*filled, effect_id], pools)
    if kind == "fixed":
        return effect_id in fixed_effects(real_item_id)
    if kind == "random":
        pools = [_pool(t) for t in _slot_tables(real_item_id)]
        if effect_id not in frozenset().union(*pools):
            return False
        if len(filled) >= len(pools) or not _assignable(filled, pools):
            # Other rows already break the slot rules; check() reports it.
            return True
        return _assignable([*filled, effect_id], pools)
    return True


def _assignable(effects: list[int], pools: list[frozenset[int]]) -> bool:
    return any(
        all(e in p for e, p in zip(effects, perm, strict=True))
        for perm in itertools.permutations(pools, len(effects))
    )


def _matches_fixed(real_item_id: int, effects: list[int], curses: list[int]) -> bool:
    """Whether the (effect, curse) rows of a fixed relic are its fixed rows;
    under a mod's rules, rows with the same names also count."""
    from er_save_manager.games.NR import mod_data
    from er_save_manager.games.NR.item_db import _display_name, get_effect

    effects, curses = canonical(effects, curses)
    fixed = fixed_rows(real_item_id)
    rows = sorted(zip(effects, curses, strict=True))
    if rows == sorted(zip(*fixed, strict=True)):
        return True
    if mod_data.active() is None:
        return False

    def name(e: int) -> str:
        """Display name; the id for an effect without one, which then only
        matches itself."""
        if e == _EMPTY:
            return ""
        row = get_effect(e)
        return _display_name(row["name"]) if row and row["name"] else str(e)

    have = [(name(e), name(c)) for e, c in rows]
    want = [(name(e), name(c)) for e, c in zip(*fixed, strict=True)]
    return sorted(have) == sorted(want)


def check(real_item_id: int, effects: list[int], curses: list[int]) -> list[Issue]:
    """Every rule the relic breaks. An empty list means the game can roll it."""
    from er_save_manager.games.NR.item_db import effect_name, relic_name

    kind = relic_kind(real_item_id)
    if kind == "unknown":
        return [Issue("unknown", f"Unknown relic ID {real_item_id}.")]
    if kind == "unobtainable":
        return [
            Issue(
                "unobtainable",
                f"{relic_name(real_item_id)} ({real_item_id}) cannot be "
                "obtained in the game.",
            )
        ]

    effects, curses = canonical(effects, curses)
    if (
        kind == "fixed"
        and sorted(zip(effects, curses, strict=True))
        != sorted(zip(*fixed_rows(real_item_id), strict=True))
        and _matches_fixed(real_item_id, effects, curses)
    ):
        from er_save_manager.games.NR import mod_data

        return [
            Issue(
                "fixed",
                f"{relic_name(real_item_id)} holds its effects under other ids "
                f"of the same name, as older {mod_data.display_name(mod_data.active())} "
                "versions gave it.",
            )
        ]
    filled = [e for e in effects if e != _EMPTY]
    cursed = [c for c in curses if c != _EMPTY]
    unknown = [e for e in filled + cursed if _effect_info(e) is None]
    issues = [
        Issue("unknown", f"Effect {e} is not in the game data.", (e,)) for e in unknown
    ]
    known = [e for e in filled if e not in unknown]

    for ids, what in ((filled, "effect"), (cursed, "curse")):
        twice = tuple(sorted({e for e in ids if ids.count(e) > 1}))
        if twice:
            issues.append(
                Issue("duplicate", f"The same {what} appears more than once.", twice)
            )
    groups: dict[int, int] = {}
    for e in known:
        group = _effect_info(e)[0]
        if group == -1:
            continue
        if group in groups and groups[group] != e:
            issues.append(
                Issue(
                    "compat",
                    f"{effect_name(groups[group])} and {effect_name(e)} cannot be "
                    "on the same relic.",
                    (groups[group], e),
                )
            )
        groups[group] = e

    slots = slot_count(real_item_id)
    if len(filled) != slots:
        issues.append(
            Issue(
                "count",
                f"{relic_name(real_item_id)} holds {slots} effect(s), "
                f"not {len(filled)}.",
            )
        )

    if kind == "deep":
        needs_curse, other, curse_ids = _deep_pools()
        issues.extend(
            Issue("pool", f"{effect_name(e)} cannot roll on a deep relic.", (e,))
            for e in known
            if e not in needs_curse and e not in other
        )
        for i, (e, c) in enumerate(zip(effects, curses, strict=True), 1):
            if c != _EMPTY and c not in unknown and c not in curse_ids:
                issues.append(Issue("curse", f"{effect_name(c)} is not a curse.", (c,)))
            if e == _EMPTY or e in unknown:
                if c != _EMPTY and e == _EMPTY:
                    issues.append(Issue("pairing", f"Curse {i} has no effect.", (c,)))
                continue
            if e in needs_curse and c == _EMPTY:
                issues.append(
                    Issue(
                        "pairing", f"{effect_name(e)} needs a curse in row {i}.", (e,)
                    )
                )
            elif e not in needs_curse and c != _EMPTY:
                issues.append(
                    Issue("pairing", f"{effect_name(e)} cannot carry a curse.", (e, c))
                )
        pools = _mod_deep_pools(real_item_id)
        if pools is not None:
            union = frozenset().union(*pools)
            outside = [
                e for e in known if e not in union and (e in needs_curse or e in other)
            ]
            issues.extend(
                Issue("pool", f"{effect_name(e)} cannot roll on this relic.", (e,))
                for e in outside
            )
            if (
                not outside
                and not unknown
                and len(filled) <= slots
                and not _assignable(filled, pools)
            ):
                issues.append(
                    Issue(
                        "pool",
                        "These effects cannot roll together on this relic.",
                        tuple(filled),
                    )
                )
        return issues

    if cursed and not _is_deep(real_item_id):
        issues.append(Issue("curse", "Only deep relics carry curses.", tuple(cursed)))
    if kind == "fixed":
        fixed_effects_, fixed_curses = fixed_rows(real_item_id)
        rows = sorted(zip(effects, curses, strict=True))
        if sorted(filled) != sorted(e for e in fixed_effects_ if e != _EMPTY) or (
            _is_deep(real_item_id)
            and rows != sorted(zip(fixed_effects_, fixed_curses, strict=True))
        ):
            issues.append(
                Issue(
                    "fixed",
                    f"{relic_name(real_item_id)} always has the same effects; "
                    "they cannot be changed.",
                    # Rows that differ from the fixed ones
                    tuple(
                        x
                        for row in set(zip(effects, curses, strict=True))
                        - set(zip(fixed_effects_, fixed_curses, strict=True))
                        for x in row
                        if x != _EMPTY
                    ),
                )
            )
        return issues

    pools = [_pool(t) for t in _slot_tables(real_item_id)]
    union = frozenset().union(*pools)
    outside = [e for e in known if e not in union]
    issues.extend(
        Issue("pool", f"{effect_name(e)} cannot roll on this relic.", (e,))
        for e in outside
    )
    if (
        not outside
        and not unknown
        and len(filled) <= slots
        and not _assignable(filled, pools)
    ):
        issues.append(
            Issue(
                "pool",
                "These effects cannot roll together on this relic.",
                tuple(filled),
            )
        )
    return issues


def _verdicts(real_item_id: int, effects: list[int], curses: list[int]):
    """(issues, hard) under the active rules, then under the base game's
    when a mod is active. Saves are copied from the base game to the mod,
    so a relic the base game rolls is valid in a mod save."""
    from er_save_manager.games.NR import mod_data

    for mod in dict.fromkeys((mod_data.active(), None)):
        with mod_data.using(mod):
            issues = check(real_item_id, effects, curses)
            hard = relic_kind(real_item_id) == "unknown" or any(
                i.code in HARD_ISSUES for i in issues
            )
        yield issues, hard


def save_issues(
    real_item_id: int, effects: list[int], curses: list[int]
) -> list[Issue]:
    """Issues of a relic in the loaded save under the active rules; empty
    when any of its rule sets allows the relic."""
    found = list(_verdicts(real_item_id, effects, curses))
    return [] if any(not issues for issues, _ in found) else found[0][0]


def relic_status(
    real_item_id: int, effects: list[int], curses: list[int]
) -> str | None:
    """None for a relic the loaded save's rules allow, "removable" when it
    breaks a hard rule under every rule set, else "kept"."""
    found = list(_verdicts(real_item_id, effects, curses))
    if any(not issues for issues, _ in found):
        return None
    return "removable" if all(hard for _, hard in found) else "kept"
