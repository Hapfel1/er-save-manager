# Dark Souls II: Scholar of the First Sin

DS2 splits each character over two entries: a profile entry with stats, inventory and equipment, and a large entry with world state that's mostly unmapped. Offsets below are inside the decrypted game data, after the u32 length prefix.

## Entries (23)

| Entry | What |
| --- | --- |
| 0 | global slot occupancy summary + load screen cache |
| 1-10 | profile per character: name, stats, souls, HP, NG+, inventory, equipment |
| 11-20 | large per-character entry (about 501 KB): bonfires, NPC state, boss kill records. Mostly unmapped |
| 21 | about 2 MB, zlib-compressed (8-byte size header) nested BND4 of the game's params and scripts (BossBattleParam, level costs, class stats). Not save state; some saves carry it without the .param files |
| 22 | about 13 KB, second load screen cache |

Entry 21 gets re-encrypted unchanged. Entries 11-20 only change on bonfire and NPC edits.

An entry whose MD5 does not match its IV and ciphertext may hold damaged data. Writing it back re-encrypted would give that data a valid checksum, so it is written back as stored unless its whole content is replaced (for example by importing a character into the slot).

## Profile entry

| Offset | Size | Field |
| --- | --- | --- |
| 0x20 | u16 each | vigor 0x20, endurance 0x22, vitality 0x24, attunement 0x26, strength 0x28, dexterity 0x2A, intelligence 0x2C, faith 0x2E, adaptability 0x30 |
| 0x38 | | level |
| 0x3C | u32 | souls held |
| 0x40 | u32 | soul memory (total) |
| 0x44 | u32 | soul memory this cycle |
| 0x48 | | HP |
| 0xE8 | 0xA4 | appearance block (below) |
| 0x188 | 0x7C | equipment block |
| 0x204 | 14 x u32 | attuned spells |
| 0x39C | 16 | position, second copy: f32 x, y, z, f32 1.0 |
| 0x3AC | 12 | facing: f32 sin(angle), 0, cos(angle) |
| 0x3BC | u32 | map id, second copy |
| 0x3C0 | 32 | name, UTF-16LE, at most 14 characters (the load screen caches hold 28 bytes) |
| 0x400 | u32 | starting class |
| 0x404 | u32 | NG cycle, 1-based (1 = first playthrough) |
| 0x183C | 20 | load position: u32 map id (AA << 24 \| BB << 16), f32 x, y, z, f32 angle (radians). Two u32 after it change with the position (unknown) |
| 0x1E2C - 0x10E1C | 16 each | inventory |
| 0x10E2D | u8 | selected attuned spell, 0xFF = none |
| 0x10E30 - 0x11DF0 | | key item list (keys and gestures) |
| 0x11E30 | u16 each | equipment index table |
| 0x11E94 | f32 | torch time left, seconds |

Soul memory: the game adds every soul gained to both 0x40 and 0x44, and 0x44 restarts on NG+. Souls lost on death count only in 0x44, and 0x44 gates the Shrine of Winter. Online matchmaking uses the total. Invariant on unedited characters: soul memory >= cost of leveling from class level to current level + souls held. On the first playthrough (NG cycle 1) 0x44 is never below 0x40. Level costs come from PlayerLevelUpSoulsParam, row N +0x8 = cost from N to N+1.

Starting class is PlayerStatusParam row / 10 - 1: Warrior 1, Knight 2, Bandit 4, Cleric 6, Sorcerer 7, Explorer 8, Swordsman 9, Deprived 10. Created but unused slots hold 10. The class row has u16 level at +0x4 and stats at +0x6 (vigor), +0xC (endurance), +0xE (attunement), +0x10 (vitality), +0x12 (strength), +0x14 (dex), +0x16 (int), +0x18 (faith), +0x1A (adaptability).

Appearance block (profile 0xE8, offsets in the block):

| Offset | Field |
| --- | --- |
| 0x00 | eye color, RGB u8 |
| 0x03 | hair color, RGB |
| 0x06 | eyebrow color, RGB |
| 0x09 | beard color, RGB |
| 0x0C | tattoo color, RGBA |
| 0x10 | 50 x s8 FaceGen symmetric shape |
| 0x42 | 30 x s8 FaceGen asymmetric shape (zero) |
| 0x60 | 50 x s8 FaceGen symmetric texture |
| 0x92 | body type |
| 0x94 | hairstyle (model number) |
| 0x95 | bits 0-3 tattoo (0xF none), bits 4-6 physique, bit 7 set |
| 0x96 | eyebrow |
| 0x98 | beard (0xFF none) |
| 0x99 | build (ChrEditParamBodyScale row) |

The game loads the character into the 0x183C map at that point, in any map; the large entry's records of the previously loaded map can stay as they are. Arriving at a bonfire places the character 1.1 units from the bonfire object, on the side opposite its facing, turned toward it (bonfire map from MapObjectBonfireParam, object position from MapObjectInstanceParam and the map MSB).

The game maps menu sliders to FaceGen coefficients through FaceEditParam, not one slider per byte. Entry 0 and entry 22 keep a copy of the block at name - 0x18A in every per-slot record.

## Inventory entry (16 bytes)

| Offset | Field |
| --- | --- |
| 0x0 | item id |
| 0x4 | flags. 0x100 = in the item box |
| 0x8 | quantity |
| 0xC | low byte upgrade level, next byte infusion index (weapons and armor) |

The highest upgrade level of a weapon is its WeaponReinforceParam row's max level. A row whose ReinforceCostParam row is 0 (no souls or material for +1) cannot be upgraded at a blacksmith, whatever its max level.

Box items share the list with carried items. When the game moves something to the box it empties the old slot and writes the item, flag set, after the last used entry. The freed slot is not reused.

## Equipment

Equipment block at profile 0x188, items by id, 0xFFFFFFFF = empty:

| Block offset | Slots |
| --- | --- |
| 0x04 | 6 weapons, left and right alternating. 3400000 = unarmed |
| 0x1C | 4 armor: head, chest, hands, legs. Armor param id = item id - 10000000. Bare: 11001100 to 11001103 |
| 0x2C | 2 x u32, always 0 |
| 0x34 | 4 ammo: arrows 1, arrows 2, bolts 1, bolts 2 |
| 0x44 | 4 rings |
| 0x54 | 10 belt items |
| 0x7C | 14 attuned spells, packed from the first |

The index table at 0x11E30 says which inventory entry each slot uses (u16 position, 0xFFFF empty): weapons R1, L1, R2, L2, R3, L3 (the reverse of the id block), then 4 armor, 4 rings, 4 ammo, 10 belt, 14 spells. Spells are index entries 28-41.

Profile 0x25C holds a u16 x 4 quantity cache of the ammo slots, 0x264 the arm style (1 one-handed, 3 two-handed right), 0x268 / 0x26C the active left / right weapon slot (0-2).

Attuned spells take one entry each regardless of slot cost (Affinity costs 3 and takes one entry). Slot cost is SpellParam +0xF0, slots per attunement level is PhysicalStatsPerLevelStatValuesParam +0x2. Black Witch Hat and the Southern Ritual Band +0/+1/+2 add attunement slots.

Entry 22 keeps a copy of every slot's equipment block for the load screen at 0xD0 + 496 x slot.

## Load screen caches

Entries 0 and 22 both hold a per-slot record. Entry 0: stride 496, active flag at 892, name (28 bytes) at 1286. Entry 22: name at 442. In both, u32 play time in seconds at name + 0x42 (the profile holds no copy), u16 level at name + 0x4A and u16 starting class at name + 0x4C. These need updating whenever the name, level or class changes. A character that has never been saved in the world has play time 0 and class 0 or 10 in these records; the game fills in the class together with the play time.

Each record is 496 bytes: entry 0 at 892 + 496 x slot, entry 22 at 48 + 496 x slot. A slot the game never created holds an all-zero record in both entries, and the first byte (the appearance block's first byte) is 0 only then. Offsets from the record start ("profile" is the slot's profile entry):

| Offset | Size | Content |
| --- | --- | --- |
| 0x000 | 0xA4 | appearance block, copy of profile 0xE8-0x18C |
| 0x0A4 | 0xB0 | entry 22: equipment and attuned spells, copy of profile 0x18C-0x23C. Entry 0: six u32 3400000, u32 11001100-11001103, 8 zero bytes, then 0xFF |
| 0x154 | 0x20 | copy of profile 0x23C-0x25C |
| 0x174 | 18 | 9 x u16 attributes, copy of profile 0x20-0x32 |
| 0x186 | 4 | u16 1, u16 6 |
| 0x18A | 28 | name, UTF-16LE |
| 0x1CC | 4 | u32 play time in seconds |
| 0x1D0 | 4 | u32 current map as the decimal number AABBCCDD of map id mAA_BB_CC_DD |
| 0x1D4 | 2 | u16 soul level |
| 0x1D6 | 2 | u16 starting class |
| 0x1D8 | 1 | copy of profile 0xBD |
| 0x1D9 | 1 | 13 |
| 0x1DA | 1 | copy of profile 0xE6 |
| 0x1DB | 1 | 2 |
| 0x1E4 | 4 | u32 0x000F01C0 |

## Large entry (11-20)

Everything here is found relative to the first bonfire id array (the anchor), an ascending u16 list of bonfire ids:

| Anchor offset | Content |
| --- | --- |
| +0x200 + index | lit state per bonfire, 0 or 1 |
| +0x300 + index | Bonfire Ascetics burned at that bonfire |
| +0x400 + 8 x index | u64 Ascetic mark: -5 after an Ascetic is used there, cleared by an NG+ transition. Meaning otherwise unknown |
| +0xC00 | last rested: u32 map id (MapObjectBonfireParam mapId), u32 bonfire id, u32 state (0 rested; never rested: m10_02, 0, state 2) |
| -0x15A0 + 8 | global event flags from 100000, MSB first |
| -0x7B4 + 4 x id | u32 global event values |
| -0x282A8 | 38 per-map records, stride 0xB10, same order in every slot: +0x0 u32 map id, u32 count, +0x10 256 x u16 generator ids, +0x210 256 x u8 kill count per GeneratorParam row, +0x310 256 x u32 item id and +0x710 256 x u32 state per generator row (enemy drops) |
| -0xBD0 | per-map flag blocks, 25 bytes (local flags 0-199) per map, in the order of the per-map records |

The bonfire arrays and the global flags and values have copies at +0x604C (and the bonfire arrays at +0xC054); the game writes all copies together. The flag copy covers only the first 428 bytes of the global flags (100000-103423); the bytes after it belong to other data (treasure tables) and must not be written as flags. The per-map flag area of the copy is not kept in step.

Only two flag stores exist: global flags 100000-119999 and the per-map blocks (local ids 0-199 of each map). 110000-119999 holds NPC talk state, 100 flags per NPC. Flag ids outside these ranges (7 and 8 digit map-scoped ids, 9 digit ids with a local part of 200 or more) are not saved.

## Objects and treasures

Item pickups, chests, doors and levers are not event flags. Each visited map has a block in a chain that follows the large entry's variable data, in first-visit order starting with m10_02, so it has to be found by scanning:

| Block offset | Content |
| --- | --- |
| +0x0 | u32 map id |
| +0x4 | u32 count |
| +0x8 | 192 x (u32 MSB instance id, u32 object state) |
| +0x608 | 192 x u32 treasure instance id |
| +0x908 | 192 x u32 treasure state |

The game also keeps a live object list and a live treasure list for the maps loaded at save time; a write has to change every copy. Live object list: u32 map count, then per map u32 map id, u32 n and n x 16-byte records with the state in byte 2 of the second u32 and instance id x 4 (type in bits 29-31) in the third.

- Instance id = MSB part instance (AA x 10^6 + BB x 10^4 + local). Treasure instance id = ItemLotParam2_Other row id.
- Object state is the low byte: ground item glows 10, chests 20 closed and 80 opened, doors and levers usually 10 closed and 30 open. A door the game opens through an event needs its event flag and object state 30.
- Treasure state: bits 0-9 lot mask m, bits 10-19 items still there, bit 20 registered, bit 24 taken. Untaken = 0x100000 | m | m << 10, taken = 0x1100000 | m. Opening a chest only sets the object state and registers the treasure untaken.
- The treasure lists of maps the character has not entered are uninitialized memory; the object lists are filled for every map.

Shown bonfire intensity = Ascetics burned + 1 + NG cycle, capped at 8. An NG+ transition unlights every bonfire, clears boss values, once flags, map flags and the Ascetic marks, and keeps the Ascetic counts.

NPC state is global event flags: hostile 103500 + 10 x b to + 9 and dead 104000 + 10 x b to + 9 for NPC block b, plus per-location variants. The blocks are not byte aligned. A killed NPC also has a kill count on its generator in the per-map record; reviving clears the flags and those counts. The copy at +0x604C does not mirror this flag range.

## Boss state

BossBattleParam (in entry 21) names every boss record:

| Field | Storage |
| --- | --- |
| killedEventId | map flag, set on the kill |
| onceKilledEventId | global flag, "ever defeated" |
| bonfireEventValueId | global event value, the defeat count |
| bonfireId | u16 at row +0x3C, the bonfire the fight belongs to |

A kill raises the defeat count, sets the once flag and the map flag, and raises the map entity kill counts. Burning an Ascetic clears the boss's map flag and the map entity kill counts and keeps the count and once flag, which respawns the boss. The Ascetic can only be used when the defeat count is at least 1: a boss with the once flag set and a count of 0 (for example after being killed in another player's world) blocks it. Clearing the killedEventId map flag alone also respawns the boss.

The records of one boss are inconsistent when any of these holds:

- the two copies of the defeat count, or of the once flag, differ
- defeat count above 0 with the once flag clear, or the once flag set with a count of 0
- map flag set (boss gone from the arena) with a defeat count of 0
- map flag clear (boss in the arena) while the per-map record of the fight's boss or one of its enemies holds a kill count, or an item id (+0x310) without a kill count. Such an enemy does not spawn and its health stays on the fight's health bar; a boss whose generator starts on a flag set during the fight never appears

A full kill writes defeat count >= 1 and the once flag in both copies, and kill count 1 on the fight's rows of the per-map record (with the map flag set and a kill count of 0, the boss stands in the arena with no health bar and no fog gate); a boss in its arena needs the kill counts, item ids and states of its fight's generator rows cleared. A fight's generators include the boss, the enemies of its genEventGroupIds and the minions started by the fight's own event scripts.

Some fights include generators with a GeneratorParam maxRespawnNum (enemies that spawn a limited number of times, for example the Congregation). An Ascetic resets their kill counts in the per-map record; a respawn that only clears the map flag leaves them counted as killed, so they never spawn and their health stays on the fight's health bar.


---

[← Save File Format](index.md)
