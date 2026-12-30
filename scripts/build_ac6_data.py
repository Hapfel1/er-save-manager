"""
Build src/er_save_manager/games/AC6/data/ac6_data.json from game files.

Inputs: the decrypted regulation params (raw .param files) and the English
FMG text of msg/engus, exported as one <name>.fmg.json per FMG holding
[{"id": int, "text": str | null}, ...].

Item ids are written in inventory form: the param row id with the
category in the high nibble (0 weapon, 1 frame part, 4 goods,
5 generator, 6 booster, 7 FCS). Weapon id prefixes give the slot: 10 R-arm, 15 L-arm, 20 L-arm
melee, 25 L-back shield, 30 R-back, 35 L-back, 75 core expansion. Frame
prefixes: 50 head, 51 core, 52 arms, 53 legs.

Usage:
    python scripts/build_ac6_data.py <param dir> <msg engus dir> [--out PATH]
        [--pieces <folder of MENU_EmblemPiece_*.tpf folders>]
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIECE_SIZE = 128
DEFAULT_OUT = ROOT / "src/er_save_manager/games/AC6/data/ac6_data.json"

# Row field offsets: (offset, struct format).
FIELDS = {
    "EquipmentLineupParam": {
        "equip_id": (0, "i"),
        "price": (4, "i"),
        "release_flag": (8, "i"),
        "equip_type": (12, "h"),
        "reward_condition": (16, "i"),
    },
    "MissionParam": {"type": (20, "b"), "alt": (21, "B")},
    "ArenaParam": {"account": (16, "i"), "first_cash": (32, "i")},
    "AccountParam": {"name_text": (0, "i")},
    "OsReinforce": {
        "max_level": (4, "b"),
        "text": (28, "i"),
        **{f"cost{n}": (24 + (n - 1) * 24, "i") for n in range(1, 6)},
    },
    "OsReinforcePoint": {"point": (4, "i")},
    "PartsTokenParam": {"point": (4, "h"), "grade": (6, "b")},
    "NpcParam": {"name_text": (12, "i")},
    "ItemLotParam": {
        "item": (4, "i"),
        "category": (36, "b"),
        "flag": (108, "i"),
    },
    "UnlockParam": {"type": (0, "i"), "ref": (4, "i")},
}

# EquipmentLineupParam.equipType -> inventory id nibble
EQUIP_TYPE_NIBBLE = {0: 0x0, 1: 0x1, 4: 0x6, 5: 0x7, 6: 0x5}
# ItemLotParam category is the inventory nibble itself (0, 1, 4-7).

WEAPON_SLOTS = {
    10: "r_arm",
    15: "l_arm",
    20: "l_arm",
    25: "l_back",
    30: "r_back",
    35: "l_back",
    75: "expansion",
}
FRAME_SLOTS = {50: "head", 51: "core", 52: "arms", 53: "legs"}
PART_NAME_FMGS = {
    0x0: "武器名",
    0x1: "防具名",
    0x5: "ジェネレーター名",
    0x6: "ブースター名",
    0x7: "FCS名",
}
PART_PARAMS = {
    0x0: "EquipParamWeapon",
    0x1: "EquipParamProtector",
    0x5: "EquipParamGenerator",
    0x6: "EquipParamBooster",
    0x7: "EquipParamFcs",
}
SIMPLE_SLOTS = {0x5: "generator", 0x6: "booster", 0x7: "fcs"}
UNLOCK_EVENT_FLAG = 2
# MissionParam.missionType of the training missions
MISSION_TRAINING = 3


def read_param(path: Path) -> dict[int, bytes]:
    data = path.read_bytes()
    (strings,) = struct.unpack_from("<I", data, 0)
    (count,) = struct.unpack_from("<H", data, 0x0A)
    records = [struct.unpack_from("<IIQQ", data, 0x40 + i * 24) for i in range(count)]
    rows = {}
    for i, (row_id, _, offset, _) in enumerate(records):
        end = records[i + 1][2] if i + 1 < count else strings
        rows[row_id] = data[offset:end]
    return rows


def fields(row: bytes, layout: dict[str, tuple[int, str]]) -> dict[str, int]:
    return {k: struct.unpack_from("<" + f, row, o)[0] for k, (o, f) in layout.items()}


def load_params(param_dir: Path, name: str, layout: str | None = None):
    rows = read_param(param_dir / f"{name}.param")
    spec = FIELDS[layout or name]
    return {rid: fields(row, spec) for rid, row in rows.items()}


def load_fmgs(msg_dir: Path) -> dict[str, dict[int, str]]:
    fmgs: dict[str, dict[int, str]] = {}
    for path in msg_dir.rglob("*.fmg.json"):
        name = path.name.split(".")[0]
        entries = json.loads(path.read_text(encoding="utf-8"))
        fmgs.setdefault(name, {}).update(
            {e["id"]: e["text"] for e in entries if e.get("text")}
        )
    return fmgs


def build(param_dir: Path, msg_dir: Path) -> dict:
    fmg = load_fmgs(msg_dir)
    menu = fmg["FNR_メニューテキスト"]

    shop = {}
    for row in load_params(param_dir, "EquipmentLineupParam").values():
        nibble = EQUIP_TYPE_NIBBLE[row["equip_type"]]
        shop[(nibble << 28) | row["equip_id"]] = row

    parts = {}
    for nibble, param in PART_PARAMS.items():
        names = fmg[PART_NAME_FMGS[nibble]]
        for row_id in read_param(param_dir / f"{param}.param"):
            name = names.get(row_id)
            if not name:
                continue
            prefix = row_id // 1_000_000
            slot = SIMPLE_SLOTS.get(nibble) or (
                WEAPON_SLOTS.get(prefix) if nibble == 0 else FRAME_SLOTS.get(prefix)
            )
            if slot is None:
                continue
            item_id = (nibble << 28) | row_id
            entry = {"name": name, "slot": slot}
            if item_id in shop:
                entry["price"] = shop[item_id]["price"]
                if shop[item_id]["release_flag"]:
                    entry["shop_flag"] = shop[item_id]["release_flag"]
            parts[str(item_id)] = entry

    mission_names = fmg["ミッション名"]
    missions = {}
    for mid, row in load_params(param_dir, "MissionParam").items():
        if mid in mission_names:
            missions[str(mid)] = {"name": mission_names[mid]}
            if row["type"] == MISSION_TRAINING:
                missions[str(mid)]["training"] = True
            if row["alt"]:
                # Second version of a mission that shares its name
                missions[str(mid)]["alt"] = True

    accounts = load_params(param_dir, "AccountParam")
    npc_names = fmg["NPC名"]
    points = load_params(param_dir, "OsReinforcePoint")
    arena_unlocks = load_params(param_dir, "UnlockParam_NpAcArena", "UnlockParam")
    arena = {}
    for aid, row in load_params(param_dir, "ArenaParam").items():
        account = accounts.get(row["account"])
        name = account and npc_names.get(account["name_text"])
        if aid and name:
            arena[str(aid)] = {
                "name": name,
                "chips": points.get(aid, {}).get("point", 0),
                "first_cash": row["first_cash"],
            }
            unlock = arena_unlocks.get(aid)
            if unlock and unlock["type"] == UNLOCK_EVENT_FLAG:
                arena[str(aid)]["flag"] = unlock["ref"]

    tuning = []
    for tid, row in sorted(load_params(param_dir, "OsReinforce").items()):
        costs = [row[f"cost{n}"] for n in range(1, row["max_level"] + 1)]
        tuning.append({"id": tid, "name": menu.get(row["text"], ""), "costs": costs})

    goods_names = fmg["アイテム名"]
    lots = load_params(param_dir, "ItemLotParam")
    pickup_flag = {}
    for row in lots.values():
        if row["flag"] > 0:
            pickup_flag.setdefault((row["category"] << 28) | row["item"], row["flag"])
    archives = {}
    for row in load_params(
        param_dir, "UnlockParam_Archive_Logs", "UnlockParam"
    ).values():
        goods = (0x4 << 28) | row["ref"]
        entry = {"name": goods_names.get(row["ref"], "")}
        if goods in pickup_flag:
            entry["flag"] = pickup_flag[goods]
        archives[str(goods)] = entry
    goods = {
        str((0x4 << 28) | gid): {"name": goods_names[gid]}
        for gid in read_param(param_dir / "EquipParamGoods.param")
        if gid in goods_names
    }

    npcs = load_params(param_dir, "NpcParam")
    logs = {}
    for lid, row in load_params(param_dir, "PartsTokenParam").items():
        if lid < 100:
            continue
        npc = npcs.get(lid * 100)
        entry = {"points": row["point"], "grade": row["grade"]}
        if npc and npc["name_text"] in npc_names:
            entry["name"] = npc_names[npc["name_text"]]
        logs[str(lid)] = entry

    flags: dict[str, list[str]] = {}

    def label(flag: int, text: str) -> None:
        if flag > 0:
            flags.setdefault(str(flag), []).append(text)

    for item_id, row in shop.items():
        name = parts.get(str(item_id), {}).get("name", str(item_id))
        label(row["release_flag"], f"shop: {name}")
    for item_id, flag in pickup_flag.items():
        name = (
            parts.get(str(item_id), {}).get("name")
            or goods.get(str(item_id), {}).get("name")
            or str(item_id)
        )
        label(flag, f"pickup: {name}")
    for kind, param in (
        ("arena", "UnlockParam_NpAcArena"),
        ("menu", "UnlockParam_MenuCommand"),
        ("decal", "UnlockParam_DecalImage"),
        ("trophy", "UnlockParam_Trophy"),
    ):
        for uid, row in load_params(param_dir, param, "UnlockParam").items():
            if row["type"] == UNLOCK_EVENT_FLAG:
                extra = (
                    arena.get(str(uid), {}).get("name", uid) if kind == "arena" else uid
                )
                label(row["ref"], f"{kind} unlock: {extra}")

    return {
        "parts": parts,
        "missions": missions,
        "arena": arena,
        "os_tuning": tuning,
        "archives": archives,
        "goods": goods,
        "combat_logs": logs,
        "flags": {
            k: sorted(set(v))
            for k, v in sorted(flags.items(), key=lambda kv: int(kv[0]))
        },
    }


def build_pieces(texture_dir: Path, out: Path) -> int:
    """Pack the alpha channel of every MENU_EmblemPiece_<id> texture as a
    PIECE_SIZE px greyscale PNG into the pieces table; the textures are white."""
    import io
    import re
    import sqlite3

    from PIL import Image

    rows = []
    for dds in sorted(texture_dir.glob("MENU_EmblemPiece_*.tpf/*.dds")):
        piece = int(re.search(r"_(\d+)\.tpf", str(dds)).group(1))
        alpha = Image.open(dds).getchannel("A")
        w, h = alpha.size
        alpha = alpha.resize(
            (PIECE_SIZE, max(1, round(PIECE_SIZE * h / w))), Image.LANCZOS
        )
        buf = io.BytesIO()
        alpha.save(buf, "PNG", optimize=True)
        rows.append((piece, buf.getvalue()))
    out.unlink(missing_ok=True)
    db = sqlite3.connect(out)
    db.execute("CREATE TABLE pieces (piece_id INTEGER PRIMARY KEY, data BLOB NOT NULL)")
    db.executemany("INSERT INTO pieces VALUES (?, ?)", sorted(rows))
    db.commit()
    db.execute("VACUUM")
    db.close()
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("param_dir", type=Path)
    ap.add_argument("msg_dir", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument(
        "--pieces",
        type=Path,
        help="folder holding the unpacked MENU_EmblemPiece_*.tpf folders",
    )
    args = ap.parse_args()
    if args.pieces:
        n = build_pieces(args.pieces, args.out.parent / "ac6_emblem_pieces.db")
        print(f"{n} emblem pieces")
    data = build(args.param_dir, args.msg_dir)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    print({k: len(v) for k, v in data.items()})


if __name__ == "__main__":
    main()
