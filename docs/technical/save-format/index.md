# Save File Format

Save file formats read and written by ER Save Manager. This page covers what the games share: the
container, encryption, checksums, SteamIDs and the rules for writing a save. Each game has its own page:

| Game | File | Page |
|---|---|---|
| Elden Ring | `ER0000.sl2` | [Elden Ring](elden-ring.md) |
| Elden Ring Nightreign | `NR0000.sl2` | [Nightreign](nightreign.md) |
| Dark Souls III | `DS30000.sl2` | [Dark Souls III](dark-souls-3.md) |
| Dark Souls Remastered | `DRAKS0005.sl2` | [Dark Souls Remastered](dark-souls-remastered.md) |
| Dark Souls II: Scholar of the First Sin | `DS2SOFS0000.sl2` | [Dark Souls II](dark-souls-2.md) |
| Armored Core VI | `AC60000.sl2` | [Armored Core VI and Sekiro](ac6-sekiro.md) |
| Sekiro | `S0000.sl2` | [Armored Core VI and Sekiro](ac6-sekiro.md) |

## Conventions

- All values are little-endian unless stated otherwise.
- Slot offsets are relative to the start of the decrypted character data, after any checksum or IV. File
  offsets are called out as such.
- Many structures are variable length (inventories, gaitem maps, region lists), so a fixed offset is only
  valid up to the first variable field. Positions past that point are tracked at parse time, never
  hardcoded.
- Fields that are not understood are marked unknown.

## Containers, encryption and checksums

Every game uses FromSoftware's BND4 archive as the outer file. What changes per game is whether the entries
are encrypted and how the integrity check works.

| Game | File | Entries | Encryption | Integrity check |
|---|---|---|---|---|
| Elden Ring | ER0000.sl2 | 10 slots + USER_DATA_10 + USER_DATA_11 | none | MD5 of each 0x280000 slot, the 0x60000 USER_DATA_10 and the 0x240010 USER_DATA_11, stored in front of it (PC only) |
| Nightreign | NR0000.sl2 | 14 | AES-128-CBC, IV is the first 16 bytes of the entry | MD5 of decrypted[4 : len-28], stored at decrypted[len-28 : len-12] |
| Dark Souls III | DS30000.sl2 | 11 (0-9 characters, 10 global) | AES-128-CBC, PKCS7 | MD5 of (IV + ciphertext) in front of the IV |
| Dark Souls Remastered | DRAKS0005.sl2 | 11 (0-9 characters, 10 profile) | AES-128-CBC, fixed key | the IV doubles as MD5 of the ciphertext |
| Dark Souls II SotFS | DS2SOFS0000.sl2 | 23 | AES-128-CBC | MD5 of (IV + ciphertext) in front of the IV |
| Armored Core VI | AC60000.sl2 | per game | AES-128-CBC, IV is the first 16 bytes | MD5 near the end of the decrypted entry, as in Nightreign |
| Sekiro | S0000.sl2 | 10 slots + settings | none | MD5 per slot (0x100000) and settings block (0x60000) |

### BND4 header

| Offset | Type | Field |
|---|---|---|
| 0x00 | char[4] | `BND4` |
| 0x0C | uint32 | entry count |
| 0x10 | uint64 | header size (0x40) |
| 0x40 | | entry table, 0x20 bytes per entry |

Entry record:

| Offset | Type | Field |
|---|---|---|
| 0x00 | uint32 | flags: 0x50 (Nightreign writes 0x40) |
| 0x04 | int32 | -1 |
| 0x08 | uint64 | entry size in the file |
| 0x10 | uint32 | absolute file offset of the entry data |
| 0x14 | uint32 | file offset of the UTF-16 name (`USER_DATA000` and so on) |
| 0x18 | uint64 | 0 |

The table is never rewritten: encrypted entries keep their size because the plaintext length does not
change, so the original offsets stay valid. The Elden Ring page lists the
[full header](elden-ring.md#file-layout) of an unencrypted save.

### AES keys

All games with encryption use AES-128-CBC with public keys:

| Game | Key (hex) |
|---|---|
| Dark Souls III | FD464D695E69A39A10E319A7ACE8B7FA |
| Dark Souls Remastered | 0123456789ABCDEFFEDCBA9876543210 |
| Dark Souls II SotFS | 599F9B699640A55236EE2D70835EC744 |
| Nightreign | 18F6326605BD178A5524523AC0A0C609 |
| Armored Core VI | B156879F134897987005C48700AEF879 |

Encrypted entries are written by re-encrypting with the original IV, then recomputing the MD5. Padding
differs per game:

- Dark Souls III: plain PKCS7.
- Dark Souls II: the plaintext starts with a uint32 length N, followed by N bytes of data and padding up to
  16 bytes (pad byte = pad length, none if already aligned).
- Nightreign and Armored Core VI: the MD5 and 12 bytes of 0x0C padding are inside the plaintext.

### Console saves

PS4 and PS5 saves have to be decrypted on the console and exported as `memory.dat` first. The layouts per
game are on the game pages: [Elden Ring](elden-ring.md#playstation),
[Nightreign](nightreign.md#entries), [Dark Souls III](dark-souls-3.md#ps4).

## SteamID

SteamIDs are Steam64 (range 0x0110000100000000 to 0x01100001FFFFFFFF) unless noted.

| Game | Location |
|---|---|
| Elden Ring | uint64 in USER_DATA_10 at +0x4 (after the uint32 version), and a uint64 near the end of each slot right after BaseVersion. Every valid Steam64 has the same upper 4 bytes, so a byte scan for `01 00 10 01` finds every copy |
| Nightreign | uint64 at entry 10 +0x8, and a copy in each slot after the slot's time of day and base version (same tail as Elden Ring). 0 on PlayStation |
| Dark Souls III | Steam32 (Steam64 minus 0x0110000100000000). Global entry 10 at +0x8, and in each character slot at (uint32 at slot +0x58) + 0x6F, which is 0x6F into the last section of the section directory |
| Dark Souls II | Steam64 at no fixed offset; found by scanning the decrypted entries |
| Dark Souls Remastered | none in the file; the account is the save folder name |
| Sekiro | Steam64 at file 0x34164 in slot 0 (and the same spot in every slot block of 0x100010), and at file 0xA003D4 in the settings block |
| Armored Core VI | the data of a 16-byte named section starting with `Steam` whose data is exactly 8 bytes, found by scanning each decrypted entry |

## Write safety

- Atomic writes only: write to a `.tmp` file next to the save, then rename it over the save, so an
  interrupted write leaves the old save intact.
- Track every offset from the parse. The variable-length structures (Elden Ring gaitem map, Dark Souls III
  section directory, Dark Souls Remastered flag array) make computed offsets wrong as soon as one character
  differs from another.
- An Elden Ring slot is never rebuilt from parsed fields as a fallback. On a clean parse it changes nothing,
  on a misparsed slot (a torn field area, for example) it destroys data.
- Round-trip test: parse, write back without changes, compare. Byte-identical output means the parser
  loses nothing.
- Checksums are recalculated last, after every edit is done.
- Every write is preceded by a backup (automatic in the editor).

The Elden Ring page lists the [slot write rules](elden-ring.md#writing-a-save) and the
[corruption the fixer repairs](elden-ring.md#known-corruption).

---

[← Back to Home](../../index.md)
