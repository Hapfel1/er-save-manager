"""
Relic, relic effect, chalice, garb and gesture icons for Nightreign.

Icons are stored in data/nr_icons.db (SQLite): relic icons
from EquipParamAntique iconId, effect icons from AttachEffectParam
statusIconId (the game's buff category icons), chalice icons from
AntiqueStandParam iconId, garb and gesture icons from EquipParamGoods
iconId. Images are loaded on demand
and cached in memory. Returns PIL Images; callers size them.
"""

from __future__ import annotations

import sqlite3
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image as PILImage

_db: sqlite3.Connection | None = None
_loaded = False
_relic_keys: dict[int, int] = {}
_effect_keys: dict[int, int] = {}
_vessel_keys: dict[int, int] = {}
_goods_keys: dict[int, int] = {}
_cache: dict[int, PILImage.Image | None] = {}


def _ensure_loaded() -> bool:
    global _db, _loaded
    if _loaded:
        return _db is not None
    _loaded = True
    p = Path(__file__).parent / "data" / "nr_icons.db"
    if not p.exists():
        return False
    _db = sqlite3.connect(f"file:{p}?mode=ro", uri=True, check_same_thread=False)
    _relic_keys.update(_db.execute("SELECT relic_id, blob_id FROM relic_icons"))
    _effect_keys.update(_db.execute("SELECT effect_id, blob_id FROM effect_icons"))
    _vessel_keys.update(_db.execute("SELECT vessel_id, blob_id FROM vessel_icons"))
    _goods_keys.update(_db.execute("SELECT goods_id, blob_id FROM goods_icons"))
    return True


def _blob(blob_id: int | None) -> PILImage.Image | None:
    if blob_id is None or _db is None:
        return None
    if blob_id not in _cache:
        img = None
        try:
            from PIL import Image

            row = _db.execute(
                "SELECT data FROM blobs WHERE id = ?", (blob_id,)
            ).fetchone()
            if row is not None:
                img = Image.open(BytesIO(row[0])).convert("RGBA")
        except Exception:
            img = None
        _cache[blob_id] = img
    return _cache[blob_id]


def _blob_id(kind: str, item_id: int, keys: dict[int, int]) -> int | None:
    """Blob of item_id under the active mod: a vanilla row sharing its art
    ({kind}_icons), or art no vanilla row uses ({kind}_blobs: vanilla atlas
    icons and icons the mod adds). Rows with neither show the placeholder."""
    from er_save_manager.games.NR import mod_data

    overlay = mod_data.data()
    if overlay is None:
        return keys.get(item_id)
    blob = overlay.get(f"{kind}_blobs", {}).get(str(item_id))
    if blob is not None:
        return blob
    return keys.get(overlay.get(f"{kind}_icons", {}).get(str(item_id), item_id))


def relic_icon(real_item_id: int) -> PILImage.Image | None:
    """Icon of a relic type, or None when the game has none for it."""
    if not _ensure_loaded():
        return None
    return _blob(_blob_id("relic", real_item_id, _relic_keys))


def effect_icon(effect_id: int) -> PILImage.Image | None:
    """Buff category icon of a relic effect or curse, or None."""
    if not _ensure_loaded():
        return None
    return _blob(_blob_id("effect", effect_id, _effect_keys))


def vessel_icon(vessel_id: int) -> PILImage.Image | None:
    """Icon of a chalice, or None when the game has none for it."""
    if not _ensure_loaded():
        return None
    return _blob(_blob_id("vessel", vessel_id, _vessel_keys))


def goods_icon(goods_id: int) -> PILImage.Image | None:
    """Icon of a garb or gesture, or None when the game has none for it."""
    if not _ensure_loaded():
        return None
    return _blob(_goods_keys.get(goods_id))
