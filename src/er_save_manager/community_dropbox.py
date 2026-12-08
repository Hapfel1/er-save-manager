"""Submissions and reports for the community libraries, through Supabase.

submit() creates a submission row, uploads its files into the private
"submissions" bucket under <submission id>/ and marks it complete. The
intake workflow reviews pending submissions and publishes them to the
GitHub repositories. Limits match supabase/002_dropbox.sql.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from er_save_manager import supabase_api
from er_save_manager.community_fetch import GAMES

BUCKET = "submissions"
NAME_MAX = 60
CONTRIBUTOR_MIN, CONTRIBUTOR_MAX = 2, 40
DESCRIPTION_MAX = 1000
TAGS_MAX, TAG_MAX = 8, 24
REASON_MAX = 1000
# Bucket cap per object
FILE_MAX_BYTES = 5 * 1024 * 1024
# Longest image side kept; larger screenshots are scaled down
IMAGE_MAX_SIDE = 1920

TERMS_TEXT = (
    "I made this (or have the right to share it) and agree that it is "
    "published in the public community library under my contributor name."
)

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class DropBoxError(Exception):
    """Message is shown to the user as is."""


@dataclass
class Submission:
    game: str
    kind: str  # "appearance" or "character"
    name: str
    contributor: str
    description: str
    tags: list[str]
    face_image: str
    body_image: str
    preview_image: str | None
    # appearance: the JSON object stored as data.json; character: data.bin
    data: dict | bytes
    terms_accepted: bool = False
    extra: dict = field(default_factory=dict)


def problems(sub: Submission) -> list[str]:
    """Reasons the server would refuse sub, in the order of the form."""
    out = []
    name = sub.name.strip()
    if not name or len(name) > NAME_MAX:
        out.append(f"Name: 1 to {NAME_MAX} characters")
    contributor = sub.contributor.strip()
    if not CONTRIBUTOR_MIN <= len(contributor) <= CONTRIBUTOR_MAX:
        out.append(
            f"Contributor name: {CONTRIBUTOR_MIN} to {CONTRIBUTOR_MAX} characters"
        )
    if len(sub.description.strip()) > DESCRIPTION_MAX:
        out.append(f"Description: at most {DESCRIPTION_MAX} characters")
    if len(sub.tags) > TAGS_MAX:
        out.append(f"Tags: at most {TAGS_MAX}")
    if any(not t.strip() or len(t.strip()) > TAG_MAX for t in sub.tags):
        out.append(f"Tags: 1 to {TAG_MAX} characters each")
    if any(
        _CONTROL.search(text)
        for text in (sub.name, sub.contributor, sub.description, *sub.tags)
    ):
        out.append("Text contains control characters")
    if not sub.face_image:
        out.append("Face screenshot")
    if not sub.body_image:
        out.append("Body screenshot")
    if not sub.terms_accepted:
        out.append("Accept the terms")
    return out


def body_type_tag(game: str, appearance: object) -> str | None:
    """ "male" (Type A) or "female" (Type B) read from a DS appearance dict, the
    community tag for the body type; None for ER or unreadable data."""
    try:
        if game == "ds1":
            from er_save_manager.games.DSR.appearance import Appearance

            # Stored 1 = Type A, 0 = Type B
            body = Appearance.from_json(appearance).body_type
            return {1: "male", 0: "female"}.get(body)
        if game == "ds3":
            from er_save_manager.games.DS3.appearance import Appearance

            # Stored 1 = Type A, 0 = Type B
            body = Appearance.from_json(appearance).body_type
            return {1: "male", 0: "female"}.get(body)
        if game == "ds2":
            from er_save_manager.games.DS2.appearance import GENDER, Appearance

            # Gender byte: 0 = Type A, 1 = Type B
            block = Appearance.from_json(appearance).block
            return {0: "male", 1: "female"}.get(block[GENDER])
    except (ValueError, IndexError, TypeError):
        return None
    return None


def prepare_image(path: str) -> tuple[bytes, str, str]:
    """(bytes, extension, mime) of an image file, re-encoded as JPEG and scaled
    to IMAGE_MAX_SIDE. Raises DropBoxError for unreadable files."""
    from PIL import Image

    try:
        with Image.open(path) as img:
            img = img.convert("RGB")
            img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=90)
    except (OSError, ValueError) as exc:
        raise DropBoxError(f"{Path(path).name} is not a readable image") from exc
    data = buf.getvalue()
    if len(data) > FILE_MAX_BYTES:
        raise DropBoxError(f"{Path(path).name} is larger than 5 MB after scaling")
    return data, "jpg", "image/jpeg"


def character_package(character_file: Path, metadata: dict) -> bytes:
    """data.bin of a character submission: a zip of the file and metadata.json."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(character_file, f"character{character_file.suffix}")
        zf.writestr("metadata.json", json.dumps(metadata, indent=2, default=str))
    data = buf.getvalue()
    if len(data) > FILE_MAX_BYTES:
        raise DropBoxError("The character file is larger than 5 MB")
    return data


def retry_time(hint: object, now: datetime | None = None) -> str | None:
    """Local "HH:MM" (or "DD Mon HH:MM" on another day) of an ISO 8601 UTC
    rate-limit hint, None when the hint is not a time."""
    if not isinstance(hint, str):
        return None
    try:
        until = datetime.fromisoformat(hint.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return None
    now = now or datetime.now().astimezone()
    return until.strftime("%H:%M" if until.date() == now.date() else "%d %b %H:%M")


def _server_message(exc: supabase_api.SupabaseError) -> str:
    text = str(exc)
    try:
        body = json.loads(text.split(": ", 1)[1])
        message = body.get("message", "")
    except (IndexError, ValueError, AttributeError):
        body, message = {}, ""
    if "rate limit" in message:
        until = retry_time(body.get("hint"))
        when = f"after {until}" if until else "later"
        return f"Too many submissions or reports from this network. Try again {when}."
    if message:
        return message
    return f"The community server did not accept the request ({text[:120]})"


def submit(sub: Submission) -> str:
    """Upload sub, return its submission id. Raises DropBoxError."""
    if sub.game not in GAMES or sub.kind not in ("appearance", "character"):
        raise DropBoxError("Unknown game or content kind")
    issues = problems(sub)
    if issues:
        raise DropBoxError("Missing or invalid: " + ", ".join(issues))

    files = []
    for stem, path in (
        ("face", sub.face_image),
        ("body", sub.body_image),
        ("preview", sub.preview_image),
    ):
        if path:
            data, ext, mime = prepare_image(path)
            files.append((f"{stem}.{ext}", data, mime))
    if sub.kind == "appearance":
        data = json.dumps(sub.data).encode("utf-8")
        if len(data) > FILE_MAX_BYTES:
            raise DropBoxError("The appearance data is larger than 5 MB")
        files.append(("data.json", data, "application/json"))
    else:
        files.append(("data.bin", sub.data, "application/octet-stream"))

    try:
        submission_id = supabase_api.rpc(
            "submit_entry",
            {
                "p_game": sub.game,
                "p_kind": sub.kind,
                "p_name": sub.name.strip(),
                "p_contributor": sub.contributor.strip(),
                "p_description": sub.description.strip(),
                "p_tags": [t.strip() for t in sub.tags],
                "p_terms_accepted": True,
            },
        )
        if not isinstance(submission_id, str):
            raise DropBoxError("The community server returned no submission id")
        for name, data, mime in files:
            supabase_api.upload(BUCKET, f"{submission_id}/{name}", data, mime)
        supabase_api.rpc("finish_submission", {"p_id": submission_id})
    except supabase_api.SupabaseError as exc:
        raise DropBoxError(_server_message(exc)) from exc
    except OSError as exc:
        raise DropBoxError(f"Could not reach the community server: {exc}") from exc
    return submission_id


def report(game: str, kind: str, entry_id: str, reason: str) -> None:
    """Report a published entry. Raises DropBoxError."""
    reason = reason.strip()
    if not reason or len(reason) > REASON_MAX:
        raise DropBoxError(f"The reason must be 1 to {REASON_MAX} characters")
    try:
        supabase_api.rpc(
            "submit_report",
            {
                "p_game": game,
                "p_kind": kind,
                "p_entry_id": entry_id,
                "p_reason": reason,
            },
        )
    except supabase_api.SupabaseError as exc:
        raise DropBoxError(_server_message(exc)) from exc
    except OSError as exc:
        raise DropBoxError(f"Could not reach the community server: {exc}") from exc
