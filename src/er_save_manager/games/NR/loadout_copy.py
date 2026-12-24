"""
Copy Nightreign chalice loadouts and presets between characters, saves and
loadout files.

A loadout names its relics by type, effects and curses, not by handle, so it
can go to any character: each relic is matched to an identical relic the
target already holds, or spawned there when it has none.

Loadout file (JSON):
    {"format": "nr-loadouts", "version": 1, "loadouts": [
        {"kind": "chalice", "hero": 1, "vessel": 1000, "relics": [...]},
        {"kind": "preset", "hero": 1, "name": "Boss", "vessel": 1000,
         "relics": [...]}]}
    relics: 6 entries, null for an empty slot, else a relic as
    relic_ops.relic_to_dict writes it ({"id", "effects", "curses"}).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from er_save_manager.games.NR.parser import (
    HERO_NAMES,
    LEGACY_HINT,
    NightreignSave,
    NightreignSlot,
)
from er_save_manager.games.NR.relic_ops import (
    _count_spawnable_states,
    _row_to_args,
    prepare_relic,
    rollback_on_error,
    spawn_relic,
)
from er_save_manager.validation.names import utf16_len

FORMAT = "nr-loadouts"
VERSION = 1
_SLOTS = 6
_PRESET_NAME_UNITS = 18

# (relic id, effects, curses) as the game stores them
RelicKey = tuple[int, tuple[int, ...], tuple[int, ...]]


@dataclass
class Loadout:
    kind: str  # "chalice" or "preset"
    hero: int  # hero_type, 1-based
    vessel: int
    relics: list[RelicKey | None]
    name: str = ""

    def label(self) -> str:
        from er_save_manager.games.NR.item_db import vessel_name

        hero = HERO_NAMES[self.hero - 1] if 0 < self.hero <= len(HERO_NAMES) else "?"
        if self.kind == "preset":
            return f"{hero} preset {self.name or '(unnamed)'}"
        return f"{hero} chalice {vessel_name(self.vessel)}"


@dataclass
class CopyReport:
    chalices: int = 0
    presets_added: int = 0
    presets_updated: int = 0
    # Presets the character already held as copied
    presets_unchanged: int = 0
    relics_created: int = 0
    relics_reused: int = 0
    skipped: list[str] = field(default_factory=list)

    @property
    def copied(self) -> int:
        return (
            self.chalices
            + self.presets_added
            + self.presets_updated
            + self.presets_unchanged
        )


def _key(real_id: int, effects: list[int], curses: list[int]) -> RelicKey:
    effects, curses = prepare_relic(real_id, list(effects), list(curses))
    return real_id, tuple(effects), tuple(curses)


def _slot_key(slot: NightreignSlot, ga: int) -> RelicKey | None:
    rs = slot.relic_states.get(ga) if ga else None
    if rs is None:
        return None
    return _key(
        rs.real_item_id,
        [rs.effect_1, rs.effect_2, rs.effect_3],
        [rs.curse_1, rs.curse_2, rs.curse_3],
    )


def from_slot(slot: NightreignSlot, targets: list) -> list[Loadout]:
    """Loadouts of targets: VesselLoadout objects of slot's heroes and
    CustomPreset objects. A handle with no relic state becomes an empty
    slot."""
    hero_of = {
        id(v): hero.hero_type for hero in slot.heroes.values() for v in hero.vessels
    }
    out = []
    for t in targets:
        relics = [_slot_key(slot, ga) for ga in t.relics[:_SLOTS]]
        if hasattr(t, "hero_id"):
            out.append(Loadout("preset", t.hero_id, t.vessel_id, relics, t.name))
        elif id(t) in hero_of:
            out.append(Loadout("chalice", hero_of[id(t)], t.vessel_id, relics))
    return out


def to_json(loadouts: list[Loadout]) -> dict:
    from er_save_manager.games.NR.item_db import relic_name

    def relic(key: RelicKey | None) -> dict | None:
        if key is None:
            return None
        real_id, effects, curses = key
        return {
            "id": real_id,
            "name": relic_name(real_id),
            "effects": list(effects),
            "curses": list(curses),
        }

    rows = []
    for lo in loadouts:
        row = {"kind": lo.kind, "hero": lo.hero, "vessel": lo.vessel}
        if lo.kind == "preset":
            row["name"] = lo.name
        row["relics"] = [relic(k) for k in lo.relics]
        rows.append(row)
    return {"format": FORMAT, "version": VERSION, "loadouts": rows}


def from_json(doc) -> list[Loadout]:
    """Loadouts of a loadout file; ValueError naming the first problem."""
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise ValueError("This is not a Nightreign loadout file.")
    if doc.get("version") != VERSION:
        raise ValueError(f"Unsupported loadout file version {doc.get('version')!r}.")
    rows = doc.get("loadouts")
    if not isinstance(rows, list):
        raise ValueError("The file holds no loadout list.")
    out = []
    for i, row in enumerate(rows, 1):
        try:
            out.append(_row(row))
        except ValueError as e:
            raise ValueError(f"Loadout {i}: {e}") from None
    return out


def _row(row) -> Loadout:
    if not isinstance(row, dict):
        raise ValueError("expected an object.")
    kind = row.get("kind")
    if kind not in ("chalice", "preset"):
        raise ValueError(f"unknown kind {kind!r}.")
    hero, vessel = row.get("hero"), row.get("vessel")
    if not isinstance(hero, int) or not 0 < hero <= 0xFF:
        raise ValueError(f"hero {hero!r} is not a hero number.")
    if not isinstance(vessel, int) or not 0 <= vessel <= 0xFFFFFFFF:
        raise ValueError(f"vessel {vessel!r} is not a chalice ID.")
    name = row.get("name", "")
    if not isinstance(name, str) or utf16_len(name) > _PRESET_NAME_UNITS:
        raise ValueError(f"preset name {name!r} is too long or not text.")
    relics = row.get("relics")
    if not isinstance(relics, list) or len(relics) != _SLOTS:
        raise ValueError(f"relics must be a list of {_SLOTS} entries.")
    keys: list[RelicKey | None] = []
    for j, r in enumerate(relics, 1):
        if r is None:
            keys.append(None)
            continue
        try:
            keys.append(_key(*_row_to_args(r)))
        except ValueError as e:
            raise ValueError(f"relic {j}: {e}") from None
    return Loadout(kind, hero, vessel, keys, name if kind == "preset" else "")


def _spawn_problem(key: RelicKey) -> str | None:
    """Why the target's rules do not allow spawning key, or None."""
    from er_save_manager.games.NR.relic_rules import (
        VERSION_SENSITIVE,
        check,
        relic_kind,
    )

    real_id, effects, curses = key
    if relic_kind(real_id) == "unknown":
        return f"unknown relic ID {real_id}"
    hard = [
        i
        for i in check(real_id, list(effects), list(curses))
        if i.code != "unknown" and i.code not in VERSION_SENSITIVE
    ]
    return " ".join(i.message for i in hard) or None


def apply(save: NightreignSave, slot_index: int, loadouts: list[Loadout]) -> CopyReport:
    """Write loadouts into a character.

    A chalice replaces the relics of the hero's chalice with that ID. A
    preset the hero already holds as copied is left alone; one whose name is
    not empty and names exactly one preset of the hero and of the copied
    presets replaces that preset; any other is added.
    Relics the character lacks are spawned with the active mod's rules; one
    the rules do not allow leaves its loadout slot empty. Raises
    RuntimeError, with the slot unchanged, when it lacks room for the new
    relics or cannot be written.
    """
    from er_save_manager.games.NR.item_db import relic_name

    slot = save.slots[slot_index]
    if slot.is_empty():
        raise RuntimeError("The target slot is empty.")
    if slot.is_legacy:
        raise RuntimeError(
            f"The target character uses an older save layout. {LEGACY_HINT}"
        )
    if slot.loadout is None:
        raise RuntimeError(
            "The target character's loadout data cannot be written: its slot "
            "layout is not known."
        )
    report = CopyReport()

    # Relics of one key in the target, and how many one loadout needs: one
    # loadout cannot hold a relic twice, so identical source relics need
    # their own copies
    pools: dict[RelicKey, list[int]] = {}
    for ga in slot.relic_states:
        key = _slot_key(slot, ga)
        if key is not None:
            pools.setdefault(key, []).append(ga)
    needed: Counter = Counter()
    for lo in loadouts:
        for key, n in Counter(k for k in lo.relics if k is not None).items():
            needed[key] = max(needed[key], n)
    refused: dict[RelicKey, str] = {}
    to_spawn: list[RelicKey] = []
    for key, n in needed.items():
        missing = n - len(pools.get(key, []))
        if missing <= 0:
            continue
        problem = _spawn_problem(key)
        if problem:
            refused[key] = problem
        else:
            to_spawn.extend([key] * missing)

    room = min(
        _count_spawnable_states(slot), sum(1 for e in slot.item_entries if e.is_empty)
    )
    if len(to_spawn) > room:
        raise RuntimeError(
            f"Not enough room: {len(to_spawn)} relics need to be created, {room} free."
        )

    names = Counter((lo.hero, lo.name) for lo in loadouts if lo.kind == "preset")
    with rollback_on_error(slot):
        used_existing: set[int] = set()
        created: set[int] = set()
        for key in to_spawn:
            real_id, effects, curses = key
            ga = spawn_relic(slot, real_id, *effects, *curses, validate=False)
            pools.setdefault(key, []).append(ga)
            created.add(ga)
        report.relics_created = len(created)

        for lo in loadouts:
            handles, seen = [], Counter()
            for j, key in enumerate(lo.relics):
                if key is None:
                    handles.append(0)
                    continue
                pool = pools.get(key, [])
                if seen[key] < len(pool):
                    ga = pool[seen[key]]
                    seen[key] += 1
                    handles.append(ga)
                    if ga not in created:
                        used_existing.add(ga)
                    continue
                handles.append(0)
                why = refused.get(key, "not available")
                report.skipped.append(
                    f"{lo.label()}, slot {j + 1}: {relic_name(key[0])} left "
                    f"empty ({why})."
                )
            _write(save, slot_index, lo, handles, report, names[(lo.hero, lo.name)])
        report.relics_reused = len(used_existing)
    return report


def _write(
    save: NightreignSave,
    slot_index: int,
    lo: Loadout,
    handles: list[int],
    report: CopyReport,
    copies_of_name: int = 1,
) -> None:
    slot = save.slots[slot_index]
    hero = slot.heroes.get(lo.hero)
    if hero is None:
        report.skipped.append(f"{lo.label()}: the character has no such hero.")
        return
    if lo.kind == "chalice":
        vessel = hero.get_vessel(lo.vessel)
        if vessel is None:
            report.skipped.append(f"{lo.label()}: the character has no such chalice.")
            return
        vessel.relics = handles
        vessel.write_to(slot.decrypted)
        report.chalices += 1
        return
    same = [p for p in hero.presets if p.name == lo.name]
    if any(p.vessel_id == lo.vessel and p.relics == handles for p in same):
        report.presets_unchanged += 1
        return
    if lo.name and len(same) == 1 and copies_of_name == 1:
        preset = same[0]
        preset.vessel_id = lo.vessel
        preset.relics = handles
        preset.write_to(slot.decrypted)
        report.presets_updated += 1
        return
    if not slot.free_presets:
        report.skipped.append(f"{lo.label()}: all preset slots are in use.")
        return
    save.create_preset(slot_index, lo.hero, lo.name, lo.vessel, handles)
    report.presets_added += 1
