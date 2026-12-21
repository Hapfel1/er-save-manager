"""
Save integrity check and repair for DS3, DSR, DS2 and Nightreign.

check() reads the file and reports problems; repair() fixes the ones marked
fixable and writes the file in place. Callers make the backup. Given a slot,
repair() fixes that slot's issues and the save-wide ones and leaves the
stored bytes of every other slot as they were (a write re-encrypts and
re-checksums every slot otherwise).

Checked per game:
  all       entry checksums (the game rejects a save with a bad one)
  DS3, DSR  load screen directory name and level match the character slot
  DSR       event flag 0 is off
  DS3       slot layout resolves (inventory, gestures, NG+ offsets);
            storage box indices (items the game hides); characters deleted
            on the load screen (restorable, never repaired automatically);
            stored base max HP and FP match vigor and attunement plus the
            equipment bonus on the game data the class and level fit
            (fixable when that data gives one value)
  DS2       checksum mismatches are reported, not repaired (the data may be
            damaged); content of a damaged slot is not checked;
            load screen caches (entries 0 and 22) match name, level, class;
            weapons and armor upgraded past the level a blacksmith allows;
            boss records that disagree with each other or the arena;
            soul memory below what the level and souls held need, and a
            first-playthrough cycle count short of the total
  NR        no bytes past the last BND4 entry (left by old relic spawns);
            entries zeroed out (only a copy of the file restores them);
            in a mod save (.db2 Daybreak), relics neither the mod's nor the
            vanilla roll rules allow (the fix removes those breaking a rule
            no version allows; pool and fixed-effect issues are only shown)
"""

from __future__ import annotations

import hashlib
import logging
import struct
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Issue:
    text: str
    fixable: bool
    # Character slot the issue belongs to; None for save-wide issues.
    slot: int | None = None
    # A deleted character restore() can list again; repair() leaves it.
    restorable: bool = False


def _md5(data: bytes) -> bytes:
    return hashlib.md5(data).digest()


def _utf16(data: bytes) -> str:
    end = 0
    while end + 1 < len(data) and data[end : end + 2] != b"\x00\x00":
        end += 2
    return data[:end].decode("utf-16-le", errors="replace")


def _picked(index: int, slot: int | None) -> bool:
    return slot is None or index == slot


# --- Dark Souls III ----------------------------------------------------------


def _ds3_dir_mismatches(save) -> list[tuple[int, str]]:
    from er_save_manager.games.DS3 import character_ops as ops

    out = []
    if not save.has_directory:
        return out
    for i, char in enumerate(save.characters):
        if char is None:
            continue
        entry = ops._read_dir_entry(save, i)
        name = _utf16(bytes(entry[ops.DIR_NAME_OFFSET : ops.DIR_NAME_OFFSET + 34]))
        level = struct.unpack_from("<I", entry, ops.DIR_LEVEL_OFFSET)[0]
        if name != char.name or level != char.level:
            out.append(
                (
                    i,
                    f"Load screen shows '{name}' level {level}, "
                    f"the character is '{char.name}' level {char.level}",
                )
            )
    return out


_DS3_RESOURCES = (("hp", "vig", "HP", "Vigor"), ("fp", "atn", "FP", "Attunement"))


def _ds3_resource_mismatches(char) -> list[tuple[str, int | None, str]]:
    """Base max HP and FP that no candidate game data gives for the stored
    attribute plus the equipment bonus (the game stores the max for
    that sum), as (kind, value to write or None, text). Candidates are the
    sources the class and level fit, or every source when none does,
    narrowed to those that give the other resource's stored value when any
    does. Base max stamina is not checked: its table is not from the game
    files."""
    from er_save_manager.games.DS3 import attunement, catalog
    from er_save_manager.games.DS3.slot import MAX_STAT

    stats = {k: char.get_stat(k) for k in catalog.STAT_KEYS}
    if not all(1 <= v <= MAX_STAT for v in stats.values()):
        return []
    sources = catalog.matching_sources(char.starting_class, stats, char.level) or list(
        catalog.SOURCES
    )
    equipped = char.equipped_bonus_ids()
    bonus = {s: attunement.resource_bonus(equipped, s) for s in catalog.SOURCES}
    stored = {"hp": char.hp, "fp": char.fp}

    def gives(source, kind, stat):
        return catalog.base_resource(source, kind, stats[stat] + bonus[source][stat])

    fits = {
        kind: [s for s in sources if gives(s, kind, stat) == stored[kind]]
        for kind, stat, _, _ in _DS3_RESOURCES
    }
    out = []
    for kind, stat, label, stat_label in _DS3_RESOURCES:
        if fits[kind]:
            continue
        other = fits["fp" if kind == "hp" else "hp"] or sources
        value = stats[stat]
        by_source = {s: gives(s, kind, stat) for s in other}
        values = sorted(set(by_source.values()))
        if len(values) == 1:
            given = str(values[0])
        else:
            parts = [f"{v} ({catalog.SOURCES[s]})" for s, v in by_source.items()]
            given = f"{', '.join(parts[:-1])} or {parts[-1]}"
        extra = sorted({bonus[s][stat] for s in other})
        if extra == [0]:
            attribute = f"{stat_label} {value}"
        elif len(extra) == 1:
            attribute = f"{stat_label} {value} (+{extra[0]} from equipment)"
        else:
            attribute = f"{stat_label} {value} (plus equipment)"
        out.append(
            (
                kind,
                values[0] if len(values) == 1 else None,
                f"Base max {label} is {stored[kind]}, {attribute} gives {given}",
            )
        )
    return out


def _check_ds3(path: Path) -> list[Issue]:
    from er_save_manager.games.DS3.parser import (
        DS3Parser,
        _read_entry_header,
        is_ps_userdata,
    )
    from er_save_manager.games.DS3.save import DS3Save

    issues = []
    # PS4 userdata files carry no checksum.
    if not is_ps_userdata(path):
        raw = path.read_bytes()
        for i in range(DS3Parser.TOTAL_SLOTS):
            size, offset = _read_entry_header(raw, i)
            blob = raw[offset : offset + size]
            if _md5(blob[16:]) != blob[:16]:
                if i < 10:
                    issues.append(Issue("Invalid slot checksum", True, i))
                else:
                    issues.append(Issue("Invalid global data checksum", True))
    save = DS3Save.from_file(path)
    for i in sorted(save.deleted):
        issues.append(
            Issue(
                "Deleted on the load screen. The character data is still in the save.",
                False,
                i,
                restorable=True,
            )
        )
    for i, char in enumerate(save.characters):
        if char is not None and char.layout_error:
            issues.append(Issue(char.layout_error, False, i))
    issues += [Issue(text, True, i) for i, text in _ds3_dir_mismatches(save)]
    for i, char in enumerate(save.characters):
        if char is not None and not char.layout_error and char.bad_storage_indices():
            issues.append(
                Issue(
                    "Storage box items with invalid indices (hidden in game)",
                    True,
                    i,
                )
            )
    for i, char in enumerate(save.characters):
        if char is not None and not char.layout_error:
            issues += [
                Issue(text, fix is not None, i)
                for _, fix, text in _ds3_resource_mismatches(char)
            ]
    return issues


def _repair_ds3(path: Path, slot: int | None) -> None:
    from er_save_manager.games.DS3.character_ops import _sync_dir_name_level
    from er_save_manager.games.DS3.save import DS3Save

    save = DS3Save.from_file(path)
    for i, _ in _ds3_dir_mismatches(save):
        if _picked(i, slot):
            char = save.characters[i]
            _sync_dir_name_level(save, i, char.name, char.level)
    for i, char in enumerate(save.characters):
        if char is not None and not char.layout_error and _picked(i, slot):
            char.fix_storage_indices()
            for kind, fix, _ in _ds3_resource_mismatches(char):
                if fix is not None:
                    char.set_base_resource(kind, fix)
    save.save_to_file(path)


def _restore_ds3(path: Path, slot: int) -> str:
    from er_save_manager.games.DS3.character_ops import restore_slot
    from er_save_manager.games.DS3.save import DS3Save

    save = DS3Save.from_file(path)
    name = restore_slot(save, slot)
    save.save_to_file(path)
    return name


# --- Dark Souls Remastered ---------------------------------------------------


def _dsr_dir_mismatches(save) -> list[tuple[int, str]]:
    from er_save_manager.games.DSR import character_ops as ops

    out = []
    for i, char in enumerate(save.characters):
        if char is None:
            continue
        entry = ops._read_dir_entry(save, i)
        name = _utf16(bytes(entry[ops.DIR_NAME_OFFSET : ops.DIR_NAME_OFFSET + 34]))
        level = struct.unpack_from("<I", entry, ops.DIR_LEVEL_OFFSET)[0]
        if name != char.name or level != char.level:
            out.append(
                (
                    i,
                    f"Load screen shows '{name}' level {level}, "
                    f"the character is '{char.name}' level {char.level}",
                )
            )
    return out


def _dsr_flag0_set(save) -> list[int]:
    """Slots with event flag 0 on. The game never sets it and treats it as
    always off; while it is on, items cannot be picked up."""
    return [
        i
        for i, char in enumerate(save.characters)
        if char is not None and char.flag_base() >= 0 and char.get_flag(0)
    ]


def _check_dsr(path: Path) -> list[Issue]:
    from er_save_manager.games.DSR.save import DSRSave

    save = DSRSave.from_file(path)
    issues = [
        Issue("Invalid slot checksum", True, i)
        if i < 10
        else Issue("Invalid profile data checksum", True)
        for i, ok in save.verify_checksums()
        if not ok
    ]
    issues += [Issue(text, True, i) for i, text in _dsr_dir_mismatches(save)]
    issues += [
        Issue("Event flag 0 is set (blocks item pickups)", True, i)
        for i in _dsr_flag0_set(save)
    ]
    return issues


def _repair_dsr(path: Path, slot: int | None) -> None:
    from er_save_manager.games.DSR.character_ops import _sync_dir_name_level
    from er_save_manager.games.DSR.save import DSRSave

    save = DSRSave.from_file(path)
    for i, _ in _dsr_dir_mismatches(save):
        if _picked(i, slot):
            char = save.characters[i]
            _sync_dir_name_level(save, i, char.name, char.level)
    for i in _dsr_flag0_set(save):
        if _picked(i, slot):
            save.characters[i].set_flag(0, False)
    save.save_to_file(path)


# --- Dark Souls II -----------------------------------------------------------


def _ds2_cache_mismatches(save) -> list[tuple[int, str]]:
    from er_save_manager.games.DS2 import save as ds2

    out = []
    for entry, name_offset, label in (
        (ds2.OCCUPANCY_ENTRY, ds2._OCC_NAME_OFFSET, "slot summary"),
        (ds2.CHARACTER_SELECT_ENTRY, ds2._SELECT_NAME_OFFSET, "load screen"),
    ):
        data = save.container.get_entry(entry)
        for i, char in enumerate(save.characters):
            if not ds2._is_valid_name(char.name):
                continue
            off = name_offset + ds2._OCC_STRIDE * i
            if off + ds2._CACHE_CLASS_FROM_NAME + 2 > len(data):
                continue
            name = ds2._decode_name(bytes(data[off : off + ds2._OCC_NAME_SIZE]))
            level = struct.unpack_from("<H", data, off + ds2._CACHE_LEVEL_FROM_NAME)[0]
            cls = struct.unpack_from("<H", data, off + ds2._CACHE_CLASS_FROM_NAME)[0]
            playtime = struct.unpack_from(
                "<I", data, off + ds2._CACHE_PLAYTIME_FROM_NAME
            )[0]
            expected_name = char.name[: ds2._OCC_NAME_SIZE // 2]
            # The game fills in the class with the play time on the first
            # save in the world; a new character's record holds 0 or 10.
            if playtime and cls != char.starting_class:
                cached = ds2.STARTING_CLASSES.get(cls, f"class {cls}")
                actual = char.starting_class_name or f"class {char.starting_class}"
                out.append(
                    (
                        i,
                        f"{label.capitalize()} shows {cached}, the character is {actual}",
                    )
                )
            if (name, level) != (expected_name, char.get_stat("level")):
                out.append(
                    (
                        i,
                        f"{label.capitalize()} shows '{name}' level {level}, "
                        f"the character is '{char.name}' level "
                        f"{char.get_stat('level')}",
                    )
                )
    return out


def _ds2_over_upgraded(save) -> list[tuple[int, list]]:
    """Per character, inventory entries whose upgrade level is above the
    regulation's cap for the item."""
    from er_save_manager.games.DS2 import save as ds2
    from er_save_manager.games.DS2.item_database import build_item_db

    item_db = build_item_db()
    out = []
    for i, char in enumerate(save.characters):
        if not ds2._is_valid_name(char.name):
            continue
        over = []
        for item in char.inventory():
            _, category = item_db.get(item.item_id, ("", ""))
            if category not in ds2.UPGRADABLE_CATEGORIES:
                continue
            cap = char.max_upgrade(item.item_id, category)
            if item.upgrade > cap:
                over.append((item, cap))
        if over:
            out.append((i, over))
    return out


def _ds2_boss_problems(save) -> list[tuple[int, list]]:
    """Per character, the boss states marked invalid."""
    from er_save_manager.games.DS2 import save as ds2

    out = []
    for i, char in enumerate(save.characters):
        if not ds2._is_valid_name(char.name):
            continue
        bosses = save.bosses(i)
        if bosses is None:
            continue
        invalid = [s for s in bosses.states() if s.status is ds2.BossStatus.INVALID]
        if invalid:
            out.append((i, invalid))
    return out


def _ds2_soul_memory_problems(char) -> list[str]:
    required = char.required_soul_memory()
    out = []
    if required is not None and required > char.soul_memory:
        out.append(
            f"Soul memory {char.soul_memory:,} is below the {required:,} "
            "its level and souls need"
        )
    missing = char.missing_cycle_soul_memory()
    if missing:
        out.append(f"Soul memory this cycle is {missing:,} short of the total")
    return out


def _check_ds2(path: Path) -> list[Issue]:
    from er_save_manager.games.DS2 import save as ds2
    from er_save_manager.games.ps_userdata import is_ps_userdata

    # PS4 userdata files carry no checksum.
    raw = b"" if is_ps_userdata(path) else path.read_bytes()
    issues = []
    for i in range(ds2.TOTAL_ENTRIES if raw else 0):
        size, offset = ds2._read_entry_header(raw, i)
        blob = raw[offset : offset + size]
        # Writes keep a damaged entry's bytes (DS2Container.save_to_file), so
        # these are reported, never repaired.
        if _md5(blob[16:]) != blob[:16]:
            slot = next(
                (
                    i - start
                    for start in (ds2.PROFILE_ENTRY_START, ds2.BIG_ENTRY_START)
                    if 0 <= i - start < ds2.CHARACTER_SLOTS
                ),
                None,
            )
            if slot is not None:
                issues.append(
                    Issue(
                        "Invalid character data checksum (data may be damaged)",
                        False,
                        slot,
                    )
                )
            else:
                issues.append(
                    Issue(
                        f"Invalid checksum in save entry {i} (data may be damaged)",
                        False,
                    )
                )
    save = ds2.DS2Save.from_file(path)
    issues += [Issue(text, True, i) for i, text in _ds2_cache_mismatches(save)]
    from er_save_manager.games.DS2.item_database import build_item_db

    item_db = build_item_db()
    for i, over in _ds2_over_upgraded(save):
        for item, cap in over:
            name = item_db.get(item.item_id, (f"item {item.item_id}", ""))[0]
            text = (
                f"{name} +{item.upgrade} is above the in-game maximum of +{cap}"
                if cap
                else f"{name} +{item.upgrade} cannot be upgraded in game"
            )
            issues.append(Issue(text, True, i))
    for i, states in _ds2_boss_problems(save):
        issues += [Issue(f"{s.name}: {s.problem}", True, i) for s in states]
    for i, char in enumerate(save.characters):
        if ds2._is_valid_name(char.name):
            issues += [Issue(t, True, i) for t in _ds2_soul_memory_problems(char)]
    # A damaged slot is locked for edits; its content is not checked.
    damaged = set(save.damaged_slots())
    return [i for i in issues if not (i.fixable and i.slot in damaged)]


def _repair_ds2(path: Path, slot: int | None) -> None:
    from er_save_manager.games.DS2 import save as ds2

    save = ds2.DS2Save.from_file(path)
    damaged = set(save.damaged_slots())

    def ok(i: int) -> bool:
        return _picked(i, slot) and i not in damaged

    # The container only rewrites entries that were opened, so open them all
    # to have every checksum recomputed.
    for i in range(ds2.TOTAL_ENTRIES):
        save.container.get_entry(i)
    for i, char in enumerate(save.characters):
        if ds2._is_valid_name(char.name) and ok(i):
            save.sync_class_cache(i)
    for i, over in _ds2_over_upgraded(save):
        if not ok(i):
            continue
        char = save.characters[i]
        for item, cap in over:
            item.upgrade = cap
            char.write_inventory_slot(item)
    for i, states in _ds2_boss_problems(save):
        if ok(i):
            save.bosses(i).repair(s.fight.row_id for s in states)
    for i, char in enumerate(save.characters):
        if ds2._is_valid_name(char.name) and ok(i):
            char.sync_soul_memory()
            char.fix_cycle_soul_memory()
    save.save_to_file(path)


# --- Nightreign --------------------------------------------------------------


# Rule breaks no game or mod version allows. Pool, pairing and fixed-effect
# issues and unknown effects depend on the version that rolled the relic.
_NR_HARD_ISSUES = frozenset({"compat", "duplicate", "count", "curse", "unobtainable"})


def _nr_relic_problems(save, path: Path) -> dict[int, tuple[list[int], list[int]]]:
    """Per slot of a mod save, (removable, version) relic handles: relics
    that neither the mod's nor the vanilla rules allow, split by whether a
    rule no version allows is broken. Empty for a vanilla save. A relic the
    vanilla game can roll is fine: saves are copied from vanilla to the mod,
    and the mod keeps relics whose effects it no longer rolls."""
    from er_save_manager.games.NR import mod_data
    from er_save_manager.games.NR.relic_rules import check, relic_kind

    mod = mod_data.mod_for_path(path)
    if mod is None:
        return {}

    def verdict(rs) -> str | None:
        args = (
            rs.real_item_id,
            [rs.effect_1, rs.effect_2, rs.effect_3],
            [rs.curse_1, rs.curse_2, rs.curse_3],
        )
        hard = []
        for data in (mod, None):
            with mod_data.using(data):
                issues = check(*args)
                if not issues:
                    return None
                hard.append(
                    relic_kind(rs.real_item_id) == "unknown"
                    or any(i.code in _NR_HARD_ISSUES for i in issues)
                )
        return "removable" if all(hard) else "version"

    out = {}
    for i, slot in enumerate(save.slots):
        if slot.is_empty() or slot.is_unreadable:
            continue
        removable, version = [], []
        for ga, rs in slot.relic_states.items():
            kind = verdict(rs)
            if kind == "removable":
                removable.append(ga)
            elif kind == "version":
                version.append(ga)
        if removable or version:
            out[i] = (removable, version)
    return out


def _relics(n: int) -> str:
    return f"{n} relic{'s' if n != 1 else ''}"


def _check_nr(path: Path) -> list[Issue]:
    from er_save_manager.games.NR import mod_data
    from er_save_manager.games.NR.parser import _CHECKSUM_TAIL, NightreignSave

    save = NightreignSave.from_file(path)
    issues = []
    mod_name = mod_data.display_name(mod_data.mod_for_path(path))
    for i, (removable, version) in _nr_relic_problems(save, path).items():
        if removable:
            issues.append(
                Issue(
                    f"{_relics(len(removable))} break roll rules no version of "
                    f"{mod_name} or the base game allows; the fix removes them",
                    True,
                    i,
                )
            )
        if version:
            issues.append(
                Issue(
                    f"{_relics(len(version))} that {mod_name} and the base game "
                    "cannot roll now; an older version may have rolled them, "
                    "so they are kept",
                    False,
                    i,
                )
            )
    # PS memory.dat stores no checksums
    for entry in [] if save.is_ps else save.entries:
        if entry.wiped:
            slot = entry.index if entry.index < 10 else None
            where = (
                "Character data" if slot is not None else f"Save entry {entry.index}"
            )
            issues.append(
                Issue(
                    f"{where} is wiped (all zero bytes); only an older copy "
                    "of the save can restore it",
                    False,
                    slot,
                )
            )
            continue
        dec = entry.decrypted
        end = len(dec) - _CHECKSUM_TAIL
        if _md5(bytes(dec[4:end])) != bytes(dec[end : end + 16]):
            if entry.index < 10:
                issues.append(Issue("Invalid slot checksum", True, entry.index))
            else:
                issues.append(
                    Issue(f"Invalid checksum in save entry {entry.index}", True)
                )
    if save.trailing_bytes:
        issues.append(
            Issue(f"{save.trailing_bytes} stray bytes after the last entry", True)
        )
    return issues


def _repair_nr(path: Path, slot: int | None) -> None:
    from er_save_manager.games.NR.parser import NightreignSave
    from er_save_manager.games.NR.relic_ops import remove_relic

    save = NightreignSave.from_file(path)
    for i, (removable, _version) in _nr_relic_problems(save, path).items():
        if _picked(i, slot):
            for ga in removable:
                remove_relic(save.slots[i], ga)
    save.write_file(path)


_GAMES = {
    "dark_souls_3": (_check_ds3, _repair_ds3),
    "dark_souls_remastered": (_check_dsr, _repair_dsr),
    "dark_souls_2": (_check_ds2, _repair_ds2),
    "nightreign": (_check_nr, _repair_nr),
}


_RESTORE = {"dark_souls_3": _restore_ds3}


def supported(game_key: str) -> bool:
    return game_key in _GAMES


def check(game_key: str, path: str | Path) -> list[Issue]:
    """Problems found in the save. A file that cannot be read at all is
    reported as one unfixable issue."""
    try:
        return _GAMES[game_key][0](Path(path))
    except Exception:
        logger.exception("Save check could not read %s", path)
        return [Issue("The save could not be read. It is cut off or damaged.", False)]


def repair(game_key: str, path: str | Path, slot: int | None = None) -> None:
    """Fix the fixable issues of one slot and the save-wide ones, or every
    fixable issue when slot is None, and write the save in place."""
    path = Path(path)
    before = path.read_bytes() if slot is not None else b""
    _GAMES[game_key][1](path, slot)
    if slot is not None:
        _keep_other_slots(game_key, path, before, slot)


def _slot_ranges(game_key: str, path: Path, raw: bytes) -> list[list[tuple[int, int]]]:
    """Per character slot, the (start, end) file ranges holding its stored
    data. Empty for console files: they carry no checksum and their writers
    leave unchanged files as they are."""
    from er_save_manager.games.ps_userdata import is_userdata_file

    if is_userdata_file(path) or raw[:4] != b"BND4":
        return []

    def entries(read_header, indices):
        out = []
        for i in indices:
            size, offset = read_header(raw, i)
            out.append((offset, offset + size))
        return out

    if game_key == "dark_souls_3":
        from er_save_manager.games.DS3.parser import _read_entry_header

        return [entries(_read_entry_header, [i]) for i in range(10)]
    if game_key == "dark_souls_2":
        from er_save_manager.games.DS2 import save as ds2

        return [
            entries(
                ds2._read_entry_header,
                [ds2.PROFILE_ENTRY_START + i, ds2.BIG_ENTRY_START + i],
            )
            for i in range(ds2.CHARACTER_SLOTS)
        ]
    if game_key == "dark_souls_remastered":
        from er_save_manager.games.DSR import save as dsr

        return [
            [
                (
                    dsr.SLOTS_OFFSET + i * dsr.SLOT_SIZE,
                    dsr.SLOTS_OFFSET + (i + 1) * dsr.SLOT_SIZE,
                )
            ]
            for i in range(10)
        ]
    if game_key == "nightreign":
        from er_save_manager.games.NR.parser import _parse_bnd4_entries

        return [
            [(e.data_offset, e.data_offset + e.size)]
            for e in _parse_bnd4_entries(raw)[:10]
        ]
    return []


def _keep_other_slots(game_key: str, path: Path, before: bytes, slot: int) -> None:
    """Put back the stored bytes of every slot but slot."""
    from er_save_manager.own_writes import atomic_write

    after = bytearray(path.read_bytes())
    old = _slot_ranges(game_key, path, before)
    if not old:
        return
    if old != _slot_ranges(game_key, path, bytes(after)):
        raise ValueError("The repair moved character data; other slots not kept.")
    for i, ranges in enumerate(old):
        if i == slot:
            continue
        for start, end in ranges:
            after[start:end] = before[start:end]
    if after != path.read_bytes():
        atomic_write(path, after, loaded=True)


def restore(game_key: str, path: str | Path, slot: int) -> str:
    """List a character deleted on the load screen again and write the save
    in place. Returns the character name."""
    return _RESTORE[game_key](Path(path), slot)
