"""
DS3 catalog: the spawnable item lists, per-item limits, starting classes
and attribute curves.

Each game data source (the vanilla game, Convergence, Cinders) has a full
item list, data/items.csv and data/<mod>_items.csv, one row per item,
generated from that source's own files: regulation params for
ids, limits, sort ids and icon ids; its English item text for names and
infusion labels; its item lots, shops and starting gear for the Obtainable
flag. A modded character uses its mod's list for every item, vanilla ones
included, since mods change vanilla items' limits too.

Weapon ids are family * 10000 + infusion index * 100 + upgrade level; list
entries are level 0 and infused weapons carry their infusion's label.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

_DATA_DIR = Path(__file__).parent / "data"

SOURCES: dict[str, str] = {
    "vanilla": "Vanilla",
    "convergence": "Convergence",
    "cinders": "Cinders",
}
CATEGORY_LABELS: dict[str, str] = {
    "weapon_items": "Weapons",
    "ammo_items": "Ammo",
    "armor_items": "Armor",
    "ring_items": "Rings",
    "goods_items": "Goods",
}
# Spells are goods; the Spells category is goods_items filtered by this flag.
SPELLS_LABEL = "Spells"

# Placeholders behind empty equipment slots: Fists and the bare Head, Body,
# Arms and Legs. The game never lists them in the inventory, so they are
# neither shown nor offered for spawning.
PLACEHOLDER_IDS = frozenset(
    {0x0001ADB0, 0x100DBBA0, 0x100DBF88, 0x100DC370, 0x100DC758}
)

WEAPON_FAMILY = 10000
INFUSION_STEP = 100

# Goods the game keeps exactly one of: each Estus level is its own goods id
# (even = empty, odd = filled, quantity = charges), the same in every source.
_SINGLE_GROUPS = {
    "Estus Flask": range(150, 172),
    "Ashen Estus Flask": range(190, 212),
}

_TYPE_LABELS = {0x0: "Weapon", 0x1: "Armor", 0x2: "Ring", 0x4: "Goods"}
_CATEGORY_FOR_KIND = {
    0x0: "weapon_items",
    0x1: "armor_items",
    0x2: "ring_items",
    0x4: "goods_items",
}

# Unnamed goods the game itself keeps in inventories; never shown or offered.
# Goods 94 is the "dummy for PC animation reproduction when blood character
# is created" (Smithbox community row name), used for bloodstain replays.
SYSTEM_IDS = frozenset({0x4000005E})

_items: dict[str, dict] = {}
_lookups: dict[str, dict[int, dict]] = {}
_families: dict[str, dict[int, list[dict]]] = {}


def _item_from_row(row: dict[str, str]) -> dict:
    """One CSV row as an item entry. Optional flags are only set when true or
    present, so callers can test membership (Infusion) as with a sparse
    record."""
    item: dict = {
        "_cat": row["category"],
        "Name": row["name"],
        "Id": row["id"],
        "MaxQuantity": int(row["max_quantity"]),
        "MaxStorage": int(row.get("max_storage") or row["max_quantity"]),
        "MaxUpgrade": int(row["max_upgrade"]),
        "Durability": int(row["durability"]),
        "SortId": int(row["sort_id"]),
        "IconId": int(row["icon_id"]),
        "KeyItem": row["key_item"] == "1",
        "Spell": row["spell"] == "1",
    }
    if row["infusion"]:
        item["Infusion"] = row["infusion"]
    if row.get("obtainable"):
        item["Obtainable"] = row["obtainable"] == "1"
    return item


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return [_item_from_row(row) for row in csv.DictReader(f)]


def items(source: str = "vanilla") -> dict[str, list[dict]]:
    """Category key to item list for a source, in the source's param order,
    followed by the Seamless Co-op goods."""
    if source not in _items:
        name = "items.csv" if source == "vanilla" else f"{source}_items.csv"
        data: dict[str, list[dict]] = {}
        for item in _read_csv(_DATA_DIR / name):
            data.setdefault(item["_cat"], []).append(item)
        known = {item["Id"] for cat_items in data.values() for item in cat_items}
        for item in _read_csv(_DATA_DIR / "seamless_items.csv"):
            if item["Id"] not in known:
                item["Seamless"] = True
                data.setdefault(item["_cat"], []).append(item)
        _items[source] = data
    return _items[source]


def lookup(item_id: int, source: str = "vanilla") -> dict | None:
    """Item entry for a full item id, ignoring a weapon's upgrade level."""
    if source not in _lookups:
        _lookups[source] = {
            int(item["Id"], 16): item
            for cat_items in items(source).values()
            for item in cat_items
        }
    table = _lookups[source]
    found = table.get(item_id)
    if found is None and item_id >> 28 == 0:
        found = table.get(item_id - item_id % INFUSION_STEP)
    return found


def infusion_index(item_id: int) -> int:
    return item_id % WEAPON_FAMILY // INFUSION_STEP


def infusion_variants(item: dict, source: str = "vanilla") -> list[dict]:
    """Every infusion of the item's weapon family, plain weapon first; a
    single-element list for items without infusions."""
    if "Infusion" not in item:
        return [item]
    if source not in _families:
        families: dict[int, list[dict]] = {}
        for entry in items(source).get("weapon_items", []):
            if "Infusion" in entry:
                families.setdefault(int(entry["Id"], 16) // WEAPON_FAMILY, []).append(
                    entry
                )
        for members in families.values():
            members.sort(key=lambda e: int(e["Id"], 16))
        _families[source] = families
    return _families[source].get(int(item["Id"], 16) // WEAPON_FAMILY, [item])


def category_of(item_id: int, source: str = "vanilla") -> str:
    item = lookup(item_id, source)
    if item is not None:
        return item["_cat"]
    return _CATEGORY_FOR_KIND.get(item_id >> 28, "")


def display_name(item_id: int, source: str = "vanilla") -> str:
    """Item name with a +N suffix for upgraded weapons."""
    entry = lookup(item_id, source)
    if entry is None:
        kind = _TYPE_LABELS.get(item_id >> 28, "Item")
        return f"Unknown {kind} ({item_id:#010x})"
    level = item_id % INFUSION_STEP if item_id >> 28 == 0 else 0
    return f"{entry['Name']} +{level}" if level else entry["Name"]


def matchmaking_level(item_id: int, source: str = "vanilla") -> int:
    """
    Weapon upgrade level on the regular +10 scale: weapons that cap at +5
    (twinkling titanite, boss souls) count each level twice.
    """
    if item_id >> 28 != 0:
        return 0
    level = item_id % INFUSION_STEP
    entry = lookup(item_id, source)
    return level * 2 if entry is not None and entry["MaxUpgrade"] == 5 else level


def is_spell(item: dict) -> bool:
    return bool(item.get("Spell"))


def single_group(item_id: int) -> str | None:
    """Name of the one-per-character group an item id belongs to, if any."""
    if item_id >> 28 != 0x4:
        return None
    goods_id = item_id & 0x0FFFFFFF
    return next((g for g, ids in _SINGLE_GROUPS.items() if goods_id in ids), None)


def is_seamless(item: dict) -> bool:
    """True for goods that only exist while the Seamless Co-op mod runs."""
    return bool(item.get("Seamless"))


def is_obtainable(item: dict) -> bool:
    """False for items no item lot, shop or starting class of the source hands
    out (scripted rewards are covered where known)."""
    return item.get("Obtainable", True)


@dataclass(frozen=True)
class Limits:
    max_quantity: int
    # Storage box stack cap (EquipParamGoods maxRepNum, 600 for ammo).
    max_storage: int
    max_upgrade: int
    durability: int
    sort_key: int
    key_item: bool


def stack_cap(lim: Limits, in_storage: bool) -> int:
    return lim.max_storage if in_storage else lim.max_quantity


def stack_text(lim: Limits) -> str:
    """Held stack cap, plus the storage box cap where it differs."""
    if lim.max_storage == lim.max_quantity:
        return f"Max stack: {lim.max_quantity}"
    return f"Max stack: {lim.max_quantity} (storage box {lim.max_storage})"


def limits(item: dict) -> Limits:
    """Limits for a catalog item. The sort key is for upgrade level 0."""
    kind = int(item["Id"], 16) >> 28
    sort_id = item["SortId"]
    return Limits(
        max_quantity=max(1, item["MaxQuantity"]),
        max_storage=max(1, item.get("MaxStorage", item["MaxQuantity"])),
        max_upgrade=item["MaxUpgrade"],
        durability=item["Durability"],
        # Weapons and armor sort by sortId * 100 (plus the weapon's level).
        sort_key=sort_id * 100 if kind in (0x0, 0x1) else sort_id,
        key_item=bool(item.get("KeyItem", False)),
    )


# --- Starting classes ------------------------------------------------------- #

STAT_KEYS = ("vig", "atn", "end", "vit", "str", "dex", "int", "fth", "lck")


@dataclass(frozen=True)
class StartingClass:
    name: str
    level: int
    stats: dict[str, int]

    def level_for(self, stats: dict[str, int]) -> int:
        """Each attribute point above the class base is one level."""
        return self.level + sum(stats[k] for k in STAT_KEYS) - sum(self.stats.values())


_classes: dict[str, list[StartingClass]] = {}


def starting_classes(source: str = "vanilla") -> list[StartingClass]:
    """Classes of a source by the save's class index (CharaInitParam row
    3000 + index), from data/classes.json."""
    if not _classes:
        raw = json.loads((_DATA_DIR / "classes.json").read_text(encoding="utf-8"))
        for src, rows in raw.items():
            _classes[src] = [
                StartingClass(
                    row["name"],
                    row["level"],
                    dict(zip(STAT_KEYS, row["stats"], strict=True)),
                )
                for row in rows
            ]
    return _classes[source]


def matching_sources(class_index: int, stats: dict[str, int], level: int) -> list[str]:
    """Sources whose class table fits a character: the class index exists,
    every attribute is at least the class's starting value and the level is
    the class level plus the points above it. A character never edited
    outside the game fits the source it was made with."""
    found = []
    for source in SOURCES:
        classes = starting_classes(source)
        if class_index >= len(classes):
            continue
        cls = classes[class_index]
        if all(stats[k] >= v for k, v in cls.stats.items()) and (
            cls.level_for(stats) == level
        ):
            found.append(source)
    return found


# --- Attribute curves -------------------------------------------------------- #

_curves: dict = {}


def base_resource(source: str, kind: str, value: int) -> int:
    """Base max HP for vigor (kind "hp"), FP for attunement ("fp") or
    stamina for endurance ("stamina"), from data/stat_curves.json.

    HP and FP are the source's CalcCorrectGraph row 100 or 101: stage s
    spans stage[s]..stage[s + 1]; the growth between grow[s] and
    grow[s + 1] follows t ** adj[s] for adj > 0 and 1 - (1 - t) ** -adj[s]
    for adj < 0, truncated to an integer. Stamina is a table for endurance
    1-99, the same for every source; above 99 (attribute plus equipment
    bonus) it gives the End 99 value, as the exe formula does up to 104."""
    if not _curves:
        _curves.update(
            json.loads((_DATA_DIR / "stat_curves.json").read_text(encoding="utf-8"))
        )
    if kind == "stamina":
        return _curves["stamina"][min(value, 99) - 1]
    c = _curves[source][kind]
    stage, grow, adj = c["stage"], c["grow"], c["adj"]
    s = next((i for i in range(3) if value <= stage[i + 1]), 3)
    t = min(max((value - stage[s]) / (stage[s + 1] - stage[s]), 0.0), 1.0)
    if adj[s] > 0:
        t = t ** adj[s]
    elif adj[s] < 0:
        t = 1 - (1 - t) ** -adj[s]
    return int(grow[s] + (grow[s + 1] - grow[s]) * t)
