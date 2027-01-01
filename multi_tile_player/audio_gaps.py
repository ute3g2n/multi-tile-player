"""Inspect an MP4 audio time table without reading media samples."""

from collections.abc import Iterator
from fractions import Fraction
from itertools import chain
from pathlib import Path
from struct import Struct, error as StructError
from typing import BinaryIO

_UINT32 = Struct(">I")
_BOX_HEADER = Struct(">I4s")
_LARGE_SIZE = Struct(">Q")
_TABLE_HEADER = Struct(">B3xI")
_TIME_ENTRY = Struct(">II")
_EDIT_ENTRIES = {0: Struct(">Iihh"), 1: Struct(">Qqhh")}
_AAC_OBJECT_TYPES = {1, 2, 3, 4, 5, 6, 17, 20, 23, 29}
_MAX_INDEX_BYTES = 256 * 1024
_MAX_BOXES = 256
_MIN_GAP_SECONDS = 20
_Box = tuple[int, int]


class _Unsupported(ValueError):
    pass


class _IndexReader:
    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._bytes_left = _MAX_INDEX_BYTES
        self._boxes_left = _MAX_BOXES

    def read(self, box: _Box, offset: int, count: int) -> bytes:
        start, end = box
        if count > self._bytes_left or start + offset + count > end:
            raise _Unsupported
        self._bytes_left -= count
        self._stream.seek(start + offset)
        data = self._stream.read(count)
        if len(data) != count:
            raise _Unsupported
        return data

    def boxes(self, parent: _Box, kind: bytes) -> Iterator[_Box]:
        start, end = parent
        while start < end:
            if self._boxes_left == 0:
                raise _Unsupported
            self._boxes_left -= 1
            box = (start, end)
            size, name = _BOX_HEADER.unpack(self.read(box, 0, _BOX_HEADER.size))
            header = _BOX_HEADER.size
            if size == 1:
                size, = _LARGE_SIZE.unpack(self.read(box, header, _LARGE_SIZE.size))
                header += _LARGE_SIZE.size
            elif size == 0:
                size = end - start
            if size < header or start + size > end:
                raise _Unsupported
            if name == kind:
                yield start + header, start + size
            start += size

    def require(self, parent: _Box, kind: bytes) -> _Box:
        return next(self.boxes(parent, kind))

    def timescale(self, header: _Box) -> int:
        version = self.read(header, 0, 1)[0]
        if version not in (0, 1):
            raise _Unsupported
        scale, = _UINT32.unpack(self.read(header, 12 if version == 0 else 20, 4))
        if not scale:
            raise _Unsupported
        return scale

    def table(self, box: _Box, layouts: dict[int, Struct]) -> Iterator[tuple[int, ...]]:
        version, count = _TABLE_HEADER.unpack(self.read(box, 0, _TABLE_HEADER.size))
        layout = layouts[version]
        data = self.read(box, _TABLE_HEADER.size, count * layout.size)
        return layout.iter_unpack(data)


def _descriptor(data: bytes, tag: int) -> bytes:
    offset = 0
    while offset < len(data):
        current_tag = data[offset]
        offset += 1
        size = 0
        for _ in range(4):
            field = data[offset]
            offset += 1
            size = (size << 7) | (field & 0x7f)
            if not field & 0x80:
                break
        else:
            raise _Unsupported
        end = offset + size
        if end > len(data):
            raise _Unsupported
        if current_tag == tag:
            return data[offset:end]
        offset = end
    raise _Unsupported


def _check_aac(reader: _IndexReader, table: _Box) -> None:
    descriptions = reader.require(table, b"stsd")
    version, count = _TABLE_HEADER.unpack(reader.read(descriptions, 0, _TABLE_HEADER.size))
    if version != 0 or count != 1:
        raise _Unsupported
    sample = reader.require((descriptions[0] + _TABLE_HEADER.size, descriptions[1]), b"mp4a")
    # Support the fixed 28-byte AudioSampleEntry layout only.
    if reader.read(sample, 8, 2) != b"\0\0":
        raise _Unsupported
    descriptor_box = reader.require((sample[0] + 28, sample[1]), b"esds")
    if reader.read(descriptor_box, 0, 4) != b"\0\0\0\0":
        raise _Unsupported
    descriptor_size = descriptor_box[1] - descriptor_box[0] - 4
    if not 0 < descriptor_size <= 1024:
        raise _Unsupported
    stream = _descriptor(reader.read(descriptor_box, 4, descriptor_size), 0x03)
    # Optional ES dependency, URL and clock-reference fields are uncommon
    # locally and require additional mapping.
    if len(stream) < 3 or stream[2] & 0xe0:
        raise _Unsupported
    decoder = _descriptor(stream[3:], 0x04)
    if len(decoder) < 13 or decoder[1] >> 2 != 5:
        raise _Unsupported
    if decoder[0] in (0x66, 0x67, 0x68):  # MPEG-2 AAC
        return
    if decoder[0] != 0x40:
        raise _Unsupported
    config = _descriptor(decoder[13:], 0x05)
    if not config or config[0] >> 3 not in _AAC_OBJECT_TYPES:
        raise _Unsupported


def _edit_list(reader: _IndexReader, track: _Box) -> Iterator[tuple[int, ...]] | None:
    edits = next(reader.boxes(track, b"edts"), None)
    return None if edits is None else reader.table(reader.require(edits, b"elst"), _EDIT_ENTRIES)


def _check_video_timeline(reader: _IndexReader, track: _Box) -> None:
    edits = _edit_list(reader, track)
    if edits is None:
        return
    # The backend can normalize away a leading empty edit. Only use the movie
    # clock for the audio table if video starts at movie time zero.
    for duration, media_start, rate, fraction in chain((next(edits),), edits):
        if duration == 0 or media_start < 0 or (rate, fraction) != (1, 0):
            raise _Unsupported


def _audio_target(reader: _IndexReader, movie: _Box, track: _Box, scale: int, target_ms: int) -> Fraction:
    target = Fraction(target_ms, 1000)
    edits = _edit_list(reader, track)
    if edits is None:
        return target * scale
    movie_scale = reader.timescale(reader.require(movie, b"mvhd"))
    movie_start = Fraction(0)
    for duration, media_start, rate, rate_fraction in edits:
        movie_end = movie_start + Fraction(duration, movie_scale)
        if movie_start <= target < movie_end:
            if media_start < 0 or (rate, rate_fraction) != (1, 0):
                raise _Unsupported
            return (target - movie_start) * scale + media_start
        movie_start = movie_end
    raise _Unsupported


def _has_long_gap(reader: _IndexReader, table: _Box, target: Fraction, scale: int) -> bool:
    remaining = target
    for count, duration in reader.table(reader.require(table, b"stts"), {0: _TIME_ENTRY}):
        if count == 0 or duration == 0:
            raise _Unsupported
        span = count * duration
        if remaining < span:
            return remaining % duration >= scale * _MIN_GAP_SECONDS
        remaining -= span
    return False


def needs_audio_bypass(path: Path, target_ms: int) -> bool:
    """Return true for a proven long AAC gap in a supported single-audio-track MP4."""
    if target_ms <= 0 or path.suffix.casefold() != ".mp4":
        return False
    try:
        with path.open("rb") as stream:
            reader = _IndexReader(stream)
            movie = reader.require((0, stream.seek(0, 2)), b"moov")
            if next(reader.boxes(movie, b"mvex"), None) is not None:
                return False
            audio_tracks = []
            video_tracks = []
            for track in reader.boxes(movie, b"trak"):
                media = reader.require(track, b"mdia")
                handler = reader.read(reader.require(media, b"hdlr"), 8, 4)
                if handler == b"soun":
                    audio_tracks.append((track, media))
                elif handler == b"vide":
                    video_tracks.append(track)
            if len(audio_tracks) != 1 or len(video_tracks) != 1:
                return False
            _check_video_timeline(reader, video_tracks[0])
            track, media = audio_tracks[0]
            table = reader.require(reader.require(media, b"minf"), b"stbl")
            if next(reader.boxes(table, b"ctts"), None) is not None:
                return False
            _check_aac(reader, table)
            scale = reader.timescale(reader.require(media, b"mdhd"))
            target = _audio_target(reader, movie, track, scale, target_ms)
            return _has_long_gap(reader, table, target, scale)
    except (OSError, ValueError, StopIteration, StructError, IndexError, KeyError):
        return False
