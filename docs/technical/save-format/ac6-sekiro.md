# Armored Core VI and Sekiro

Only SteamID patching is supported for these two.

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


---

[← Save File Format](index.md)
