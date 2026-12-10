"""
Sekiro catalog: the spawnable item list, per-item limits and icons.

data/items.csv is generated from the game's own files: EquipParamGoods and
EquipParamWeapon for ids, sort ids, icon ids, held / storage limits and the
auto-replenish flag, the English item text for names. Companions are the
same-name entries the game adds together with an item (a combat art's
equippable copy and effect goods, a latent skill's effect goods, an upgraded
prosthetic tool's upgrade-tree entry); hidden rows are only ever added as
companions. data/icons.db holds 128px WebP icons keyed by icon id.
"""

from __future__ import annotations

import csv
import sqlite3
from functools import cache
from io import BytesIO
from pathlib import Path

_DATA_DIR = Path(__file__).parent / "data"

CATEGORY_LABELS: dict[str, str] = {
    "consumables": "Consumables",
    "materials": "Materials",
    "key_items": "Key Items",
    "prosthetic_tools": "Prosthetic Tools",
    "combat_arts": "Combat Arts",
    "shinobi_arts": "Shinobi Arts",
    "latent_skills": "Latent Skills",
    "ninjutsu": "Ninjutsu",
    "goods_other": "Other Goods",
}


@cache
def items() -> tuple[dict, ...]:
    out = []
    with open(_DATA_DIR / "items.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            out.append(
                {
                    "category": row["category"],
                    "name": row["name"],
                    "id": int(row["id"], 16),
                    "max_quantity": int(row["max_quantity"]),
                    "max_storage": int(row["max_storage"]),
                    "sort_id": int(row["sort_id"]),
                    "icon_id": int(row["icon_id"]),
                    "key_item": row["key_item"] == "1",
                    "storable": row["storable"] == "1",
                    "auto_replenish": row["auto_replenish"] == "1",
                    "hidden": row["hidden"] == "1",
                    "companions": tuple(
                        int(c, 16) for c in row["companions"].split(";") if c
                    ),
                }
            )
    return tuple(out)


@cache
def by_id() -> dict[int, dict]:
    return {item["id"]: item for item in items()}


def spawnable() -> list[dict]:
    return [item for item in items() if not item["hidden"]]


_db: sqlite3.Connection | None = None
_icons: dict[int, object] = {}


def get_icon(icon_id: int):
    """RGBA PIL image for a params icon id, or None."""
    global _db
    if icon_id in _icons:
        return _icons[icon_id]
    if _db is None:
        path = _DATA_DIR / "icons.db"
        _db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    row = _db.execute("SELECT data FROM icons WHERE icon_id = ?", (icon_id,)).fetchone()
    img = None
    if row is not None:
        from PIL import Image

        img = Image.open(BytesIO(row[0])).convert("RGBA")
    _icons[icon_id] = img
    return img
