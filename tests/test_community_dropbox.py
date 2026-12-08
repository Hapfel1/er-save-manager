import io
import json
import zipfile
from datetime import datetime, timedelta

import pytest
from PIL import Image

from er_save_manager import community_dropbox as cd
from er_save_manager import supabase_api


def _png(path, size):
    Image.new("RGB", size, "red").save(path)
    return str(path)


def test_submit_flow_and_validation(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        supabase_api,
        "rpc",
        lambda fn, params: calls.append(("rpc", fn, params))
        or ("1b4e28ba-2fa1-11d2-883f-0016d3cca427" if fn == "submit_entry" else None),
    )
    monkeypatch.setattr(
        supabase_api,
        "upload",
        lambda bucket, path, data, mime: calls.append(("upload", path, data, mime)),
    )
    sub = cd.Submission(
        game="ds3",
        kind="appearance",
        name=" Knight ",
        contributor="Hapfel",
        description="",
        tags=["knight"],
        face_image=_png(tmp_path / "f.png", (4000, 2000)),
        body_image=_png(tmp_path / "b.png", (10, 10)),
        preview_image=None,
        data={"game": "ds3", "appearance": {"format": "x"}},
        terms_accepted=True,
    )
    assert cd.problems(sub) == []
    sid = cd.submit(sub)
    assert [c[1] for c in calls] == [
        "submit_entry",
        f"{sid}/face.jpg",
        f"{sid}/body.jpg",
        f"{sid}/data.json",
        "finish_submission",
    ]
    assert calls[0][2]["p_name"] == "Knight" and calls[0][2]["p_game"] == "ds3"
    face = Image.open(io.BytesIO(calls[1][2]))
    assert face.format == "JPEG" and max(face.size) == cd.IMAGE_MAX_SIDE
    assert json.loads(calls[3][2]) == sub.data

    bad = cd.Submission(
        game="ds3",
        kind="appearance",
        name="n" * 61,
        contributor="x",
        description="",
        tags=[f"t{i}" for i in range(9)],
        face_image="",
        body_image="b",
        preview_image=None,
        data={},
    )
    assert len(cd.problems(bad)) == 5
    with pytest.raises(cd.DropBoxError):
        cd.submit(bad)

    character = tmp_path / "c.ds3c"
    character.write_bytes(b"DS3C" + bytes(100))
    with zipfile.ZipFile(
        io.BytesIO(cd.character_package(character, {"level": 5}))
    ) as zf:
        assert sorted(zf.namelist()) == ["character.ds3c", "metadata.json"]
        assert json.loads(zf.read("metadata.json")) == {"level": 5}

    def refuse(fn, params):
        raise supabase_api.SupabaseError(
            'HTTP 400: {"code":"P0001","message":"rate limit exceeded"}'
        )

    monkeypatch.setattr(supabase_api, "rpc", refuse)
    with pytest.raises(cd.DropBoxError, match="Try again later"):
        cd.report("er", "appearance", "preset_001", "stolen")

    until = "2026-12-09T15:00:00Z"
    local = datetime.fromisoformat("2026-12-09T15:00:00+00:00").astimezone()
    assert cd.retry_time(until, local) == local.strftime("%H:%M")
    assert cd.retry_time(until, local + timedelta(days=2)) == local.strftime(
        "%d %b %H:%M"
    )
    assert cd.retry_time(None) is None and cd.retry_time("soon") is None

    def refuse_until(fn, params):
        raise supabase_api.SupabaseError(
            'HTTP 400: {"code":"P0001","message":"rate limit exceeded",'
            f'"hint":"{until}"}}'
        )

    monkeypatch.setattr(supabase_api, "rpc", refuse_until)
    with pytest.raises(
        cd.DropBoxError, match=f"Try again after {cd.retry_time(until)}"
    ):
        cd.report("er", "appearance", "preset_001", "stolen")
