# Armored Core VI and Sekiro

AC6 supports SteamID patching. Sekiro supports SteamID patching, character slot operations and inventory editing.

## AC6 (AC60000.sl2)

Encrypted BND4, same scheme as Nightreign but its own key: IV is the first 16 bytes of each entry, and the decrypted data ends with an MD5 of decrypted[4 : len-28] at len-28, then 12 bytes of padding. Inside, data is split into named sections with a 32-byte header (16-byte null-padded ASCII name + 16 bytes of metadata). The SteamID is the data of a section whose name starts with "Steam" and whose data is exactly 8 bytes. After patching, the MD5 is recomputed and the entry re-encrypted with the same IV.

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
