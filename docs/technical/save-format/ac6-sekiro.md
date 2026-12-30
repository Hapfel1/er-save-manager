# Armored Core VI and Sekiro

AC6 supports SteamID patching and save editing. Sekiro supports SteamID patching, character slot operations and inventory editing.

## AC6 (AC60000.sl2)

One game per file, no character slots.

### Container

BND4 with 11 entries, AES-128-CBC with its own key. Each entry is a 16-byte IV followed by the ciphertext. The plaintext is PKCS7 padded:

| Field | Content |
| --- | --- |
| u32 n | byte count of body + digest |
| body | n - 16 bytes |
| digest | MD5 of body |

After an edit the MD5 is recomputed and the entry re-encrypted with the same IV.

| Entry | Content |
| --- | --- |
| USER_DATA000 | game data (section chain) |
| USER_DATA001 | part and camouflage colour sets (section chain) |
| USER_DATA002-005 | AC data pages 1-4 |
| USER_DATA006 | downloaded AC data |
| USER_DATA007 | emblems |
| USER_DATA008 | online data: summary, member list, pilot name, name plate, grade rank, account, AC name, emblem, assembly |
| USER_DATA009 | profile (section chain): version, SteamID, options, menu, profile summary, copies of the player sections, OS tuning, parts tokens |
| USER_DATA010 | not decoded |

### Sections

Entries 0, 1 and 9 hold a chain of sections. A section header is 32 bytes:

| Offset | Content |
| --- | --- |
| 0x00 | name, 16 bytes ASCII, NUL padded |
| 0x10 | u32 data size |
| 0x14 | u32 version |
| 0x18 | 8 bytes, not decoded |

The data follows the header, and the next header follows the data. Sizes are not aligned, so every position comes from walking the chain. A section named `---- begin ----` opens a group and `----  end  ----` closes it; a section whose data starts with a begin marker holds a nested chain. Each chain entry starts with a begin marker. Its body runs on past the top-level end marker with bytes left from earlier writes, and the body length stays fixed when a section changes size.

The SteamID (u64) is the data of the 8-byte section `Steam`.

USER_DATA000 top level:

| Section | Content |
| --- | --- |
| SaveFileHeader | not decoded |
| GameDataMan | nested chain, below |
| Event | event flag bitfield |
| MissionFlag, ForcedSortie, SaveDataConvLog | not decoded |
| Steam | u64 SteamID |
| DLC, Activity | not decoded |

GameDataMan children: PlayerGameData, EquipmentLineup, MissionAchieve, NpcArena, Contribution, PartsToken, NamePlateParts, Unlock, Tutorial, ClearInfo, TrophyEquipData, GameData_Misc.

### PlayerGameData

An item instance table followed by a nested chain.

**Instance table**: 4096 slots, no header. An empty slot is 8 bytes of 0xFF. A used slot is 16 bytes: u32 handle, u32 item id, u32 100 for bought parts (0 for others), u32 0. The handle is a category prefix over the slot index: 0x08000000 for weapons, 0x18000000 for frame parts. Used slots form one block without gaps; a new part takes the slot after the highest used one. Only weapons and frame parts have instances. The table length changes with the slot count, so every section after it moves.

**Item ids**: the high nibble of an item id is its category.

| Nibble | Category |
| --- | --- |
| 0 | weapon |
| 1 | frame part |
| 4 | goods (archives) |
| 5 | generator |
| 6 | booster |
| 7 | FCS |

Item id = param row id with the category in the high nibble. Weapon id prefixes give the slot: 10 R-arm, 15 L-arm, 20 L-arm melee, 25 L-back shield, 30 R-back, 35 L-back, 75 core expansion. Frame prefixes: 50 head, 51 core, 52 arms, 53 legs.

**Nested chain**:

| Section | Size | Content |
| --- | --- | --- |
| PlayerBasicInfo | 0x150 | +0x6C u32 COAM, +0x70 u32 total COAM earned, +0x80 pilot name (UTF-16, 16 characters, bytes after the NUL kept) |
| EquipData | 0x8B08 | inventory, below |
| PlayerEmblem | variable | not decoded |
| PlayerDesign | variable | not decoded |
| OsReinforce | 0x50 | 20 x u32 OS tuning levels |
| NamePlate | 0x40 | not decoded |

**EquipData inventory**:

| Offset | Content |
| --- | --- |
| 0x28C | u32 used row count |
| 0x290 | 1984 rows of 16 bytes: u32 handle, u32 item id, u32 quantity, u32 acquisition index |
| 0x7E90 | 64 rows of (0, -1, -1, 0) |
| 0x8290 | u32 0 |
| 0x8294 | u32 used row count + 63 |
| 0x8298 | u32 next acquisition index |

An empty row is 8 bytes of 0xFF and 8 zero bytes. A new item goes into row `count` with the next acquisition index; count, count + 63 and the next index rise by 1. Removing an item empties its row and lowers both counts; the next index stays. Weapons and frame parts use their instance handle; generators, boosters, FCS and goods use the item id as handle. Goods stack.

**OS tuning**: OsReinforce levels are indexed by the OsReinforceParam rows sorted by id. The cost of level n is the row's exp_lvn field. Free OST chips are not stored: they are the OsReinforcePointParam points of the won arena fights (Unlock table 7) minus the cost of every level held.

### Progress sections (GameDataMan)

| Section | Layout |
| --- | --- |
| MissionAchieve | u32 n, n x (u32 mission id, u8 rank), sorted by id, then u32 (not decoded), u32 m, m x (u32 training mission id, u8). Rank 0-4 = D-S, 0xFF = cleared without a stored rank |
| NpcArena | u32 n, n x u32 won arena id, ascending |
| PartsToken | u32 n, n x (u32 combat log id, u8 state), sorted by id; state 2 = collected |
| ClearInfo | u32 finished playthroughs |
| Unlock | u32 table count, then per table u32 n and n x u32 UnlockParam row id |
| EquipmentLineup | u32 row count + per EquipmentLineupParam row (u32 id, 4 x u32 flags), then u32 n + sorted id list (not decoded) |

MissionAchieve lists the missions cleared in any playthrough; story progress is stored elsewhere. Training missions (MissionParam type 3, ids 9200-9206) are in the second list.

Unlock tables hold granted UnlockParam rows:

| Table | Rows |
| --- | --- |
| 2 | UnlockParam_MenuCommand |
| 3 | UnlockParam_NpAcArena, fights offered |
| 7 | UnlockParam_OsPoint, won fights (the OST chip count) |

A won fight is in NpcArena, Unlock table 7 and Unlock table 3. The part rewards of arena fights (UnlockParam_Equipment, unlock type 3) and the trophy for a won rank follow from the won list.

### Event flags

The Event section is a plain bitfield with no header: flag n is bit 7 - n % 8 of byte n // 8, 640008 flags.

| Range | Meaning |
| --- | --- |
| 1000, 62xx-64xx | shop stock (EquipmentLineupParam.eventFlag_forRelease) |
| 2001-2555, 3000, 3220, 3400-3409, 3700 | story and chapter progress |
| 3122-3136 | menu command unlocks (UnlockParam_MenuCommand) |
| 3130, 3150-3158 | arena tier unlocks (UnlockParam_NpAcArena), 3131 OS tuning menu |
| 3800-3802 | trophy unlocks |
| 4000-4487 | item pickups (ItemLotParam.getItemFlagId), set while the item is owned |
| 6015-6017 | arena fights 209-211, tied to the playthrough |
| 6050-6062, 6612-6613 | rank completion talk markers |
| 60xx, 66xx | decal unlocks (UnlockParam_DecalImage) |

Arena fight 208 is offered only when every lower arena id is won.

### AC data (USER_DATA002-006)

| Offset | Content |
| --- | --- |
| 0x00 | u32 0 |
| 0x04 | u32 0 |
| 0x08 | u32 next record number |
| 0x0C | u32 record count |
| 0x10 | records back to back |

The rest of the entry body is zero. A record is a group: Category (u8, 1-4 = AC data page, 7 = downloaded), DateTime, CreatorID (i64, downloaded records only), Design, Thumbnail (44168 bytes, block-compressed image).

Design is a packed block:

| Field | Content |
| --- | --- |
| magic | `ASMC` |
| u32 | version 0x291222 |
| u32 | zlib size |
| u32 | raw size |
| data | zlib of a group: UgcID, DataName (UTF-16), AcName (UTF-16), Assemble, Coloring (0x3B8), UserImage, Decal (0x154), Marking |

Assemble is 16 x u32 item ids: head, core, arms, legs, booster, generator, FCS, -1, then the weapon slots (10 L-back, 11 R-back) and the core expansion at 15. An AC with an arm unit in a back slot loads only with the Weapon Bay OS tuning (OsReinforce row 5070) above 0. Its parts must be owned.

### Emblems (USER_DATA007)

| Offset | Content |
| --- | --- |
| 0x00 | u32 1 (0 before the first emblem) |
| 0x04 | 12 zero bytes |
| 0x10 | record lists, the first count at 0x10 |

Each list is a u32 count and that many packed blocks: user emblems (Category 1-4, one per page), then Category 11 emblems, then an empty list. The rest of the entry body is zero.

| Field | Content |
| --- | --- |
| magic | `EMBC` |
| u32 | version 0x291222 |
| u32 | zlib size |
| u32 | raw size |
| data | zlib of a group: Category (u8), UgcID (u16), CreatorID (not in user emblems), DateTime, Image |

DateTime is a u64 FILETIME followed by a u64 packed UTC time, from bit 0: year 12 bits, millisecond 10, month 4, weekday 3 (0 = Sunday), day 5, hour 5, minute 6, second 6.

**Image**: u16 0, u16 layer count, then per layer u16 3, u16 1 and one node.

| Node field (20 bytes) | Content |
| --- | --- |
| u16 id | & 0x3FFF = shape piece id (EmblemPieceSpec.PieceID, texture MENU_EmblemPiece_&lt;id&gt;), 0x3F00 = group; bit 0x4000 per-shape flag |
| i16 x, i16 y | position, origin at the canvas centre, y down |
| i16 scale x, i16 scale y | 4096 = canvas width |
| i16 angle | degrees, clockwise on screen |
| u8 r, g, b, a | colour, alpha 0-100 |
| u16 gradient | gradient piece id applied as a mask, 0 = none |
| u16 | 0 |

Positions and scales are in 1/16 units of a 256 unit canvas. A group node is followed by an i32 child count and the child nodes; the group colour multiplies its children. An emblem holds at most 128 shapes, groups not counted; a save with a larger emblem does not load.

## Sekiro (S0000.sl2)

Not encrypted.

| File offset | What |
| --- | --- |
| 0x300 + k x 0x100010 | MD5 of slot k, covering the next 0x100000 bytes after it |
| 0x34164 + k x 0x100010 | Steam64 in slot k |
| 0xA003A0 | MD5 of the settings block (0x60000) |
| 0xA003D4 | Steam64 in the settings block |

A valid file is at least 0xA603B0 bytes. After patching, the MD5s are recomputed.

Entries 0-9 are the character slots, entry 10 holds the settings and the load-screen slot summaries; the owning Steam64 is also at global entry + 0x24.

### Slot

A slot is 0x100000 bytes: u32 0xFFFFFFFF, then a chain of sections `[u32 id][u32 version][u32 size][0x14 zero bytes][size bytes of data]`, each header directly after the previous data. Ids run 1000-1016, then 1018 (size 0) ends the chain; 1017 is not present. Every section has the same size in every slot, so no edit moves data. Bytes after the chain are stale buffer. An all-zero slot is empty.

| Section | Content (offsets in the section data) |
| --- | --- |
| 1000 | event flags (layout not decoded) |
| 1001 | +0x00 u64 Steam64, +0xE0 u32 NG+ cycle, +0x12C u32 play time (seconds), +0x130 u32 map id |
| 1002 | character stats |
| 1003 | gaitem table, equipment, inventory, storage |
| 1007 | auto-replenish registry |
| 1009 | appearance block ("FACE", version 3) |

### Items (section 1003)

- Gaitem table: 6144 entries of 0x3C bytes. Entry k holds a handle whose low 16 bits equal k, or handle 0 / item id 0xFFFFFFFF when unused. Weapons 0x8080xxxx: [handle][id][0][0][1][zeros]. Armor 0x9080xxxx: [handle][id \| 0x10000000][durability][u32][1][zeros].
- Equipment, from the table end: +0x00 25 x u32 equip slot inventory index (low 12 bits), -1 when empty; +0x84 25 x u32 handle of each equip slot.
- Then the held inventory block, a quick item block and the storage block, which ends the section. An inventory block is [u32 index high-water mark][u32 common count][u32 key count][u32 0], common[0x700] and key[0x200] entries of [u32 handle][u32 id][u32 qty][u32 index], with exact counts. Empty entry: handle 0, id 0xFFFFFFFF, qty 0, index 0.
- Index: low 12 bits 0x100 + position for common entries, the position for key entries; high 20 bits the sort key (param sortId, x100 for weapons).
- Goods: handle 0xB0000000 \| id, item id 0x40000000 \| id, no gaitem entry.
- Quick block: [u32][16 x (u32 handle, u32 index low 12 bits)], empty pairs (0, 0xFFFFFFFF).
- Learned skills and prosthetic tools are weapon entries. A combat art, a latent skill and an upgraded tool come with same-name companion entries.

### Auto-replenish registry (section 1007)

[u32 count][(u32 goods item id, u32 1) x count]: every goods item with EquipParamGoods autoReplenishType 2 the character has obtained.

### Slot summaries (entry 10)

The load screen reads one record per slot from entry 10, not the slots. Records are contiguous and each holds a "FACE" block at a fixed position, which locates the table. Record +0x04 u32 is 1 when the slot holds a character; +0x08 u32 play time (seconds) and +0x10 u32 map id copy section 1001. A character moved to another slot takes its record along.


---

[← Save File Format](index.md)
