"""
Mod data for Nightreign saves, chosen by the save file's extension.

Daybreak saves (.db2) use data/daybreak.json, built from the mod's
regulation: "items" adds to and replaces entries of nr_items.json, "rules"
replaces relic_rules.json, "relic_icons" / "effect_icons" name a vanilla
relic or effect with the same icon art. Other saves use the vanilla data.
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator
from pathlib import Path

DAYBREAK = "daybreak"

_EXTENSIONS = {".db2": DAYBREAK}
_FILES = {DAYBREAK: Path(__file__).parent / "data" / "daybreak.json"}
_NAMES = {DAYBREAK: "Daybreak"}

_active: str | None = None
_cache: dict[str, dict] = {}


def mod_for_path(path: str | Path | None) -> str | None:
    """Mod of a save by its extension. A file in a <save>.backups folder or
    named <save>.bak counts as that save."""
    if path is None:
        return None
    path = Path(path)
    name = path.name.lower()
    if path.parent.name.lower().endswith(".backups"):
        name = path.parent.name.lower().removesuffix(".backups")
    while name.endswith(".bak"):
        name = name.removesuffix(".bak")
    return _EXTENSIONS.get(Path(name).suffix)


def display_name(mod: str | None) -> str:
    return _NAMES.get(mod, "") if mod else ""


def active() -> str | None:
    return _active


def set_active(mod: str | None) -> None:
    global _active
    _active = mod


@contextlib.contextmanager
def using(mod: str | None) -> Iterator[None]:
    """Use mod's data inside the block, then the previous selection."""
    previous = _active
    set_active(mod)
    try:
        yield
    finally:
        set_active(previous)


def data(mod: str | None = None) -> dict | None:
    """Mod data file of mod (default: the active one), or None for vanilla."""
    mod = mod if mod is not None else _active
    if mod is None:
        return None
    if mod not in _cache:
        _cache[mod] = json.loads(_FILES[mod].read_text(encoding="utf-8"))
    return _cache[mod]
