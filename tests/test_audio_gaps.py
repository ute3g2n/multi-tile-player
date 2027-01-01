from pathlib import Path
from struct import pack

import pytest

from multi_tile_player.audio_gaps import needs_audio_bypass

pytestmark = pytest.mark.unit


def _box(kind: bytes, payload: bytes, *, large: bool = False) -> bytes:
    if large:
        return pack(">I4sQ", 1, kind, len(payload) + 16) + payload
    return pack(">I4s", len(payload) + 8, kind) + payload


def _header(kind: bytes, timescale: int, *, version: int = 0) -> bytes:
    return _box(kind, bytes([version]) + bytes(11 if version == 0 else 19) + pack(">I", timescale))


def _descriptor(tag: int, payload: bytes) -> bytes:
    return bytes([tag, 0x80, 0x80, 0x80, len(payload)]) + payload


def _sample_entry(object_type: int) -> bytes:
    config = _descriptor(0x05, bytes([object_type << 3, 0x90]))
    decoder = _descriptor(0x04, bytes([0x40, 0x15]) + bytes(11) + config)
    stream = _descriptor(0x03, b"\x00\x01\x00" + decoder)
    return _box(b"mp4a", bytes(28) + _box(b"esds", bytes(4) + stream))


def _edit_list(edits: tuple[tuple[int, int, int, int], ...], version: int) -> bytes:
    if not edits:
        return b""
    edit_format = ">Iihh" if version == 0 else ">Qqhh"
    data = pack(">B3xI", version, len(edits)) + b"".join(pack(edit_format, *item) for item in edits)
    return _box(b"edts", _box(b"elst", data))


def _audio_track(
    *, timings: tuple[tuple[int, int], ...] = ((50, 960), (1, 30 * 48_000), (50, 960)),
    edits: tuple[tuple[int, int, int, int], ...] = (), version: int = 0, object_type: int = 2,
    composition_offsets: bool = False,
) -> bytes:
    stsd = _box(b"stsd", pack(">II", 0, 1) + _sample_entry(object_type))
    stts = _box(b"stts", pack(">II", 0, len(timings)) + b"".join(pack(">II", *entry) for entry in timings))
    ctts = _box(b"ctts", bytes(8)) if composition_offsets else b""
    table = _box(b"stbl", stsd + stts + ctts)
    handler = _box(b"hdlr", bytes(8) + b"soun")
    media = _box(b"mdia", _header(b"mdhd", 48_000, version=version) + handler + _box(b"minf", table))
    return _box(b"trak", _edit_list(edits, version) + media)


def _movie(
    *tracks: bytes, fragment: bool = False, version: int = 0, large: bool = False,
    video_edits: tuple[tuple[int, int, int, int], ...] = (), video_count: int = 1,
) -> bytes:
    video = _box(b"trak", _edit_list(video_edits, version) + _box(b"mdia", _box(b"hdlr", bytes(8) + b"vide")))
    fragments = _box(b"mvex", b"") if fragment else b""
    return _box(b"mdat", bytes(64), large=large) + _box(
        b"moov", _header(b"mvhd", 1000, version=version) + video * video_count + b"".join(tracks) + fragments,
    )


@pytest.mark.parametrize(("target", "expected"), [
    (0, False),
    (20_999, False),
    (21_000, True),
    (30_999, True),
    (31_000, False),
    (500_000, False),
])
def test_detects_gap_at_the_selected_position(tmp_path: Path, target: int, expected: bool) -> None:
    path = tmp_path / "clip.MP4"
    path.write_bytes(_movie(_audio_track(), large=True))
    assert needs_audio_bypass(path, target) is expected


@pytest.mark.parametrize("version", [0, 1])
def test_applies_edit_list_including_empty_lead_and_audio_priming(tmp_path: Path, version: int) -> None:
    path = tmp_path / "clip.mp4"
    edits = ((400, -1, 1, 0), (31_200, 4800, 1, 0))
    path.write_bytes(_movie(_audio_track(edits=edits, version=version), version=version))
    assert not needs_audio_bypass(path, 399)
    assert not needs_audio_bypass(path, 21_299)
    assert needs_audio_bypass(path, 21_300)
    assert not needs_audio_bypass(path, 31_300)


def test_playback_outside_supported_edit_rate_is_not_classified(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(_movie(_audio_track(edits=((34_000, 0, 0, 0),))))
    assert not needs_audio_bypass(path, 22_000)


def test_rejects_movie_with_leading_empty_video_and_audio_edits(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    audio_edits = ((5000, -1, 1, 0), (40_000, 0, 1, 0))
    path.write_bytes(_movie(_audio_track(edits=audio_edits), video_edits=audio_edits))
    assert not needs_audio_bypass(path, 26_000)


def test_accepts_video_edit_starting_at_movie_zero_with_priming(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(_movie(_audio_track(), video_edits=((40_000, 1024, 1, 0),)))
    assert needs_audio_bypass(path, 22_000)


@pytest.mark.parametrize("blob", [
    _movie(),
    _movie(_audio_track(), video_count=0),
    _movie(_audio_track(), video_count=2),
    _movie(_audio_track(), video_edits=((40_000, 0, 0, 0),)),
    _movie(_audio_track(), _audio_track()),
    _movie(_audio_track(object_type=7)),
    _movie(_audio_track(composition_offsets=True)),
    _movie(_audio_track(), fragment=True),
    _movie(_audio_track(timings=((1_500_000, 1024),))),
    _movie(_audio_track(timings=((0, 30 * 48_000), (1, 40 * 48_000)))),
    _movie(_audio_track())[:-4],
    b"not an MP4",
])
def test_missing_ambiguous_or_ordinary_audio_stays_on_normal_path(tmp_path: Path, blob: bytes) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(blob)
    assert not needs_audio_bypass(path, 22_000)


def test_bounds_time_table_and_box_search(tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(_movie(_audio_track(timings=((1, 960),) * 40_000 + ((1, 30 * 48_000),))))
    assert not needs_audio_bypass(path, 500_000)
    path.write_bytes(_box(b"free", b"") * 256 + _movie(_audio_track()))
    assert not needs_audio_bypass(path, 22_000)


def test_unsupported_extension_and_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "clip.mkv"
    path.write_bytes(_movie(_audio_track()))
    assert not needs_audio_bypass(path, 22_000)
    assert not needs_audio_bypass(tmp_path / "missing.mp4", 22_000)
