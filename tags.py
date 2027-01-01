"""Reading one audio file's tags with mutagen, in the same fields whatever the format: ID3 (MP3, WAV, AIFF,
DSF), Vorbis comments (FLAC, Ogg Vorbis, Opus, Speex), MP4 (M4A, M4B, ALAC), APEv2 (WavPack, Monkey's Audio,
Musepack, TAK) and ASF (WMA).

mutagen opens files read-only; nothing here writes.
"""
from __future__ import annotations

import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_VALUE_CHARS = 500  # of one tag value
MAX_VALUES = 20  # of one field, such as several artists
FIELDS = ("title", "artist", "album", "albumartist", "date", "genre", "track", "disc", "composer")


@dataclass
class Track:
    file: str
    path: Path
    format: str = ""
    tags: dict[str, list[str]] = field(default_factory=dict)  # field -> values
    track: int | None = None
    tracks: int | None = None  # in all, as the tags say
    disc: int | None = None
    discs: int | None = None
    duration: float | None = None  # seconds
    bitrate: int | None = None  # bits per second
    sample_rate: int | None = None
    channels: int | None = None
    size: int = 0

    def get(self, name: str) -> str:
        return "; ".join(self.tags.get(name, []))

    @property
    def year(self) -> int | None:
        found = re.match(r"\s*([0-9]{4})", self.get("date"))
        return int(found.group(1)) if found else None


def available() -> bool:
    try:
        import mutagen  # noqa: F401
    except ImportError:
        return False
    return True


# Where each field is kept, by tag type. Vorbis comment, APEv2 and ASF names are matched regardless of case.
_ID3 = {"title": ["TIT2"], "artist": ["TPE1"], "album": ["TALB"], "albumartist": ["TPE2"], "date": ["TDRC"],
        "genre": ["TCON"], "track": ["TRCK"], "disc": ["TPOS"], "composer": ["TCOM"]}
_VORBIS = {"title": ["title"], "artist": ["artist"], "album": ["album"],
           "albumartist": ["albumartist", "album artist", "album_artist"], "date": ["date", "year"],
           "genre": ["genre"], "track": ["tracknumber", "track"], "disc": ["discnumber", "disc"],
           "composer": ["composer"], "tracks": ["tracktotal", "totaltracks"], "discs": ["disctotal", "totaldiscs"]}
_MP4 = {"title": ["\u00a9nam"], "artist": ["\u00a9ART"], "album": ["\u00a9alb"], "albumartist": ["aART"],
        "date": ["\u00a9day"], "genre": ["\u00a9gen"], "track": ["trkn"], "disc": ["disk"], "composer": ["\u00a9wrt"]}
_APE = {"title": ["title"], "artist": ["artist"], "album": ["album"],
        "albumartist": ["album artist", "albumartist", "album_artist"],
        "date": ["year", "date"], "genre": ["genre"], "track": ["track"], "disc": ["disc"], "composer": ["composer"]}
_ASF = {"title": ["title"], "artist": ["author"], "album": ["wm/albumtitle"], "albumartist": ["wm/albumartist"],
        "date": ["wm/year", "date"], "genre": ["wm/genre"], "track": ["wm/tracknumber"], "disc": ["wm/partofset"],
        "composer": ["wm/composer"]}


def _clean(values: list[Any]) -> list[str]:
    out = []
    for value in values:
        for part in str(value).split("\x00"):  # several values in one, as ID3v2.4 and APEv2 write them
            part = " ".join(part.split())[:MAX_VALUE_CHARS]
            if part and part not in out:
                out.append(part)
    return out[:MAX_VALUES]


def _number(text: str) -> tuple[int | None, int | None]:
    """3, 03 or 3/12: the number and the total, as far as they are numbers."""
    found = re.fullmatch(r"\s*([0-9]{1,6})?\s*(?:/\s*([0-9]{1,6})\s*)?", text or "")
    if not found:
        return None, None
    return (int(found.group(1)) if found.group(1) else None), (int(found.group(2)) if found.group(2) else None)


def _id3(tags) -> dict[str, list[Any]]:
    """Fields from an ID3 tag as mutagen loads it (numbered genres such as (13) are already named then)."""
    out: dict[str, list[Any]] = {}
    for name, frame_ids in _ID3.items():
        for frame_id in frame_ids:
            if frames := tags.getall(frame_id):
                out[name] = [text for frame in frames for text in frame.text]
    return out


def _by_name(pairs: list[tuple[str, Any]], names: dict[str, list[str]]) -> dict[str, list[Any]]:
    """Fields from (name, value) pairs whose names are matched regardless of case; the first name found wins."""
    found: dict[str, list[Any]] = {}
    for key, value in pairs:
        found.setdefault(key.lower(), []).append(value)
    out = {}
    for name, keys in names.items():
        for key in keys:
            if found.get(key):
                out[name] = found[key]
                break
    return out


def _mp4(tags) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}
    for name, keys in _MP4.items():
        values = tags.get(keys[0])
        if not values:
            continue
        if name in ("track", "disc"):  # (number, total) pairs
            number, total = values[0] if isinstance(values[0], tuple) else (values[0], 0)
            out[name] = [f"{number}/{total}" if total else str(number)]
        else:
            out[name] = list(values)
    return out


def _fields(tags) -> dict[str, list[Any]]:
    from mutagen.apev2 import APEv2
    from mutagen.asf import ASFTags
    from mutagen.id3 import ID3
    from mutagen.mp4 import MP4Tags
    if tags is None:
        return {}
    if isinstance(tags, ID3):
        return _id3(tags)
    if isinstance(tags, MP4Tags):
        return _mp4(tags)
    if isinstance(tags, APEv2):
        return _by_name([(key, value) for key, value in tags.items() if value.kind == 0], _APE)  # text items
    if isinstance(tags, ASFTags):
        return _by_name([(key, value.value) for key, values in tags.items()
                         for value in (values if isinstance(values, list) else [values])
                         if isinstance(value.value, (str, int))], _ASF)
    if isinstance(tags, list):  # Vorbis comments: (name, value) pairs
        return _by_name([pair for pair in tags if isinstance(pair, tuple) and len(pair) == 2], _VORBIS)
    return {}


def read(path: Path, file: str) -> Track:
    """The tags and stream facts of one file. Raises an error the caller reports when mutagen cannot read it."""
    import mutagen
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):  # opening a named pipe would wait for a writer, maybe for ever
        raise ValueError("not a regular file")
    track = Track(file, path, size=info.st_size)
    audio = mutagen.File(path)
    if audio is None:
        raise ValueError("not an audio file mutagen knows")
    track.format = type(audio).__name__
    raw = _fields(audio.tags)
    if not raw:  # an APEv2 tag that the format's own reader does not look for, as on TrueAudio and MP3 files
        from mutagen.apev2 import APENoHeaderError, APEv2
        try:
            raw = _fields(APEv2(path))
        except APENoHeaderError:
            pass
    if raw and track.format in ("MP3", "TrueAudio"):
        # mutagen merges an ID3v1 tag at the end of the file into the ID3v2 tag at its start, and the v1 value can
        # win (a v1 year over a v2.3 TYER). The ID3v2 tag comes first; ID3v1 only fills what it lacks.
        from mutagen.id3 import ID3, ID3NoHeaderError
        try:
            raw.update(_id3(ID3(path, load_v1=False)))
        except ID3NoHeaderError:
            pass
    for name in FIELDS:
        if values := _clean(raw.get(name, [])):
            track.tags[name] = values
    if re.fullmatch(r"[0\-: T]*", track.get("date")):  # 0000 and the like: no date
        track.tags.pop("date", None)
    track.track, track.tracks = _number(track.get("track").split(";")[0])
    track.disc, track.discs = _number(track.get("disc").split(";")[0])
    for name in ("tracks", "discs"):  # totals in tags of their own (TRACKTOTAL) when the number has none
        if getattr(track, name) is None and (total := _clean(raw.get(name, []))):
            setattr(track, name, _number(total[0])[0])
    info = audio.info
    length = getattr(info, "length", None)
    track.duration = round(length, 3) if isinstance(length, (int, float)) and length > 0 else None
    for name in ("bitrate", "sample_rate", "channels"):
        value = getattr(info, name, None)
        setattr(track, name, int(value) if isinstance(value, (int, float)) and value > 0 else None)
    return track
