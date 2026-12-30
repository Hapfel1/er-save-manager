# Elden Ring Nightreign

NR is an encrypted BND4 with 14 entries. It borrows a lot from ER (gaitem style handles, acquisition ids) but the slot is much simpler. The main editable data is relics and the chalice loadouts.

## Entries

| Entry | What |
| --- | --- |
| 0-9 | character slots |
| 10 | global profile: SteamID, Deep of Night, per-hero profiles |
| 11 | match history / leaderboard data, about 2.3 MB |
| 12 | regulation / params, about 4 MB |
| 13 | more game data, about 2 MB, unmapped |

Each entry is IV (16 bytes) + ciphertext. Decrypted, the last 28 bytes are the MD5 of decrypted[4 : len-28] followed by 12 bytes of 0x0C.

An entry whose stored bytes are all zero, IV included, is wiped: it holds no data, and decrypting and re-encrypting it would give zero-IV garbage a valid checksum, so it is written back as stored. Only an older copy of the file restores it. Bytes past the end of the last entry are not part of the save.

PlayStation saves (memory.dat, 0x12A00A0 bytes) are not encrypted: a 0x80-byte header (magic 4B 01 34 1B, then (u32 index, 7F 7F 7F 7F) pairs, no sizes), followed by every entry's decrypted[4 : len-28] back to back. Entry sizes are the PC sizes minus the IV, the 4 leading bytes and the checksum tail, so the PC slot offsets apply unchanged.

## Character slot

Slot header: u32 0x00100010, u32 data size, 8 unknown bytes. Item states start at +0x14.

Item states: 5120 variable-size records, (u32 handle, u32 item id) plus extra data by type. Slots 0-83 are reserved by the game and left alone.

| Handle prefix | Kind | Size |
| --- | --- | --- |
| 0 | empty | 8 |
| 0x8 | weapon | 88 |
| 0x9 | armor | 16 |
| 0xB | goods | 8 |
| 0xC | relic | 80 |

Relic state (80 bytes):

| Offset | Field |
| --- | --- |
| 0x00 | handle |
| 0x04 | item id, 0x80000000 \| real id |
| 0x08 | same as item id |
| 0x0C | 0xFFFFFFFF |
| 0x10, 0x14, 0x18 | effects 1-3 (AttachEffect id or 0xFFFFFFFF) |
| 0x1C | 28 fixed bytes |
| 0x38, 0x3C, 0x40 | curses 1-3 |
| 0x44 | 0xFFFFFFFF |
| 0x48 | 8 zero bytes |

Relic rules come from the game params. EquipParamAntique names one AttachEffectTableParam table per effect slot; a table lists the effects that slot can roll (weight 0 = cannot roll).

- Normal relics: one effect per slot table, no curses. A fixed relic (boss and event relics) has single-effect tables, so its effects never change.
- Deep relics: one effect per slot from the deep pools A (2000000, the effect needs a curse), B (2100000) and C (2200000). An effect from pool A carries a curse from 3000000 in the same row, any other effect carries none. No curse appears twice.
- All relics: no effect twice, and no two effects that share an AttachEffectParam compatibilityId other than -1. Hero-specific effects all share one, so a relic holds at most one of them.

The game stores effects sorted by (overrideEffectId, effectId), each deep curse kept in its effect's row. Pool contents change between game versions.

Everything after the item states is relative to where they end (call it S):

- S + 0x94: name, UTF-16LE, max 16 chars
- name - 64: Sigs (Marks of Night), u32
- name + 52: Murk, u32
- name + 0x50: online character id, u32. The server keeps one Deep of Night rank per id and account. 0 until the first online login, then the server writes the next free id; it also replaces an id the account never had. Two slots with the same id share a rank.
- name + 0x5B8: u32 count, then 3065 inventory entries of 14 bytes: u32 handle, u32 amount, u32 acquisition id, u8 favorite, u8 new
- entries end (E) + 0x6A: next acquisition id, always max(acquisition id) + 1
- E + 0x11A: gesture list, 64 x u32
- E + 0x21A: chalice / relic loadout chunk

Gesture list: one value per GestureParam row in param order, row id * 4 + 1 when owned, row id * 4 when not. Bit 1 is set on some gestures, meaning unknown. Unused values are 0xFFFFFFFF.

Garbs (goods 40000-40960) and unlocked chalices (AntiqueStandParam goodsId) are inventory entries: handle 0xB0000000 | goods id, amount 1, no item state. Starting chalices have no entry. Items sold at the Small Jar Bazaar also have the event flag ShopLineupParam eventFlag_forStock, set together with the entry or gesture.

## Chalice loadout chunk

| Offset | Field |
| --- | --- |
| 0x00 | u16 chunk id 0x00C2 |
| 0x02 | u16 version 3 |
| 0x04 | u32 payload size, 0x2C00 |
| 0x08 | u16 3 |
| 0x0A | u16 hero count, 10 |
| 0x0C | u16 universal vessel count, 4 (the 19xxx vessels any hero can use) |
| 0x0E | u16 hero vessel count, 70 (7 per hero) |
| 0x10 | u16 preset count, 100 |
| 0x14 | hero blocks |

Hero block, 8 + universal count x 28 bytes: u8 hero type, u8 current preset index (0xFF none), 2 pad, u32 current vessel id, then the universal vessels.

Vessel, 28 bytes: u32 vessel id + 6 x u32 relic handles. Slots 0-2 take normal relics, 3-5 deep relics, 0 = empty. A relic's colour has to match the slot colour, except colour 4 which takes anything.

After the hero blocks come the 70 hero vessels, then zero padding so the presets start 8-byte aligned (4 bytes in the base game layout), then 100 presets of 80 bytes:

| Offset | Field |
| --- | --- |
| 0x00 | u8 1 = used, 0 = empty |
| 0x01 | u8 hero id |
| 0x03 | u8 recency rank, 0 = newest, dense 0..n-1 |
| 0x04 | name, UTF-16LE, 18 chars |
| 0x2C | u32 vessel id |
| 0x30 | 6 x u32 relics |
| 0x48 | u64 Windows FILETIME, local time |

Empty presets are all zero except vessel id = 0xFFFFFFFF. Used presets are always packed from index 0 with no gaps.

The chunk size is fixed. The base game uses 11176 of the 11264 bytes, leaving 88 spare bytes. Every extra hero vessel takes 28 bytes and every extra universal vessel 10 x 28:

- +3 hero vessels: 11256 bytes, loads fine
- +4 hero vessels: 11288 bytes, crashes before loading
- +1 universal vessel: 11456 bytes. The game still writes the 97 presets that fit but loads none of them. The presets remain in the file.

Extra hero vessels are appended to the hero vessel list even when they have 19xxx ids.

## Global profile (entry 10)

| Offset | Field |
| --- | --- |
| 0x0000 | u32 0x00060010 |
| 0x0004 | u32 0x12F |
| 0x0008 | SteamID (u64) |
| 0x1330 | Deep of Night rank |
| 0x1334 | max rank reached |
| 0x133C | rank points |
| 0x1358 | nightlords cleared |
| 0x1360 | 16 boss records of 16 bytes: u16 best score, pad, u16 cleared score, pad, u32 attempts, u32. 0xFFFF = never tried |
| 0x1460 | total expeditions |
| 0x1950 | 10 hero profiles, 0x290 apart (Wylder, Guardian, Ironeye, Duchess, Raider, Revenant, Recluse, Executor, Scholar, Undertaker) |

Hero profile: +0x08 active flag, +0x12 hero name (UTF-16LE, 15 chars), +0x38 runs with this hero, +0x3C last played, +0x48 "FACE" magic, +0x4C appearance count (4), +0x50 entry size (0x120), +0x54 appearance slots.


---

[← Save File Format](index.md)
