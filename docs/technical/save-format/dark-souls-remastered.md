# Dark Souls Remastered

DSR uses fixed-size slots and a fixed-offset player block. The exceptions are the event flags, which sit after variable-length data, and bonfires, which are not flags.

## File

The whole file is 0x4204D0 bytes.

| File offset | What |
| --- | --- |
| 0x0000 | "BND4" |
| 0x000C | u32 entry count, 11 |
| 0x0010 | u64 header size 0x40 |
| 0x0018 | 8-byte version string |
| 0x0020 | u64 entry record size 0x20 |
| 0x0040 | 11 entries of 0x20 |
| 0x01A0 | UTF-16 names USER_DATA000 to USER_DATA010 |
| 0x02C0 | 11 slots of 0x60030 |

Slot: 16-byte IV, then 0x60020 bytes of ciphertext. The IV is also the integrity check, md5(ciphertext) has to equal it. On write, the slot is re-encrypted with the old IV and md5(new ciphertext) is stored as the new IV.

Slots 0-9 are characters, slot 10 is system/profile and holds the character select directory. As in DS3, it has to be kept in sync on every character operation. A character slot is empty when decrypted bytes 0x20 to 0x90 are all zero.

### Consoles

PS4 and Xbox saves are a folder of 11 files, `userdata0000` to `userdata0009` (characters, 0x60030 bytes) and `userdata0010` (system, 0x160040 bytes). Each file is a 16-byte IV followed by AES-128-CBC ciphertext.

| | PS4 | Xbox |
| --- | --- | --- |
| Key | `20EC4B7519C2BD15E70C1EE4B204B8CB` | same as PC |
| Plaintext | u32 data size, data, 12 bytes of padding (0x0C) | u32 data size + 0x10, data, md5(data), 12 bytes of padding (0x0C) |
| End of file | md5(IV + ciphertext) | nothing after the ciphertext |

The data is the same on both. A character's IV, data size and data line up with the decrypted PC slot. The system data has a 0x2000-byte key config block at file offset 0x28 that the PC lacks; what follows sits 0x2000 bytes later than on PC, up to 0x60010.

## Character data (decrypted)

| Offset | Size | Field |
| --- | --- | --- |
| 0x0018 | 4 | map id, AA << 24 \| BB << 16; the game loads this map |
| 0x001C | 4 | play time, milliseconds |
| 0x0074 | 4 | current HP |
| 0x0078 | 4 | max HP with equipment |
| 0x007C | 4 | base max HP from vitality |
| 0x0090 | 4 | current stamina |
| 0x0094 | 4 | max stamina |
| 0x0098 | 4 | base max stamina |
| 0x00A0 | 1 each, 8 apart | vitality, attunement, endurance, strength, dexterity, intelligence, faith (0xA0 to 0xD0) |
| 0x00E4 | 1 | humanity |
| 0x00E8 | 1 | resistance |
| 0x00F0 | 2 | level |
| 0x00F4 | 4 | souls |
| 0x0108 | 34 | name, UTF-16LE |
| 0x012A | 1 | body type, 0 = Type B, 1 = Type A |
| 0x012E | 1 | starting class, CharaInitParam row 2000 + class (resistance = baseDurability, intelligence = baseMag, attunement = baseWil) |
| 0x012F | 1 | physique, menu order (4 = Very Large) |
| 0x0130 | 1 | starting gift, CharaInitParam row 2400 + gift: None, Divine Blessing, Black Firebomb, Twin Humanities, Binoculars, Pendant, Master Key, Tiny Being's Ring, Old Witch's Ring |
| 0x014D | 7 x 1 | covenant offering counts: Warrior of Sunlight, Darkwraith, Path of the Dragon, Gravelord Servant, Forest Hunter, Darkmoon Blade, Chaos Servant. Ranks at 10, 30 and 80 (Forest Hunter none) |
| 0x0173 | 1 | covenant |
| 0x0174 | 1 | face type |
| 0x0175 | 1 | hairstyle |
| 0x0176 | 1 | hair and eye color preset (MenuColorTableParam 36901-36910) |
| 0x0179 | 1 | highest weapon upgrade, used for matchmaking |
| 0x018C | 34 | name, second copy |
| 0x02A8 | 20 x 4 | equip slots as inventory indexes, 0xFFFFFFFF = empty |
| 0x0314 | 20 x 4 | same slots as cached item ids |
| 0x0364 | 4 | held common entry count |
| 0x0368 | 4 | key entry count |
| 0x0370 | 2048 x 28 | inventory |
| 0xE370 | 4 | highest used inventory slot |
| 0xE374 | 12 x 8 | attuned spells (u32 spell id, u32 uses), packed, empty (0xFFFFFFFF, 0) |
| 0xE3D4 | 4 | s32 selected spell record |
| 0xE414 | 16 | hair color, RGBA f32 |
| 0xE424 | 16 | eye color, RGBA f32 |
| 0xE434 | 100 | face: FaceGenParam faceGeoData00-49 then faceTexData00-49, 128 = mean |

Equip slot order: left hand 1, right hand 1, left hand 2, right hand 2, arrows 1, bolts 1, arrows 2, bolts 2, head, chest, hands, legs, hair (index always -1, id = 1000 (Type A) or 3000 (Type B) + 100 x hairstyle; the game draws this id, not the hairstyle byte), rings 1-2, quick items 1-5. An empty hand points at the bare hand entry (weapon 900000); an empty armor slot at a bare armor entry 900000 + 1000 x piece, which the game creates on the first unequip.

Attuned spell uses = 3 x the spell's Magic maxQuantity.

The NG+ cycle is the u32 at event flag base - 0xC13, followed by an equal u32.

The load-screen directory entry caches the 20 equip ids at entry + 0x14C, hair RGBA at + 0x88, eye RGBA at + 0x98 and the face at + 0xA8.

The equipment item id cache has to be updated together with the inventory when an equipped weapon is upgraded or infused. The held and key entry counts have to follow every add and remove.

Level gets recomputed from the class base stats whenever a stat changes.

## Inventory item (28 bytes)

| Offset | Field |
| --- | --- |
| 0x00 | category, big-endian u32 / 16: 0 weapon/shield, 2 ring, 4 goods (consumables, ammo, spells, keys, materials) |
| 0x04 | item id. Weapons: base + infusion x 100 + level |
| 0x08 | quantity |
| 0x0C | order: (sort key << 12) \| slot |
| 0x10 | exists: 1 occupied, 0 or 0xFFFFFFFF empty |
| 0x14 | durability (crystal = base / 10) |
| 0x18 | unknown |

Infusions: 0 normal, 1 crystal, 2 lightning, 3 raw, 4 magic, 5 enchanted, 6 divine, 7 occult, 8 fire, 9 chaos.

Sort key is sortId x 100 + level for weapons and armor, plain sortId for everything else. Upgrading in game keeps the old key. Key items (goodsType 1) sit in slots 0-63, everything else in 64-2047.

## Event flags

The flag array sits after a variable-length run of records, so it moves per character (0x1F1D1 on a fresh character, 0x1F2F5 on a level 76 one). To find it, search 0x1E5BE to 0x205BE for the one record matching FF FF FF FF ?? ?? ?? 00 00 08. The array starts 0xD bytes after the match.

The layout is the same as DS1 keeps it in memory (DS-Gadget). Flag id GAAASNNN is group, area, section, number:

- byte = group_base[G] + area_index x 0x500 + S x 128 + (N // 32) x 4
- that's a little-endian u32 with flag N % 32 = 0 in the top bit

| Group | Base |
| --- | --- |
| 0 | 0x00000 |
| 1 | 0x00500 |
| 5 | 0x05F00 |
| 6 | 0x0B900 |
| 7 | 0x11300 |

Area index: 0 to 0, 100 to 1, 101 to 2, 102 to 3, 110 to 4, 120 to 5, 121 to 6, 130 to 7, 131 to 8, 132 to 9, 140 to 10, 141 to 11, 150 to 12, 151 to 13, 160 to 14, 170 to 15, 180 to 16, 181 to 17

NPCs: each NPC has a state range plus dead and hostile flags, pulled from the map emevd death events (HP ratio 0, then clear the batch and set dead) and the hostility templates. A dead NPC also has its enemy part bit set in the CHR block (" RHC" after the flags, same record layout as DS3), and a finished death event instance (completion flag = template id + slot) makes the NPC a lootable corpse on every load. Reviving needs the state flags, the CHR bit and those completion flags cleared.

Bosses: common.emevd event 970 is the boss reward event, one instance per boss defeat flag. Boss defeat flags reset on NG+. Flag 0 is never set by an event; it blocks item pickups when set.

## Bonfires

Not event flags. Each visited map has object records, and a bonfire record is 20 bytes: u32 0x0B, u32 bonfire entity id, u32 kindle value (0 unlit, 10 lit, 20 / 30 / 40 kindled), then state bytes. Lighting the Asylum cell bonfire (entity 1811960) changes it from 0 to 10. A bonfire in an unvisited map has no record and cannot be lit.

The bonfire list comes from the emevd Register Bonfire entities, named by map place name + ordinal.


## Position and respawn

| Field | Where |
| --- | --- |
| position | " JBO" magic (once in the slot), u32 size at magic - 4; f32 x, y, z at magic + size, facing angle (radians) at + 0x14 |
| respawn point | u32 4 bytes into the event flag record match (flag array - 0xD + 4) |
| respawn copy | u32 6 bytes after the end of the last section (section table entry at 0x68: u32 offset from 0x14, u32 size), followed by FF FF FF FF |
| load screen | directory entry + 0x58: u32 map id, u32 place name id (PlaceName FMG) |

Resting at a bonfire sets both respawn copies to the bonfire entity + 1000 (its spawn point). The game loads the 0x18 map whatever maps the CHR and JBO blocks list, so a move to another map writes 0x18, the position and the load-screen entry and leaves those blocks as they are.

The Lordvessel placed at Firelink is flag 11800100, with 710 and the Kingseeker Frampt state 1644.

---

[← Save File Format](index.md)
