"""Player options for an official character from the community library.

An official character ships with a placeholder name, class and stats. The
download dialog collects a name, class, body type, attributes, boss state
and a community appearance preset; level follows from the attributes as in
the stats editor. Each entry holds one file with every boss defeated and
may list more under variants: "alive" with the bosses alive, and for ER
"preburn" with the bosses defeated up to Maliketh, before the Erdtree burns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO

from er_save_manager.validation.names import name_problem

MAX_STAT = 99

ER_STATS = (
    "vigor",
    "mind",
    "endurance",
    "strength",
    "dexterity",
    "intelligence",
    "faith",
    "arcane",
)
# 16 UTF-16 code units plus a terminator
ER_NAME_UNITS = 16
# Tarnished Pack classes need the pack's ownership flag on the character
_ER_PACK_CLASSES = frozenset({10, 11})
# Index = stored body type
ER_BODY_TYPES = ("Type B", "Type A")


@dataclass
class OfficialOptions:
    name: str
    class_id: int
    body_type: int
    stats: dict[str, int] = field(default_factory=dict)
    bosses_alive: bool = False
    # DSR: the Lordvessel placed at Firelink, which opens bonfire warping
    lordvessel: bool = False
    # ER with bosses defeated: False picks the file from before the burn
    erdtree_burned: bool = True
    # "appearance" of a community preset's data, None keeps the file's own
    appearance: dict | None = None
    # Souls or runes held
    souls: int = 0
    # ER and DS3: stackable items also fill the storage box up to its cap
    storage: bool = False


# Games whose item data gives a storage box stack cap
STORAGE_GAMES = frozenset({"er", "ds3"})
MAX_SOULS = 999_999_999


# Community preset the dialog starts on: the creator's character per game
DEFAULT_APPEARANCE = {
    "er": "preset_006",
    "ds1": "preset_000",
    "ds2": "preset_000",
    "ds3": "preset_000",
}
# DS appearances carry the body type; ER faces fit either body type
APPEARANCE_SETS_BODY_TYPE = frozenset({"ds1", "ds2", "ds3"})


def appearance_body_type(game: str, appearance: dict) -> int:
    """Stored body type of a community preset's appearance.

    Raises ValueError when the appearance is not one of the game's.
    """
    if game == "er":
        from er_save_manager.parser.character_presets import FacePreset

        problem = FacePreset.dict_problem(appearance)
        if problem:
            raise ValueError(problem)
        return FacePreset.from_dict(appearance).get_body_type()
    if game == "ds2":
        from er_save_manager.games.DS2.appearance import GENDER, Appearance

        return Appearance.from_json(appearance).block[GENDER]
    return _ds_appearance_class(game).from_json(appearance).body_type


def _ds_appearance_class(game: str):
    if game == "ds1":
        from er_save_manager.games.DSR.appearance import Appearance
    elif game == "ds2":
        from er_save_manager.games.DS2.appearance import Appearance
    elif game == "ds3":
        from er_save_manager.games.DS3.appearance import Appearance
    else:
        raise ValueError(f"No DS appearance for {game}")
    return Appearance


def file_url(entry: dict, url_field: str, options: OfficialOptions) -> str | None:
    """Download URL of the file matching the options' boss and Erdtree state."""
    variants = entry.get("variants")
    variants = variants if isinstance(variants, dict) else {}
    if options.bosses_alive:
        return variants.get("alive")
    if not options.erdtree_burned:
        return variants.get("preburn")
    return entry.get(url_field)


def has_variant(entry: dict, name: str) -> bool:
    variants = entry.get("variants")
    return isinstance(variants, dict) and isinstance(variants.get(name), str)


def has_alive_variant(entry: dict) -> bool:
    return has_variant(entry, "alive")


# ------------------------------------------------------------------ ER ----
def er_classes() -> dict[int, dict]:
    """Vanilla starting classes the dialog offers, by archetype."""
    from er_save_manager.data.starting_classes import get_all_classes

    return {
        k: v for k, v in get_all_classes(False).items() if k not in _ER_PACK_CLASSES
    }


def er_level(options: OfficialOptions) -> int:
    from er_save_manager.data.starting_classes import calculate_level_from_stats

    return calculate_level_from_stats(
        *(options.stats[s] for s in ER_STATS), options.class_id, False
    )


def er_problem(options: OfficialOptions) -> str | None:
    """Message for options the game cannot hold, None when they are valid."""
    problem = name_problem(options.name.strip(), ER_NAME_UNITS)
    if problem:
        return problem
    return _stat_problem(options, er_classes(), ER_STATS)


def apply_er(save, slot_idx: int, options: OfficialOptions) -> None:
    """Write name, class, body type, attributes and level into the slot.

    Runes memory is raised to at least the cost of the levels above the
    class start plus the held runes, as the stats editor does. The load
    screen profile and PlayerGameDataHash follow on the next write.
    """
    from er_save_manager.data.starting_classes import (
        get_class_data,
        runes_to_reach_level,
    )
    from er_save_manager.data.stat_curves import (
        RESOURCE_STATS,
        base_resource,
        equipment_bonus,
    )

    problem = er_problem(options)
    if problem:
        raise ValueError(problem)
    slot = save.character_slots[slot_idx]
    char = slot.player_game_data
    char.character_name = options.name.strip()
    char.archetype = options.class_id
    char.gender = options.body_type
    for stat in ER_STATS:
        setattr(char, stat, options.stats[stat])
    char.level = er_level(options)
    char.runes = options.souls
    # The stored maxima belong to the source character's attributes; the
    # game keeps them for the attribute plus the equipped items' bonus.
    bonus = equipment_bonus(slot.equipped_items_item_id, save.is_convergence)
    for kind, stat in RESOURCE_STATS.items():
        full = base_resource(kind, options.stats[stat] + bonus[stat])
        setattr(char, kind, full)
        setattr(char, f"max_{kind}", full)
        setattr(char, f"base_max_{kind}", full)
    start = get_class_data(options.class_id, False)["level"]
    floor = runes_to_reach_level(start, char.level) + char.runes
    char.runes_memory = max(char.runes_memory, floor)

    buf = BytesIO()
    char.write(buf)
    data = buf.getvalue()
    if isinstance(save._raw_data, bytes):
        save._raw_data = bytearray(save._raw_data)
    off = slot.player_game_data_offset
    save._raw_data[off : off + len(data)] = data
    if options.appearance is not None:
        from er_save_manager.editors.character_face import apply_preset
        from er_save_manager.parser.character_presets import FacePreset

        apply_preset(save, slot_idx, FacePreset.from_dict(options.appearance))
    if options.storage:
        _er_storage_copies(save, slot_idx)


def _er_storage_copies(save, slot_idx: int) -> None:
    """Fill the storage box stack of each held goods item whose storage cap
    is above its held cap. Flasks cannot be stored."""
    from er_save_manager.data.item_database import get_item_database
    from er_save_manager.parser import inventory_ops

    db = get_item_database()
    slot = save.character_slots[slot_idx]
    stored = {
        it.gaitem_handle: it.quantity
        for it in slot.inventory_storage_box.common_items
        if it.gaitem_handle not in (0, 0xFFFFFFFF)
    }
    for it in list(slot.inventory_held.common_items):
        if it.gaitem_handle & 0xF0000000 != _ER_GOODS_HANDLE or not it.quantity:
            continue
        full_id = _ER_GOODS_ID | (it.gaitem_handle & 0x0FFFFFFF)
        item = db.items_by_id.get(full_id)
        if item is None or item.category_name in _ER_UNSTORED:
            continue
        cap = item.max_repository_num
        if cap <= item.max_num or stored.get(it.gaitem_handle, 0) >= cap:
            continue
        try:
            if it.gaitem_handle in stored:
                inventory_ops.set_quantity(save, slot_idx, full_id, cap, "storage")
            else:
                inventory_ops.add_item(save, slot_idx, full_id, cap, "storage")
        except ValueError:
            return


# Goods: gaitem handle prefix and item id category
_ER_GOODS_HANDLE = 0xB0000000
_ER_GOODS_ID = 0x40000000
_ER_UNSTORED = frozenset({"Flasks", "Seamless Co-op Items"})


# ----------------------------------------------------------------- DS2 ----
DS2_STATS = (
    "vigor",
    "endurance",
    "vitality",
    "attunement",
    "strength",
    "dexterity",
    "adaptability",
    "intelligence",
    "faith",
)


def ds2_classes() -> dict[int, dict]:
    """Starting classes with their level and attributes from the vanilla
    regulation, by stored class id."""
    from er_save_manager.games.DS2.regulation import Regulation
    from er_save_manager.games.DS2.save import STARTING_CLASSES

    regulation = Regulation.vanilla()
    out = {}
    for class_id, name in STARTING_CLASSES.items():
        base = regulation.class_base((class_id + 1) * 10)
        if base is not None:
            out[class_id] = {"name": name, "level": base.level, **base.stats}
    return out


def ds2_level(options: OfficialOptions) -> int:
    return _level_from_base(ds2_classes()[options.class_id], options, DS2_STATS)


def ds2_problem(options: OfficialOptions) -> str | None:
    from er_save_manager.games.DS2.save import NAME_MAX_CHARS

    problem = name_problem(options.name.strip(), NAME_MAX_CHARS)
    if problem:
        return problem
    return _stat_problem(options, ds2_classes(), DS2_STATS)


def apply_ds2_profile(profile: bytes, options: OfficialOptions) -> bytes:
    """Profile entry bytes of a .ds2c export with the options written in.

    Soul memory is raised to cover the level-ups, as the stats editor does.
    """
    from er_save_manager.games.DS2.appearance import set_gender
    from er_save_manager.games.DS2.regulation import Regulation
    from er_save_manager.games.DS2.save import Character

    problem = ds2_problem(options)
    if problem:
        raise ValueError(problem)
    regulation = Regulation.vanilla()
    char = Character(bytearray(profile), lambda: regulation)
    char.starting_class = options.class_id
    char.name = options.name.strip()
    char.appearance_block = set_gender(char.appearance_block, options.body_type)
    _apply_ds_appearance("ds2", char, options)
    char.set_stat("level", ds2_level(options))
    char.set_attributes({s: options.stats[s] for s in DS2_STATS})
    char.souls = options.souls
    char.sync_soul_memory()
    full = regulation.base_max_hp({s: options.stats[s] for s in DS2_STATS})
    if full:
        char.hp = full
    return bytes(char.raw())


def apply_ds2_file(path, options: OfficialOptions) -> None:
    """Rewrite a .ds2c file with the options written into its profile."""
    from er_save_manager.games.DS2.character_ops import DS2CharacterOperations

    profile, big = DS2CharacterOperations.read_export(str(path))
    _write_ds2_file(path, apply_ds2_profile(profile, options), big)


def _write_ds2_file(path, profile: bytes, big: bytes) -> None:
    import hashlib
    import struct

    from er_save_manager.games.DS2.character_ops import _EXPORT_MAGIC, _EXPORT_VERSION
    from er_save_manager.own_writes import atomic_write

    body = (
        _EXPORT_MAGIC
        + struct.pack("<II", _EXPORT_VERSION, len(profile))
        + profile
        + struct.pack("<I", len(big))
        + big
    )
    atomic_write(str(path), body + hashlib.md5(body).digest())


# ----------------------------------------------------------------- DS3 ----
DS3_STATS = ("vig", "atn", "end", "vit", "str", "dex", "int", "fth", "lck")
DS3_STAT_NAMES = {
    "vig": "Vigor",
    "atn": "Attunement",
    "end": "Endurance",
    "vit": "Vitality",
    "str": "Strength",
    "dex": "Dexterity",
    "int": "Intelligence",
    "fth": "Faith",
    "lck": "Luck",
}
_DS3_RESOURCE_STAT = {"vig": "hp", "atn": "fp", "end": "stamina"}
# Index = stored body type
DS_BODY_TYPES = ("Type B", "Type A")


def ds3_classes() -> dict[int, dict]:
    """Vanilla starting classes by stored class index."""
    from er_save_manager.games.DS3 import catalog

    return {
        i: {"name": c.name, "level": c.level, **c.stats}
        for i, c in enumerate(catalog.starting_classes("vanilla"))
    }


def ds3_level(options: OfficialOptions) -> int:
    return _level_from_base(ds3_classes()[options.class_id], options, DS3_STATS)


def ds3_problem(options: OfficialOptions) -> str | None:
    from er_save_manager.games.DS3.slot import NAME_MAX_CHARS

    problem = name_problem(options.name.strip(), NAME_MAX_CHARS)
    if problem:
        return problem
    return _stat_problem(options, ds3_classes(), DS3_STATS, DS3_STAT_NAMES)


def apply_ds3_file(path, options: OfficialOptions) -> None:
    """Rewrite a .ds3c file with the options written into its slot data."""
    from er_save_manager.games.DS3 import attunement, catalog

    problem = ds3_problem(options)
    if problem:
        raise ValueError(problem)
    char, _rest = read_file_char("ds3", path)
    char.name = options.name.strip()
    char.starting_class = options.class_id
    char.body_type = options.body_type
    _apply_ds_appearance("ds3", char, options)
    # Base max HP, FP and stamina from the vanilla curves for the attribute
    # plus the equipment bonus
    bonus = attunement.resource_bonus(char.equipped_bonus_ids())
    for stat, kind in _DS3_RESOURCE_STAT.items():
        char.set_base_resource(
            kind,
            catalog.base_resource("vanilla", kind, options.stats[stat] + bonus[stat]),
        )
    for stat in DS3_STATS:
        char.set_stat(stat, options.stats[stat])
    char.level = ds3_level(options)
    char.souls = options.souls
    char.refill()
    if options.storage:
        _ds3_storage_copies(char)
    write_file_char("ds3", path, char)


def _ds3_storage_copies(char) -> None:
    """Fill the storage box stack of each held item whose storage cap is above
    its held cap."""
    from er_save_manager.games.DS3 import catalog

    stored = {e.item_id: e.quantity for e in char.iter_storage()}
    for entry in char.iter_inventory():
        if entry.is_key or not char.is_real_item(entry) or not entry.quantity:
            continue
        item = catalog.lookup(entry.item_id, "vanilla")
        if item is None or catalog.is_seamless(item):
            continue
        lim = catalog.limits(item)
        have = stored.get(entry.item_id, 0)
        if lim.max_storage <= lim.max_quantity or have >= lim.max_storage:
            continue
        try:
            char.add_item(
                entry.item_id,
                lim.max_storage - have,
                sort_key=lim.sort_key,
                max_quantity=lim.max_storage,
                to_storage=True,
            )
        except ValueError:
            return
        stored[entry.item_id] = lim.max_storage


# ----------------------------------------------------------------- DSR ----
DSR_STATS = ("vit", "atn", "end", "str", "dex", "int", "fth", "res")
DSR_STAT_NAMES = {
    "vit": "Vitality",
    "atn": "Attunement",
    "end": "Endurance",
    "str": "Strength",
    "dex": "Dexterity",
    "int": "Intelligence",
    "fth": "Faith",
    "res": "Resistance",
}


def dsr_classes() -> dict[int, dict]:
    """Starting classes by stored class id."""
    from er_save_manager.games.DSR.save import (
        _CLASS_BASE_STATS,
        DSRClass,
        class_base_stats,
    )

    return {
        int(c): {
            "name": c.name,
            "level": _CLASS_BASE_STATS[int(c)][0],
            **class_base_stats(int(c)),
        }
        for c in DSRClass
    }


def dsr_level(options: OfficialOptions) -> int:
    return _level_from_base(dsr_classes()[options.class_id], options, DSR_STATS)


def dsr_problem(options: OfficialOptions) -> str | None:
    from er_save_manager.games.DSR.save import NAME_MAX_CHARS

    problem = name_problem(options.name.strip(), NAME_MAX_CHARS)
    if problem:
        return problem
    return _stat_problem(options, dsr_classes(), DSR_STATS, DSR_STAT_NAMES)


# Lordvessel obtained, Lordvessel placed (Firelink altar event)
DSR_LORDVESSEL_FLAGS = (710, 11800100)
# Kingseeker Frampt's state flags, one set at a time; 1644 = after the
# Lordvessel is placed
DSR_FRAMPT_STATES = range(1640, 1650)
DSR_FRAMPT_PLACED = 1644


def apply_dsr_file(path, options: OfficialOptions) -> None:
    """Rewrite a .dsrc file with the options written into its slot data."""
    problem = dsr_problem(options)
    if problem:
        raise ValueError(problem)
    char, _rest = read_file_char("ds1", path)
    char.name = options.name.strip()
    char.player_class = options.class_id
    char.body_type = options.body_type
    _apply_ds_appearance("ds1", char, options)
    for stat in DSR_STATS:
        char.set_stat(stat, options.stats[stat])
    char.level = dsr_level(options)
    char.souls = options.souls
    char.refill()
    if options.lordvessel:
        for flag in DSR_LORDVESSEL_FLAGS:
            char.set_flag(flag, True)
        for flag in DSR_FRAMPT_STATES:
            char.set_flag(flag, flag == DSR_FRAMPT_PLACED)
    write_file_char("ds1", path, char)


def read_file_char(game: str, path):
    """(character, rest of the file) of a downloaded DS character file, for
    write_file_char. The rest is the DS2 export's second entry, else None."""
    if game == "ds3":
        from er_save_manager.games.DS3.character_ops import parse_character_file
        from er_save_manager.games.DS3.slot import DS3Slot

        return DS3Slot(0, parse_character_file(path)), None
    if game == "ds1":
        from er_save_manager.games.DSR.character_ops import read_character_file
        from er_save_manager.games.DSR.save import DSRCharacter

        return DSRCharacter(_data=bytearray(read_character_file(path))), None
    if game == "ds2":
        from er_save_manager.games.DS2.character_ops import DS2CharacterOperations
        from er_save_manager.games.DS2.regulation import Regulation
        from er_save_manager.games.DS2.save import Character

        profile, big = DS2CharacterOperations.read_export(str(path))
        regulation = Regulation.vanilla()
        return Character(bytearray(profile), lambda: regulation), big
    raise ValueError(f"No official characters for {game}")


def write_file_char(game: str, path, char, rest=None) -> None:
    if game == "ds2":
        _write_ds2_file(path, bytes(char.raw()), rest)
        return
    import hashlib
    import struct

    if game == "ds3":
        from er_save_manager.games.DS3.character_ops import _ERC_MAGIC, _ERC_VERSION
    else:
        from er_save_manager.games.DSR.character_ops import _ERC_MAGIC, _ERC_VERSION
    from er_save_manager.own_writes import atomic_write

    data = bytes(char._data)
    body = _ERC_MAGIC + struct.pack("<II", _ERC_VERSION, len(data)) + data
    atomic_write(str(path), body + hashlib.md5(body).digest())


def _apply_ds_appearance(game: str, char, options: OfficialOptions) -> None:
    if options.appearance is not None:
        _ds_appearance_class(game).from_json(options.appearance).apply_to(char)


_FILE_WRITERS = {"ds1": apply_dsr_file, "ds2": apply_ds2_file, "ds3": apply_ds3_file}


def apply_file(game: str, path, options: OfficialOptions) -> None:
    """Write the options into a downloaded character file of a DS game."""
    writer = _FILE_WRITERS.get(game)
    if writer is None:
        raise ValueError(f"No official characters for {game}")
    writer(path, options)


def _level_from_base(base: dict, options: OfficialOptions, stats) -> int:
    return base["level"] + sum(options.stats[s] - base[s] for s in stats)


def _stat_problem(
    options: OfficialOptions,
    classes: dict[int, dict],
    stats: tuple[str, ...],
    names: dict[str, str] | None = None,
) -> str | None:
    def label(stat: str) -> str:
        return (names or {}).get(stat, stat.capitalize())

    if options.class_id not in classes:
        return "Pick a starting class."
    if options.body_type not in (0, 1):
        return "Pick a body type."
    base = classes[options.class_id]
    low = [
        f"{label(s)}: minimum {base[s]}"
        for s in stats
        if options.stats.get(s, 0) < base[s]
    ]
    if low:
        return f"Below the {base['name']} minimum:\n" + "\n".join(low)
    high = [label(s) for s in stats if options.stats[s] > MAX_STAT]
    if high:
        return f"Above {MAX_STAT}: {', '.join(high)}"
    return None
