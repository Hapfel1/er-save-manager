# Dark Souls III

DS3 slots are 0xC0000 bytes of plaintext with a section directory at the top. That directory is the only record of where sections start, so any edit that changes size has to grow the containing section and shift every section after it.

Entry 10 is the global entry and also holds the character select directory (what the load screen shows). Character copy, delete, import and rename have to update it.

## Load-screen directory

Entry 10 + 0x10A2: 10 entries of 0x22A bytes, one per slot.

| Entry offset | Size | Field |
| --- | --- | --- |
| 0x00 | 34 | name, UTF-16LE |
| 0x22 | 4 | level |
| 0x26 | 4 | play time, seconds (slot play time ms / 1000) |
| 0x2A | 4 | soul memory |
| 0x2E | 4 | map key of the map the character is in, as slot header 0x8 |
| 0x32 | 4 | place name id (PlaceName text) the load screen shows |
| 0x3A | | copy of the slot's FACE block |
| 0x136 | 28 | copy of player block 0x248 (arm style and active weapon slots) |
| 0x152 | 88 | 22 equip slots: (handle & 0xF0000000) \| (item id & 0x7FFFFF), 0 when empty |
| 0x1AA | 88 | 22 equip item ids (copy of player block 0x264) |
| 0x21E | 3 | body type, starting class, player block 0xA0 (u8 each) |

Entry 10 + 0x1098 holds one u8 per slot, 1 while the load screen lists it. Deleting a character on the load screen clears that byte and keeps the slot's data, so the character can be listed again by setting it back. Entry 10 + 0xFE8 is the i32 index of the slot loaded last (-1 none); deleting that slot sets it to -1.

## PS4

A decrypted PS4 export is a folder of files: userdata0000 to userdata0009 are the ten character slots, each the decrypted slot plaintext without the leading u32 size, and userdata0010 is the global entry. There are no MD5 checksums. The slot SteamID field is 0 on PS4.

## Slot header

| Offset | Field |
| --- | --- |
| 0x00 | u32 plaintext size after this field (0xC0000) |
| 0x04 | u32 version (0x62) |
| 0x0C | u32 play time, milliseconds |
| 0x10 - 0x60 | section directory, (u32 offset, u32 size) pairs |

| Pair at | Section |
| --- | --- |
| 0x10 | player data: gaitem table through to the event flags |
| 0x18 | player game data: gaitem table through the gesture list |
| 0x20 | not a section: (0x5C, u32 value) |
| 0x28, 0x30 | two small sections after 0x18, inside 0x10. 0x30 is [u32 0][u32 NG+ cycle] |
| 0x38 | event flags: u32 respawn point, then flag blocks |
| 0x40 | character death state (CHR block, below) |
| 0x48, 0x50, 0x58 | rest, back to back. SteamID is 0x6F into the 0x58 one |

Everything after the last section is stale buffer ignored by the game, which absorbs growth.

## Gaitem table

Starts 4 bytes into the player data section. 6144 entries. Entry k holds a handle whose low 16 bits are k, or 0 if unused. The game renumbers handles every save, so a handle is effectively a position.

- Unused, goods, rings: 8 bytes, u32 handle + u32 item id
- Weapons (0x8...) and armor (0x9...): 60 bytes. +0x08 durability, +0x0C unknown (0 on new items), +0x10 always 1, +0x14 five empty gem slots of (u32 0x80000000, u32 0)

Turning an 8-byte entry into a 60-byte one adds 52 bytes, which means growing sections 0x10 and 0x18 and shifting the rest. Orphaned weapon or armor entries get dropped by the game on its next save, so removing an item never needs the table shrunk.

0x1ADB0 (110000) is Fists, not a placeholder, and must not be overwritten.

## Weapon ids

item id = base + infusion x 100 + upgrade level. Gaitem +0x0C is not the upgrade level.

## Player block

Relative to the end of the gaitem table:

| Offset | Field |
| --- | --- |
| 0x10 | base max HP |
| 0x1C | base max FP |
| 0x2C | base max stamina |
| 0x34 | vigor, attunement, endurance, strength, dexterity, intelligence, faith, luck (8 x u32) |
| 0x5C | vitality |
| 0x60 | level |
| 0x64 | souls |
| 0x68 | soul memory |
| 0x78 | name, UTF-16LE, 16 chars + terminator |
| 0x9A | body type (u8), 1 Type A, 0 Type B |
| 0x9E | starting class (u8), CharaInitParam row 3000 + class |
| 0xA0 | u8, unknown (the load-screen directory keeps a copy) |
| 0xA3 | u8 highest weapon upgrade reached, used for matchmaking; +5-cap weapons count double. The game never lowers it |
| 0x1F0 | 22 equip slots, u32 inventory index or 0xFFFFFFFF |
| 0x248 | u32 1 or 3, then six u32 0-2 (unknown) |
| 0x264 | 22 item ids of the equip slots, type nibble cleared |
| 0x2BC | 22 handles of the equip slots (gaitem handle for weapons and armor, id with type nibble for rings and goods, 0 empty) |
| 0x318 | held inventory |

Level = stat sum - 89 for every class (CharaInitParam 3000-3009).

Equip slot order: L1, R1, L2, R2, L3, R3, arrows 1, bolts 1, arrows 2, bolts 2, two unknown slots, head, chest, hands, legs, one unknown slot, rings 1-4, covenant. An empty hand points at the Fists entry (110000); an empty armor slot at the bare armor entry 900000 + 1000 x piece.

## Equipment after the inventory

At held inventory + 0x8810:

- 14 x (u32 spell id, u32 0xFFFFFFFF) attuned spells, packed from the first, empty (0xFFFFFFFF, 0)
- s32 selected spell
- 10 x (u32 handle, u32 index position) quick items, empty (0, 0xFFFFFFFF)
- u32 unknown, then 6 more (handle, index) slots (Darksign, Black Separation Crystal, White Circlet on new characters)

Quick item records keep the handle from when the item was slotted. A second copy of the ids (with type nibble) follows the count-prefixed table after the inventory: 22 equip slots, 10 quick items and the 6 extra slots, then the FACE block.

## FACE block

"FACE", u32 version 3, u32 size 0xF4. Offsets from "FACE":

| Offset | Field |
| --- | --- |
| 0x0C | 9 x u32 part ids: face (unknown values 0/2/10/100), hair, pupil left, pupil right, brow, beard, accessory, tattoo, eyelash |
| 0x30 | 9 x RGBA u8 colors in the same order (skin first) |
| 0x54 | tattoo position X, position Y, angle, scale (u8 each) |
| 0x58 | 7 body scales: head, chest, abdomen, right arm, right leg, left arm, left leg |
| 0x72 | age, facial aesthetic, caricature geometry, caricature texture |
| 0x76 | 61 FaceGen symmetric shape controls |
| 0xB3 | 36 FaceGen symmetric texture controls |
| 0xD7 | 26 FaceGen asymmetric shape controls (no menu) |

Bytes 0x72 onward equal FaceParam bytes 47-175, so a base template (FaceParam 1000-1009 Type A, 2000-2009 Type B) is that FaceParam row copied in. The control order is the FaceGen SI set (si.ctl). The load-screen directory keeps a copy of every slot's FACE block and equip ids (see above); both have to be kept in step.

## Inventory

Held and storage share the layout:

- u32 count + 0x780 common entries. Held count is real items + 2, storage count is exact.
- u32 count + 0x80 key entries (goodsType 1, held only)
- u32 count + 0x80 third list, unused
- u32 last index

Entry is 16 bytes: u32 handle, u32 item id, u32 quantity, u32 index. Empty = handle 0 and item id 0xFFFFFFFF. Older saves use null placeholder entries instead of the 0xFFFFFFFF sentinel; both forms occur.

Index: low 12 bits are 0x80 + position for common items, position for key items. Stored items always have an index of at least 0x80 (they keep the held index when moved), and the storage box's last index field is 0x80 + the highest used position (0 when empty). A stored entry below 0x80 is invisible in game.

Stack caps: held items use EquipParamGoods maxNum (+0x36), the storage box uses maxRepNum (s16 at +0x6C). Ammo has no storage field; stored ammo goes up to 600. Equip slots and quick slots point at this. High 20 bits are a sort key, the param sortId (x100 for weapons and armor, plus weapon level).

Goods and ring handles are the item id with the type nibble swapped to 0xB / 0xA. They never have gaitem entries. Every new character has one goods entry with handle 0xB0FFFFFF; it must be preserved.

goodsType: 1 key item, 2 upgrade material, 5 spell.

After the held inventory: 8-byte (handle, index) quick/belt slots, a count-prefixed table of 8-byte records (its count is 0x118 after the inventory end), then 0x18C bytes after that table the storage box, then the gestures, then a count-prefixed list of visited region ids (PlayRegionParam ids in first-visit order; the game adds a region on arrival).

## Gestures

41 x (u16 value, u16 k) right after the storage box. k is the gesture id from the exe's table, value = 2 x (k + 1) + unlocked.

## NG+

Last u32 of section 0x30 is the cycle, 0 to 7. The u32 right after the section is something else: 1 on NG+7, 0 on NG; meaning unknown.

common.emevd event 700 sets lap flag 50 + cycle for NG to NG+5 and 56 for NG+6 and up. 57 and 58 are unused by any script and should be cleared.

## Event flags

1280-byte blocks, each 10 groups of 128 bytes, each group 1000 flags. Little-endian u32 words, lowest flag in the most significant bit. Block 0 is global flags 0-9999. Map flags (1AAB0000 to 1AAB9999) live in per-map blocks:

| Map key (flag // 10000) | Block | Area |
| --- | --- | --- |
| 1300 | 3 | High Wall of Lothric |
| 1301 | 4 | Lothric Castle |
| 1310 | 5 | Undead Settlement |
| 1320 | 7 | Archdragon Peak |
| 1330 | 9 | Road of Sacrifices, Farron Keep |
| 1341 | 11 | Grand Archives |
| 1350 | 12 | Cathedral of the Deep |
| 1370 | 15 | Irithyll, Anor Londo |
| 1380 | 16 | Catacombs, Smouldering Lake |
| 1390 | 17 | Irithyll Dungeon, Profaned Capital |
| 1400 | 18 | Cemetery of Ash, Firelink, Untended Graves |
| 1410 | 19 | Kiln of the First Flame |
| 1450 | 20 | Painted World of Ariandel |
| 1500 | 23 | Dreg Heap |
| 1510 | 24 | Ringed City |
| 1511 | 25 | Filianore's Rest |

Two more id ranges have their own blocks, placed at the block of map 1AAB plus an offset. The map-independent ids use a fixed block:

| Flags | Block | Map-independent ids |
| --- | --- | --- |
| 5AABxxxx, one-time item pickups (ItemLotParam getItemFlagId) | map block + 66 | 5000xxxx in block 67 |
| 7AABxxxx, talk and shop flags (ShopLineupParam eventFlag) | map block + 132 | 7000xxxx in block 133 |

NPC state block from base B: B+15 alive, B+16 / B+17 hostile, B+18 dead (common_func 20006000-2).

## Character death state (section 0x40)

[u32 0][u32 size], then a CHR block of that size: " RHC" magic, u32 version, then one record per map until a u32 0xFFFFFFFF:

- u32 map key, AA << 24 | BB << 16 for mAA_BB
- u32 unknown
- u32 bit count
- (count + 7) // 8 bytes of bits

Bit k is the k-th enemy part in that map's MSB, LSB first (byte k // 8, mask 1 << k % 8). A set bit means that character is dead and spawns dead on load, and its death event then sets the dead flag again. Reviving an NPC requires clearing both the bit and the flags. Andre is m40_00 bit 95, the Undead Settlement hag is m31_00 bit 158.


## Position and respawn

| Field | Where |
| --- | --- |
| map | u32 at slot offset 0x8, map key (AA << 24 \| BB << 16) of the map the character is in |
| JBO record | directly after the CHR block of section 0x40: u32 size, then that many bytes starting with " JBO"; map key of the position's coordinate frame at magic + 8. It differs from the slot map where two maps share a frame (Foot of the High Wall: map m31_00, JBO m30_00) |
| position | after the JBO record comes a u32 size and that many bytes; f32 x, y, z follow, at section 0x48 offset + 4. Facing angle (radians) at position + 0x14 |
| last point | u32 9 bytes before the end of section 0x10 (player data) |
| last point copy | u32 at section 0x58 + 0xA; a Homeward Bone returns here |
| respawn point | the u32 before the event flag blocks |

A bonfire warp writes the position, the last point (both copies) and the respawn point with the bonfire's spawn point entity. A map change also rewrites the JBO and CHR records with per-map content; a teleport to another map writes the slot map, the directory map and place, and leaves those records as they are.

The place id comes from the collision part under the bonfire object: MSB object part type data +8 is the collision's part index, and collision type data +0x24 is an s16 MapNameID (negative: same id, no area banner; -1: none). Without one the id is area x 100 + block x 10. Firelink Shrine has no collision link and stores 4005.

---

[← Save File Format](index.md)
