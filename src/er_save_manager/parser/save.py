"""
Elden Ring Save Parser - Save File (Main Entry Point)

Handles complete save file with 10 character slots, checksums, and platform detection.
Based on ER-Save-Lib Rust implementation.
"""

from __future__ import annotations

import logging
import struct
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from er_save_manager.own_writes import atomic_write
from er_save_manager.parser.user_data_10 import UserData10
from er_save_manager.parser.user_data_x import UserDataX

logger = logging.getLogger(__name__)


def _check_complete(data: bytes, magic: bytes) -> None:
    """Raise ValueError for a cut-off file or a BND4 of another game; the
    slot loop would otherwise read the gaps as empty slots."""
    from er_save_manager.games.save_identify import (
        ER_PS_SIZE,
        bnd4_game,
        bnd4_problem,
    )

    if magic == b"BND4":
        problem = bnd4_problem(data, len(data))
        if problem:
            raise ValueError(f"Not a complete save file: {problem}")
        if bnd4_game(data) != "elden_ring":
            raise ValueError(
                f"Not an Elden Ring save file: BND4 of {bnd4_game(data) or 'unknown'}"
            )
    elif magic != b"SL2\x00" and len(data) < ER_PS_SIZE:
        raise ValueError(
            f"Not a complete save file: PS save is {len(data):#x} bytes, "
            f"needs {ER_PS_SIZE:#x}"
        )


@dataclass
class Save:
    """
    Complete Elden Ring save file

    Structure:
    - Magic (4 bytes)
    - Header (0x2FC for PC, 0x6C for PS)
    - 10 Character slots (UserDataX)
    - USER_DATA_10 (Common section with SteamID and ProfileSummary)
    - USER_DATA_11 (Regulation data)

    Each character slot on PC has:
    - MD5 checksum (16 bytes)
    - Character data (~2.6MB)
    """

    magic: bytes = b""
    is_ps: bool = False

    header: bytes = b""

    character_slots: list[UserDataX] = field(default_factory=list)

    user_data_10_parsed: UserData10 | None = None

    user_data_10: bytes = b""
    user_data_11: bytes = b""

    _user_data_10_offset: int = 0
    _user_data_11_offset: int = 0
    _slot_offsets: list[int] = field(default_factory=list)
    # Switch 2 or Xbox save: its platform, the file name of each entry, and
    # each entry as last read or written. None for a PC or PS file.
    _folder_platform: str | None = None
    _folder_names: list[str] | None = None
    _folder_written: list[bytes] | None = None

    # Note: _raw_data and _original_filepath are set dynamically in from_file()
    # They are not dataclass fields to avoid type conversion issues

    def __post_init__(self):
        """Initialize dynamic attributes if not already set."""
        if not hasattr(self, "_raw_data"):
            self._raw_data = bytearray()
        if not hasattr(self, "_original_filepath"):
            self._original_filepath = ""
        if isinstance(self._raw_data, bytes) and not isinstance(
            self._raw_data, bytearray
        ):
            self._raw_data = bytearray(self._raw_data)

    def __setattr__(self, name, value):
        """Keeps _raw_data a bytearray."""
        if (
            name == "_raw_data"
            and isinstance(value, bytes)
            and not isinstance(value, bytearray)
        ):
            value = bytearray(value)
        super().__setattr__(name, value)

    @property
    def platform(self) -> str:
        """ "pc", "ps" (memory.dat), "switch2" or "xbox" (userdata folder)."""
        if self._folder_platform is not None:
            return self._folder_platform
        return "ps" if self.is_ps else "pc"

    @property
    def is_convergence(self) -> bool:
        """
        Check if this save is for the Convergence mod.

        Returns:
            True if ".cnv" appears anywhere in the save filename
            (e.g. .cnv, .cnv.co2, .cnv.co3).
        """
        if hasattr(self, "_original_filepath") and self._original_filepath:
            filepath = self._original_filepath.lower()
            return ".cnv" in filepath
        return False

    @classmethod
    def from_file(cls, filepath: str) -> Save:
        """
        Load and parse save file from disk.

        Args:
            filepath: Path to save file

        Returns:
            Save instance with all data parsed
        """
        from er_save_manager.games import ps_userdata

        platform = ps_userdata.er_folder_platform(filepath)
        if platform is not None:
            from er_save_manager.parser.platform import PS_HEADER

            files = ps_userdata.require_folder(filepath, "elden_ring", platform)
            parts = [ps_userdata.unpack_entry(p.read_bytes(), platform) for p in files]
            obj = cls.from_bytes(PS_HEADER + b"".join(parts), filepath)
            obj._folder_platform = platform
            obj._folder_names = [p.name for p in files]
            obj._folder_written = parts
            return obj

        with open(filepath, "rb") as file:
            data = file.read()
        return cls.from_bytes(data, filepath)

    @classmethod
    def from_bytes(cls, data: bytes, filepath: str = "") -> Save:
        """Parse a PC or PlayStation save held in memory. filepath is where
        save() writes it back to."""
        if len(data) < 4:
            raise ValueError(f"Save file is empty or too small: {filepath}")

        f = BytesIO(data)
        obj = cls()

        # Track original filepath for save() method
        obj._original_filepath = filepath

        if isinstance(data, bytes):
            obj._raw_data = bytearray(data)
        else:
            obj._raw_data = data

        assert isinstance(obj._raw_data, bytearray), (
            f"_raw_data is {type(obj._raw_data)}, not bytearray."
        )

        # Verify it's mutable and non-empty
        try:
            obj._raw_data[0] = obj._raw_data[0]  # Test write
        except TypeError as e:
            raise TypeError(
                f"_raw_data is not writable. Type: {type(obj._raw_data)}"
            ) from e

        obj.magic = f.read(4)

        # PC saves start with BND4. Both Apollo and Save Wizard PS exports start with cb019c2c.
        if obj.magic in (b"BND4", b"SL2\x00"):
            obj.is_ps = False
        elif obj.magic == bytes([0xCB, 0x01, 0x9C, 0x2C]):
            obj.is_ps = True
        else:
            raise ValueError(f"Invalid save file magic: {obj.magic.hex()}")

        _check_complete(data, obj.magic)

        header_size = 0x6C if obj.is_ps else 0x2FC

        obj.header = f.read(header_size)

        for _slot_index in range(10):
            slot_start = f.tell()

            obj._slot_offsets.append(slot_start)

            # Read checksum (PC only)
            checksum = None
            if not obj.is_ps:
                checksum = f.read(16)

                if len(checksum) < 16:
                    obj.character_slots.append(UserDataX())
                    break  # No more slots

                checksum.hex()

                # Check if slot is empty (all zeros checksum)
                if checksum == bytes(16):
                    f.read(0x280000)
                    obj.character_slots.append(UserDataX())
                    continue

            char_data_start = f.tell()

            slot_data_size = 0x280000

            try:
                char = UserDataX.read(f, obj.is_ps, char_data_start, slot_data_size)
                obj.character_slots.append(char)

                if char.is_empty():
                    pass
                else:
                    if char.has_torrent_bug():
                        pass
                    if char.has_weather_corruption():
                        pass
                    if char.has_time_corruption():
                        pass

            except Exception:
                obj.character_slots.append(UserDataX())
                correct_position = (
                    slot_start + slot_data_size + (0 if obj.is_ps else 16)
                )
                f.seek(correct_position)

        obj._slot_digests = obj._digest_slots()

        user_data_10_start = f.tell()
        obj._user_data_10_offset = user_data_10_start

        try:
            obj.user_data_10_parsed = UserData10.read(f, obj.is_ps)

            # Also keep raw bytes
            user_data_10_end = f.tell()
            f.seek(user_data_10_start)
            obj.user_data_10 = f.read(user_data_10_end - user_data_10_start)
            f.seek(user_data_10_end)
        except Exception:
            f.seek(user_data_10_start)
            if not obj.is_ps:
                f.read(16)  # Skip checksum
            obj.user_data_10 = f.read(0x60000)

        if not obj.is_ps:
            f.read(16)  # Skip checksum

        obj._user_data_11_offset = f.tell()
        if obj.is_ps:
            obj.user_data_11 = f.read(0x240010)
        else:
            obj.user_data_11 = f.read(0x240010)

        return obj

    def _digest_slots(self) -> dict[int, int]:
        """CRC32 of each non-empty slot's data, to tell which slots were edited.

        Change detection only; a missed edit would leave that slot's load
        screen profile unsynced.
        """
        import zlib

        digests = {}
        with memoryview(self._raw_data) as raw:
            for idx, slot in enumerate(self.character_slots):
                if slot.is_empty() or not getattr(slot, "data_start", 0):
                    continue
                start = slot.data_start
                digests[idx] = zlib.crc32(raw[start : start + 0x280000])
        return digests

    def _edited_slots(self) -> list[int]:
        """Non-empty slots whose data changed since load or the last write."""
        before = getattr(self, "_slot_digests", None)
        return [
            idx
            for idx, digest in self._digest_slots().items()
            if before is None or before.get(idx) != digest
        ]

    def _sync_profile_summaries(self, slots: list[int]) -> None:
        """Rebuild the load screen profile of each given slot from its slot data."""
        from er_save_manager.parser.profile_sync import PROFILE_SIZE, profile_from_slot
        from er_save_manager.transfer.character_ops import CharacterOperations

        if not slots or not self.user_data_10_parsed:
            return
        try:
            _, profiles_base = CharacterOperations.get_profile_summary_offsets(self)
        except Exception:
            logger.exception("ProfileSummary offsets unavailable, profiles not synced")
            return
        changed = False
        for idx in slots:
            start = profiles_base + idx * PROFILE_SIZE
            profile = bytes(self._raw_data[start : start + PROFILE_SIZE])
            try:
                synced = profile_from_slot(
                    self._raw_data, self.character_slots[idx], profile
                )
            except (struct.error, IndexError, AttributeError):
                logger.exception("Profile sync failed for slot %d", idx)
                continue
            if synced != profile:
                self._raw_data[start : start + PROFILE_SIZE] = synced
                changed = True
        if changed:
            CharacterOperations._reparse_user_data_10(self)
            self.recalculate_checksums()

    def _refresh_player_data_hashes(self) -> None:
        """Recompute PlayerGameDataHash for every slot edited since load.

        Untouched slots keep the hash the game wrote. Slot MD5s are redone
        afterwards when any hash changed.
        """
        from er_save_manager.parser import player_data_hash

        if isinstance(self._raw_data, bytes):
            self._raw_data = bytearray(self._raw_data)
        changed = False
        for idx in self._edited_slots():
            slot = self.character_slots[idx]
            if not getattr(slot, "player_data_hash_offset", 0):
                continue
            try:
                changed |= player_data_hash.refresh(self._raw_data, slot)
            except (struct.error, IndexError):
                logger.exception("PlayerGameDataHash refresh failed for slot %d", idx)
        if changed:
            self.recalculate_checksums()
        self._slot_digests = self._digest_slots()

    def recalculate_checksums(self):
        """
        Recalculate MD5 checksums for all active slots

        Called after edits; the game rejects a slot whose checksum does
        not match.
        """
        if not hasattr(self, "_raw_data"):
            raise RuntimeError("Cannot recalculate checksums: raw data not available")

        # PS saves have no per-slot or USER_DATA_10 checksums - nothing to do
        if self.is_ps:
            return

        import hashlib

        SLOT_SIZE = 0x280000
        CHECKSUM_SIZE = 0x10

        for slot_idx in range(10):
            slot = self.character_slots[slot_idx]
            if slot.is_empty():
                continue

            slot_offset = self._slot_offsets[slot_idx]
            checksum_offset = slot_offset
            data_offset = slot_offset + CHECKSUM_SIZE

            char_data = self._raw_data[data_offset : data_offset + SLOT_SIZE]
            md5_hash = hashlib.md5(char_data).digest()

            self._raw_data[checksum_offset : checksum_offset + CHECKSUM_SIZE] = md5_hash

        userdata10_offset = self._user_data_10_offset
        userdata10_checksum_offset = userdata10_offset
        userdata10_data_offset = userdata10_offset + CHECKSUM_SIZE

        userdata10_data = self._raw_data[
            userdata10_data_offset : userdata10_data_offset + 0x60000
        ]
        md5_hash = hashlib.md5(userdata10_data).digest()
        self._raw_data[
            userdata10_checksum_offset : userdata10_checksum_offset + CHECKSUM_SIZE
        ] = md5_hash

    def to_file(self, filepath: str):
        """
        Write save file to disk.

        Writes to a temporary file in the same directory, then atomically
        replaces the destination. A same-path truncate and write keeps the
        file identity, so Steam Cloud sync, an antivirus scanner or the game
        can keep reading a stale or partial view. The replace gives the file
        a new identity and never leaves a half-written save behind.

        Args:
            filepath: Path where save file will be written
        """
        if not hasattr(self, "_raw_data"):
            raise RuntimeError("Cannot write save file: raw data not available")

        self.prepare_write()

        if self._folder_platform is not None:
            self._write_folder(Path(filepath))
            return
        atomic_write(filepath, self._raw_data, loaded=True)

    def has_damaged_ps_header(self) -> bool:
        """True when a checksum was written over the last 16 bytes of a
        memory.dat header, where a PC save keeps the MD5 of slot 1."""
        from er_save_manager.parser.platform import PS_HEADER

        if not self.is_ps:
            return False
        header = bytes(self._raw_data[: len(PS_HEADER)])
        return header != PS_HEADER and header[:-16] == PS_HEADER[:-16]

    def _restore_ps_header(self) -> bool:
        from er_save_manager.parser.platform import PS_HEADER

        if not self.has_damaged_ps_header():
            return False
        self.data[: len(PS_HEADER)] = PS_HEADER
        return True

    def prepare_write(self) -> None:
        """Refresh the PlayerGameDataHash and load-screen summaries of the
        edited slots and restore a damaged PlayStation header, as every
        write does."""
        self._restore_ps_header()
        edited = self._edited_slots()
        self._refresh_player_data_hashes()
        self._sync_profile_summaries(edited)

    def _write_folder(self, filepath: Path) -> None:
        """Write each changed entry of a Switch 2 or Xbox save to its file in
        filepath's folder; into another folder every entry is written."""
        from er_save_manager.games.ps_userdata import pack_entry
        from er_save_manager.own_writes import check_loaded
        from er_save_manager.parser.platform import entries

        check_loaded(filepath)
        same_folder = (
            Path(self._original_filepath).resolve().parent == filepath.resolve().parent
        )
        for i, part in enumerate(entries(self)):
            if same_folder and part == self._folder_written[i]:
                continue
            atomic_write(
                filepath.parent / self._folder_names[i],
                pack_entry(part, self._folder_platform),
                loaded=True,
            )
            if same_folder:
                self._folder_written[i] = part

    def get_active_slots(self) -> list[int]:
        """
        Get list of slot indices that are marked as active in CSProfileSummary.
        This is the authoritative source - checks the active flag in USER_DATA_10,
        not just whether the slot has data.

        Returns:
            List of slot indices (0-9) that are active
        """
        # Use the active flags from CSProfileSummary if available
        if self.user_data_10_parsed and self.user_data_10_parsed.profile_summary:
            active_flags = self.user_data_10_parsed.profile_summary.active_profiles
            return [i for i in range(10) if i < len(active_flags) and active_flags[i]]

        # Fallback to checking if slot is not empty (old behavior)
        return [i for i, slot in enumerate(self.character_slots) if not slot.is_empty()]

    def slot_data_offset(self, slot_idx: int) -> int:
        """Return the absolute offset of slot data, skipping the checksum prefix on PC."""
        base = self._slot_offsets[slot_idx]
        return base if self.is_ps else base + 0x10

    def get_slot(self, index: int) -> UserDataX:
        """
        Get character slot by index.

        Args:
            index: Slot index (0-9)

        Returns:
            UserDataX for that slot
        """
        if index < 0 or index >= 10:
            raise IndexError(f"Slot index must be 0-9, got {index}")
        return self.character_slots[index]

    def print_summary(self):
        """Print a summary of all character slots"""

        if self.user_data_10_parsed:
            pass

        self.get_active_slots()

        for slot_index in range(10):
            char = self.character_slots[slot_index]

            if char.is_empty():
                pass
            else:
                if self.user_data_10_parsed and slot_index < len(
                    self.user_data_10_parsed.profile_summary.profiles
                ):
                    profile = self.user_data_10_parsed.profile_summary.profiles[
                        slot_index
                    ]
                    profile.seconds_played // 3600
                    (profile.seconds_played % 3600) // 60

                issues = []
                if char.has_torrent_bug():
                    issues.append("Torrent bug")
                if char.has_weather_corruption():
                    issues.append("Weather corruption")
                if char.has_time_corruption():
                    issues.append("Time corruption")

                if issues:
                    pass

    @property
    def characters(self):
        """Compatibility alias for character_slots"""
        return self.character_slots

    def save(self, filepath: str = None):
        """
        Compatibility wrapper for to_file()

        If no filepath provided, saves to the original file path
        (must be tracked during load)
        """
        if filepath is None:
            if not hasattr(self, "_original_filepath"):
                raise ValueError("No filepath specified and original path not tracked")
            filepath = self._original_filepath

        self.to_file(filepath)

    @property
    def data(self):
        """Compatibility alias for _raw_data - always returns bytearray"""
        if hasattr(self, "_raw_data"):
            if isinstance(self._raw_data, bytes) and not isinstance(
                self._raw_data, bytearray
            ):
                self._raw_data = bytearray(self._raw_data)
            return self._raw_data
        return bytearray()

    def fix_character_corruption(self, slot_index: int) -> tuple[bool, list[str]]:
        """
        Fix corruption issues in a character slot.

        Fixes:
        1. Torrent bug: HP=0, State=ACTIVE, State=DEAD
        2. SteamId: 0 or not matching the one in USER_DATA_10, Copy from USER_DATA_10
           (console saves: reset to 0)
        3. Time of day: hour > 23 or minute/second > 59, brought back into range
        4. Weather: AreaId=0, Sync with MapId[3]

        Returns:
            (was_fixed, list_of_fixes)
        """
        if slot_index < 0 or slot_index >= 10:
            raise IndexError(f"Slot index must be 0-9, got {slot_index}")

        slot = self.character_slots[slot_index]
        if slot.is_empty():
            return (False, [])

        fixes = []
        from io import BytesIO

        if self._restore_ps_header():
            fixes.append("PlayStation file header restored")

        # Fix 1: Torrent bug
        if slot.has_torrent_bug():
            horse = slot.horse
            if horse and horse.has_bug():
                horse.fix_bug()

                if hasattr(slot, "horse_offset") and slot.horse_offset > 0:
                    horse_bytes = BytesIO()
                    horse.write(horse_bytes)
                    horse_data = horse_bytes.getvalue()
                    self._raw_data[
                        slot.horse_offset : slot.horse_offset + len(horse_data)
                    ] = horse_data
                    fixes.append(f"State changed to {horse.state.name}")

        # Fix 2: SteamId corruption
        correct_steam_id = None
        if self.user_data_10_parsed and hasattr(self.user_data_10_parsed, "steam_id"):
            correct_steam_id = self.user_data_10_parsed.steam_id
        if self.is_ps:
            correct_steam_id = 0

        if (
            slot.has_steamid_corruption(correct_steam_id)
            and correct_steam_id is not None
            and slot.steam_id != correct_steam_id
        ):
            slot.steam_id = correct_steam_id

            if hasattr(slot, "steamid_offset") and slot.steamid_offset > 0:
                import struct

                steamid_bytes = struct.pack("<Q", correct_steam_id)
                self._raw_data[slot.steamid_offset : slot.steamid_offset + 8] = (
                    steamid_bytes
                )
                fixes.append(f"SteamId set to {correct_steam_id}")

        # Fix 3: Time of day out of range
        if slot.has_time_corruption():
            time = slot.world_area_time
            time.hour %= 24
            time.minute = min(time.minute, 59)
            time.second = min(time.second, 59)
            if hasattr(slot, "time_offset") and slot.time_offset > 0:
                time_bytes = BytesIO()
                time.write(time_bytes)
                time_data = time_bytes.getvalue()
                self._raw_data[slot.time_offset : slot.time_offset + len(time_data)] = (
                    time_data
                )
                fixes.append(
                    f"Time of day set to {time.hour:02d}:{time.minute:02d}:{time.second:02d}"
                )

        # Fix 4: Weather corruption
        if slot.has_weather_corruption():
            weather = slot.world_area_weather
            if weather and hasattr(slot, "map_id") and slot.map_id:
                # AreaId mirrors MapId[3]
                weather.area_id = slot.map_id.data[3]

                if hasattr(slot, "weather_offset") and slot.weather_offset > 0:
                    weather_bytes = BytesIO()
                    weather.write(weather_bytes)
                    weather_data = weather_bytes.getvalue()
                    self._raw_data[
                        slot.weather_offset : slot.weather_offset + len(weather_data)
                    ] = weather_data
                    fixes.append(f"AreaId set to {weather.area_id}")

        # Fix 5: Event flag corruption (Ranni quest + warp sickness)
        has_event_corruption, all_issues = slot.has_corruption()
        event_flag_issues = [
            issue for issue in all_issues if issue.startswith("eventflag:")
        ]

        if event_flag_issues:
            try:
                from .event_flags import CorruptionFixer

                issue_names = [
                    issue.replace("eventflag:", "") for issue in event_flag_issues
                ]

                event_flags_mutable = bytearray(slot.event_flags)

                fixes_count, fix_descriptions = CorruptionFixer.fix_all(
                    event_flags_mutable, issue_names
                )

                slot.event_flags = bytes(event_flags_mutable)

                if hasattr(slot, "event_flags_offset") and slot.event_flags_offset > 0:
                    self._raw_data[
                        slot.event_flags_offset : slot.event_flags_offset
                        + len(event_flags_mutable)
                    ] = event_flags_mutable
                else:
                    # Fallback: derive from the tracked slot offset.
                    # Event flags sit at 0x8F7 within character data.
                    EVENT_FLAGS_OFFSET_IN_SLOT = 0x8F7

                    event_flags_start = (
                        self.slot_data_offset(slot_index) + EVENT_FLAGS_OFFSET_IN_SLOT
                    )
                    self._raw_data[
                        event_flags_start : event_flags_start + len(event_flags_mutable)
                    ] = event_flags_mutable

                fixes.extend(f"{fix_desc}" for fix_desc in fix_descriptions)
            except Exception:
                # Log error but don't fail the whole fix operation
                import traceback

                traceback.print_exc()

        # Fix: invalid slot checksum
        try:
            from er_save_manager.fixes.checksum import check_slot_checksum

            valid, stored, computed = check_slot_checksum(self, slot_index)
            if not valid:
                checksum_offset = slot.data_start - 0x10
                self._raw_data[checksum_offset : checksum_offset + 0x10] = (
                    bytes.fromhex(computed)
                )
                fixes.append(
                    f"Slot checksum recalculated ({stored[:8]}... -> {computed[:8]}...)"
                )
        except Exception:
            import traceback

            traceback.print_exc()

        was_fixed = len(fixes) > 0
        return (was_fixed, fixes)

    def get_character_presets(self):
        """Get character preset data from USER_DATA_10"""
        if self.user_data_10_parsed and self.user_data_10_parsed.menu_system_save_load:
            return self.user_data_10_parsed.menu_system_save_load.parsed
        return None

    def export_presets(self, output_path: str) -> int:
        """Export all active presets to JSON file"""
        import json

        presets = self.get_character_presets()
        if not presets:
            return 0

        active = presets.get_active_presets()
        data = {
            "version": 1,
            "preset_count": len(active),
            "presets": [
                {"slot": idx, "data": preset.to_dict()} for idx, preset in active
            ],
        }

        with open(output_path, "w") as f:
            json.dump(data, f, indent=2)

        return len(active)

    def import_preset_from_json(
        self, json_path: str, preset_slot: int, dest_slot: int
    ) -> bool:
        """
        Import a preset from JSON file into a specific slot

        Args:
            json_path: Path to JSON file exported by export_presets()
            preset_slot: Which preset in the JSON to import (0-based index in JSON)
            dest_slot: Destination slot in save file (0-14)

        Returns:
            True if successful
        """
        import json

        from .character_presets import FacePreset

        try:
            with open(json_path) as f:
                data = json.load(f)

            if "presets" not in data:
                return False

            if preset_slot < 0 or preset_slot >= len(data["presets"]):
                return False

            preset_entry = data["presets"][preset_slot]
            preset_data = preset_entry.get("data", {})

            new_preset = FacePreset.from_dict(preset_data)

            dest_presets = self.get_character_presets()
            if not dest_presets:
                return False

            if dest_slot < 0 or dest_slot >= 15:
                return False

            dest_presets.presets[dest_slot] = new_preset

            self._update_preset_in_raw_data(dest_slot, new_preset)

            return True

        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def import_preset(self, preset, dest_slot: int) -> bool:
        """
        Import a FacePreset object into a specific slot

        Args:
            preset: FacePreset object or dict with preset data
            dest_slot: Destination slot in save file (0-14)

        Returns:
            True if successful
        """
        from .character_presets import FacePreset

        try:
            if isinstance(preset, dict):
                # Either {"original_slot": N, "data": {...}} or a raw preset dict
                preset_data = preset.get("data", preset)
                new_preset = FacePreset.from_dict(preset_data)
            else:
                # Already a FacePreset object
                new_preset = preset

            dest_presets = self.get_character_presets()
            if not dest_presets:
                return False

            if dest_slot < 0 or dest_slot >= 15:
                return False

            dest_presets.presets[dest_slot] = new_preset

            self._update_preset_in_raw_data(dest_slot, new_preset)

            return True

        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def delete_preset(self, slot: int) -> bool:
        """
        Delete a preset from a specific slot

        Args:
            slot: Preset slot to delete (0-14)

        Returns:
            True if successful
        """
        from .character_presets import FacePreset

        try:
            presets = self.get_character_presets()
            if not presets:
                return False

            if slot < 0 or slot >= 15:
                return False

            empty_preset = FacePreset()

            presets.presets[slot] = empty_preset

            self._update_preset_in_raw_data(slot, empty_preset)

            return True

        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def copy_preset_to_save(
        self, source_save, source_slot: int, dest_slot: int
    ) -> bool:
        """Copy preset from another save file"""
        source_presets = source_save.get_character_presets()
        dest_presets = self.get_character_presets()

        if not source_presets or not dest_presets:
            return False

        if source_slot < 0 or source_slot >= 15 or dest_slot < 0 or dest_slot >= 15:
            return False

        source_preset = source_presets.presets[source_slot]
        if source_preset.is_empty():
            return False

        # Deep copy the preset
        from io import BytesIO

        preset_bytes = BytesIO()
        source_preset.write(preset_bytes)
        preset_bytes.seek(0)

        from .character_presets import FacePreset

        dest_presets.presets[dest_slot] = FacePreset.read(preset_bytes)

        self._update_preset_in_raw_data(dest_slot, dest_presets.presets[dest_slot])
        return True

    def _update_preset_in_raw_data(self, slot_idx: int, preset) -> None:
        """Update preset in raw save data"""
        from io import BytesIO

        # Both offsets come from the parse: PC has a checksum before
        # USER_DATA_10, PlayStation does not.
        menu = self.user_data_10_parsed.menu_system_save_load
        preset_offset = menu.offset + menu.parsed.preset_offsets[slot_idx]

        preset_stream = BytesIO()
        preset.write(preset_stream)
        preset_data = preset_stream.getvalue()

        # The first 8 bytes of Preset 0 physically overlap the global array
        # header. Preserve the existing header or the array is corrupted.
        if slot_idx == 0:
            preset_data = (
                self._raw_data[preset_offset : preset_offset + 8] + preset_data[8:]
            )

        self._raw_data[preset_offset : preset_offset + len(preset_data)] = preset_data

        self._recalculate_userdata10_checksum()

    def _recalculate_userdata10_checksum(self) -> None:
        """Recalculate USER_DATA_10 MD5 checksum after preset modification"""
        import hashlib

        # PlayStation USER_DATA_10 has no checksum
        if self.is_ps:
            return

        CHECKSUM_SIZE = 0x10

        userdata10_offset = self._user_data_10_offset
        userdata10_checksum_offset = userdata10_offset
        userdata10_data_offset = userdata10_offset + CHECKSUM_SIZE

        userdata10_data = self._raw_data[
            userdata10_data_offset : userdata10_data_offset + 0x60000
        ]
        md5_hash = hashlib.md5(userdata10_data).digest()
        self._raw_data[
            userdata10_checksum_offset : userdata10_checksum_offset + CHECKSUM_SIZE
        ] = md5_hash


def load_save(filepath: str) -> Save:
    """
    Convenience function to load a save file.

    Args:
        filepath: Path to file

    Returns:
        Parsed Save object
    """
    return Save.from_file(filepath)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        sys.exit(1)

    save_path = sys.argv[1]

    try:
        save = load_save(save_path)

        save.print_summary()

    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)
