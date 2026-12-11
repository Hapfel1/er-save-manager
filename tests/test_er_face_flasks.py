"""Preset applied to a character's face, face saved as a preset, flask split."""

from er_save_manager.editors import character_face, flasks
from er_save_manager.parser import Save
from er_save_manager.parser.character_presets import FacePreset
from er_save_manager.parser.profile_sync import PROFILE_SIZE
from er_save_manager.transfer.character_ops import CharacterOperations

_FACE = slice(4, 4 + character_face.FACE_SIZE)


def _profile_face(save, idx):
    _, base = CharacterOperations.get_profile_summary_offsets(save)
    start = base + idx * PROFILE_SIZE + 0x36
    return bytes(save._raw_data[start : start + 0x124])


def _reload(save, tmp_path):
    out = tmp_path / "ER0000.co2"
    save.to_file(str(out))
    return Save.from_file(str(out))


def test_apply_preset_and_save_face(sanitized_save, tmp_path):
    preset = sanitized_save.get_character_presets().presets[3]
    new_face = character_face.preset_face(preset)
    plain, overridden = 2, 1
    before = {
        i: (
            bytes(sanitized_save.character_slots[i].face_data.raw_data),
            _profile_face(sanitized_save, i),
            sanitized_save.character_slots[i].player_game_data.gender,
        )
        for i in (plain, overridden)
    }
    for i in (plain, overridden):
        character_face.apply_preset(sanitized_save, i, preset)
    written = _reload(sanitized_save, tmp_path)

    for i in (plain, overridden):
        old_slot, old_profile, body = before[i]
        face = written.character_slots[i].face_data.raw_data
        assert face[_FACE] == new_face
        assert face[:4] == old_slot[:4] and face[_FACE.stop :] == old_slot[_FACE.stop :]
        assert written.character_slots[i].player_game_data.gender == body
        profile = _profile_face(written, i)
        assert profile[_FACE.stop :] == old_profile[_FACE.stop :]
    assert _profile_face(written, plain)[_FACE] == new_face
    # Bytes the active override drew into the profile copy stay
    old_slot, old_profile, _ = before[overridden]
    drawn = [k for k in range(4, _FACE.stop) if old_profile[k] != old_slot[k]]
    assert drawn
    profile = _profile_face(written, overridden)
    assert all(profile[k] == old_profile[k] for k in drawn)

    saved = character_face.preset_from_slot(written, plain)
    assert character_face.preset_face(saved) == new_face
    assert (
        saved.get_body_type() == written.character_slots[plain].player_game_data.gender
    )
    assert saved.unk0x00[9] == 1 - saved.get_body_type()
    assert FacePreset.dict_problem(saved.to_dict()) is None

    # body_type=True gives the character, and its load screen copy, the
    # preset's body type
    other = 1 - preset.get_body_type()
    character_face._set_body_type(written, plain, other)
    character_face.apply_preset(written, plain, preset, body_type=True)
    written = _reload(written, tmp_path)
    assert written.character_slots[plain].player_game_data.gender == (
        preset.get_body_type()
    )
    _, base = CharacterOperations.get_profile_summary_offsets(written)
    assert written._raw_data[base + plain * PROFILE_SIZE + 0x242] == (
        preset.get_body_type()
    )


def test_flask_split(sanitized_save, tmp_path):
    idx = 1
    split = flasks.read(sanitized_save, idx)
    assert (split.crimson, split.cerulean) == (12, 0)
    assert flasks.split_problem(sanitized_save, idx, flasks.FlaskSplit(12, 1))
    assert flasks.split_problem(sanitized_save, idx, flasks.FlaskSplit(13, -1))

    slot = sanitized_save.character_slots[idx]
    empty_id = flasks._kind_entries(slot, flasks.CERULEAN)[0].gaitem_handle
    slot.equipped_armaments_and_items.pouch6 = 0x40000000 | empty_id & 0x0FFFFFFF

    flasks.write(sanitized_save, idx, flasks.FlaskSplit(9, 3))
    written = _reload(sanitized_save, tmp_path)
    assert flasks.read(written, idx) == flasks.FlaskSplit(9, 3)
    slot = written.character_slots[idx]
    crimson = flasks._kind_entries(slot, flasks.CRIMSON)[0]
    cerulean = flasks._kind_entries(slot, flasks.CERULEAN)[0]
    assert (crimson.quantity, cerulean.quantity) == (9, 3)
    assert crimson.gaitem_handle & 1 and cerulean.gaitem_handle & 1
    assert cerulean.gaitem_handle == empty_id + 1
    assert slot.equipped_armaments_and_items.pouch6 == 0x40000000 | (
        cerulean.gaitem_handle & 0x0FFFFFFF
    )

    flasks.write(written, idx, flasks.FlaskSplit(12, 0))
    cerulean = flasks._kind_entries(slot, flasks.CERULEAN)[0]
    assert (cerulean.gaitem_handle, cerulean.quantity) == (empty_id, 1)
    assert slot.equipped_armaments_and_items.pouch6 == 0x40000000 | (
        empty_id & 0x0FFFFFFF
    )
