"""Character face from and to an appearance preset.

Applying a saved appearance at a mirror copies the preset's FACE block into
the slot FaceData and into the slot's ProfileSummary entry. Everything else
stays: the FaceData marker and override trailer, the padding after the
FACE block in both copies, and, unless asked for, the body type in
PlayerGameData (a mirror leaves a Type B character Type B under a Type A
preset). The profile's body type follows PlayerGameData on the next write.

A preset stores the FACE block from its magic up to 0x118 bytes; the
remaining 8 bytes of the 0x120 block are padding the preset slot has no
room for.
"""

from __future__ import annotations

import struct
from io import BytesIO
from typing import TYPE_CHECKING

from er_save_manager.parser.character_presets import FacePreset

if TYPE_CHECKING:
    from er_save_manager.parser.save import Save

PRESET_SIZE = 0x130
# Preset: 0x14 header, i32 marker, then the FACE block
_PRESET_FACE = 0x18
_PRESET_USED = 0x8
# 1 = Type B, the inverse of PlayerGameData's body type byte
_PRESET_BODY_TYPE = 0x9
FACE_SIZE = PRESET_SIZE - _PRESET_FACE

# Slot FaceData and the profile copy: i32 marker, then the FACE block
_FACE = 0x4
_PROFILE_FACE = 0x36
# Slot FaceData override trailer
_OVERRIDE_ENABLED = (0x125, 0x126)
_OVERRIDE_ID = (0x127, 0x12B)


def preset_face(preset: FacePreset) -> bytes:
    """The FACE bytes a preset holds, from the magic on."""
    buf = BytesIO()
    preset.write(buf)
    data = buf.getvalue()
    if len(data) != PRESET_SIZE:
        raise ValueError(f"preset serialized to {len(data):#x} bytes")
    return data[_PRESET_FACE:]


def slot_face(save: Save, slot_idx: int) -> bytes:
    """The FACE bytes of a character's slot FaceData, preset length."""
    raw = save.character_slots[slot_idx].face_data.raw_data
    return bytes(raw[_FACE : _FACE + FACE_SIZE])


def preset_from_slot(save: Save, slot_idx: int) -> FacePreset:
    """A preset holding the character's own face and body type.

    The face comes from the slot FaceData, which holds no eye or mark
    override; the profile copy has them drawn in.
    """
    face = save.character_slots[slot_idx].face_data.raw_data
    if face[_FACE : _FACE + 4] != b"FACE":
        raise ValueError("the character has no face data")
    header = bytearray(0x14)
    header[_PRESET_USED] = 1
    header[_PRESET_BODY_TYPE] = int(
        save.character_slots[slot_idx].player_game_data.gender == 0
    )
    data = bytes(header) + struct.pack("<i", -1) + slot_face(save, slot_idx)
    return FacePreset.read(BytesIO(data))


def _profile_offset(save: Save, slot_idx: int) -> int | None:
    from er_save_manager.parser.profile_sync import PROFILE_SIZE
    from er_save_manager.transfer.character_ops import CharacterOperations

    if not save.user_data_10_parsed:
        return None
    _, base = CharacterOperations.get_profile_summary_offsets(save)
    return base + slot_idx * PROFILE_SIZE + _PROFILE_FACE


def _set_body_type(save: Save, slot_idx: int, body_type: int) -> None:
    slot = save.character_slots[slot_idx]
    char = slot.player_game_data
    if char.gender == body_type:
        return
    char.gender = body_type
    buf = BytesIO()
    char.write(buf)
    data = buf.getvalue()
    off = slot.player_game_data_offset
    save._raw_data[off : off + len(data)] = data


def _override_shown(face: bytes) -> bool:
    """True when an override changes the face the load screen draws."""
    return any(
        face[enabled] and struct.unpack_from("<i", face, oid)[0] != -1
        for enabled, oid in zip(_OVERRIDE_ENABLED, _OVERRIDE_ID, strict=True)
    )


def apply_preset(
    save: Save, slot_idx: int, preset: FacePreset, body_type: bool = False
) -> None:
    """Write the preset's face onto the character, as the mirror does;
    body_type also gives the character the preset's body type."""
    if preset.is_empty():
        raise ValueError("the preset is empty")
    new = preset_face(preset)
    if new[:4] != b"FACE":
        raise ValueError("the preset has no face data")
    slot = save.character_slots[slot_idx]
    old_slot = bytes(slot.face_data.raw_data)
    if old_slot[_FACE : _FACE + 4] != b"FACE":
        raise ValueError("the character has no face data")
    if isinstance(save._raw_data, bytes):
        save._raw_data = bytearray(save._raw_data)

    if body_type:
        _set_body_type(save, slot_idx, preset.get_body_type())

    face = bytearray(old_slot)
    face[_FACE : _FACE + FACE_SIZE] = new
    off = slot.data_start + slot.face_data_offset
    save._raw_data[off : off + len(face)] = face
    slot.face_data.raw_data = bytes(face)

    off = _profile_offset(save, slot_idx)
    if off is None:
        return
    start = off + _FACE
    old_profile = bytes(save._raw_data[start : start + FACE_SIZE])
    if old_profile[:4] != b"FACE":
        return
    profile = bytearray(new)
    if _override_shown(old_slot):
        # The profile copy draws the active overrides over the slot face;
        # bytes where it differed from the slot keep the override value
        old = old_slot[_FACE : _FACE + FACE_SIZE]
        for k in range(FACE_SIZE):
            if old_profile[k] != old[k]:
                profile[k] = old_profile[k]
    save._raw_data[start : start + FACE_SIZE] = profile
    summary = save.user_data_10_parsed.profile_summary
    if summary and slot_idx < len(summary.profiles):
        entry = summary.profiles[slot_idx]
        data = bytearray(entry.face_data)
        data[_FACE : _FACE + FACE_SIZE] = profile
        entry.face_data = bytes(data)
