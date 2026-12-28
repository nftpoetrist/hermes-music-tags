"""What the tools answer: finding tracks and albums by their tags, and an overview of a music collection."""
from __future__ import annotations

import json
import os
import time as clock
import unicodedata
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from . import tags
from .tags import Track

SUFFIXES = (".mp3", ".flac", ".ogg", ".oga", ".opus", ".spx", ".m4a", ".m4b", ".mp4", ".aac", ".wma", ".asf",
            ".wav", ".aif", ".aiff", ".aifc", ".wv", ".ape", ".mpc", ".tta", ".tak", ".ofr", ".ofs", ".dsf", ".dff")
MAX_FILES = 50_000
WALK_BUDGET = 50_000  # folders looked through in one call
MAX_SECONDS = 60  # for reading the files in one call
MAX_RESULT = 120_000  # characters of one answer
MAX_LISTED = 30  # artists, genres and the like in an overview
MISSING = ("title", "artist", "album", "albumartist", "date", "genre", "track", "composer")


class SettingsError(ValueError):
    """The plugin settings are unusable."""


class LookupFailed(ValueError):
    """A folder asked for does not exist."""


def configured_paths(value: Any) -> list[Path]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise SettingsError("settings.paths must be a list of music folders or audio files")
    return [Path(p.strip()).expanduser() for p in value]


def fold(text: str) -> str:
    """For comparing: case and accents ignored, so that beyonce finds Beyoncé."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _audio(name: str) -> bool:
    return name.lower().endswith(SUFFIXES) and not name.startswith(".")


def _named(wanted: str, names: list[str]) -> list[str]:
    """The folder of that name; without one, those that differ only in case and accents."""
    return [wanted] if wanted in names else [name for name in names if fold(name) == fold(wanted)]


class Library:
    """The configured files for one call, read as they are found."""

    def __init__(self, paths: list[Path], folder: str | None):
        self.problems: list[str] = []
        self.unreadable: list[dict[str, str]] = []
        self.unreadable_count = 0
        self.folder = PurePosixPath(folder.strip("/")) if folder else None
        if self.folder and (self.folder.is_absolute() or ".." in self.folder.parts):
            raise LookupFailed("folder must be a folder inside a configured path, as the results name it")
        self.files = self._discover(paths)
        if self.folder and not self.files and not self.problems:
            raise LookupFailed(f"no audio files in a folder named {folder!r} in the configured paths")

    def _discover(self, paths: list[Path]) -> dict[str, Path]:
        """The audio files by the name the tools use: the path inside the configured folder."""
        found: dict[str, Path] = {}
        seen: set[str] = set()
        for root in paths:
            if root.is_file():
                candidates: Iterator[tuple[str, Path]] = iter([(root.name, root)])
                if self.folder:
                    continue
            elif root.is_dir():
                candidates = self._walk(root)
            else:
                self.problems.append(f"{root}: no such file or folder")
                continue
            for name, path in candidates:
                real = os.path.realpath(path)
                if real in seen:
                    continue
                seen.add(real)
                if len(found) >= MAX_FILES:
                    self.problems.append(f"only the first {MAX_FILES} audio files are read; pass folder")
                    return found
                if name in found:  # the same path inside two configured folders
                    name = f"{root.name}/{name}"
                number = 2
                while name in found:
                    name, number = f"{name} ({number})", number + 1
                found[name] = path
        return found

    def _walk(self, root: Path) -> Iterator[tuple[str, Path]]:
        """The audio files under *root*. A folder asked for only narrows this walk: it is found among the folders
        the walk goes into, never opened by its path, so it cannot name a hidden or linked one."""
        way = self.folder.parts if self.folder else ()
        folders = 0
        for folder, names, files in os.walk(root, onerror=lambda exc: self.problems.append(str(exc))):
            folders += 1
            if folders > WALK_BUDGET:
                self.problems.append(f"{root}: stopped looking after {WALK_BUDGET} folders")
                return
            names[:] = sorted(n for n in names if not n.startswith("."))  # os.walk does not go into links
            depth = len(Path(folder).relative_to(root).parts)
            if depth < len(way):
                names[:] = _named(way[depth], names)
                continue
            for name in sorted(files):
                path = Path(folder, name)
                if _audio(name) and not path.is_symlink():
                    yield path.relative_to(root).as_posix(), path

    def tracks(self) -> Iterator[Track]:
        end = clock.monotonic() + MAX_SECONDS
        for name, path in self.files.items():
            if clock.monotonic() > end:
                self.problems.append(f"{name} and the files after it were not read: more than {MAX_SECONDS} s; "
                                     "pass folder")
                return
            try:
                yield tags.read(path, name)
            except Exception as exc:  # mutagen raises many kinds of errors for damaged files
                self.unreadable_count += 1
                if len(self.unreadable) < 20:
                    error = f"{type(exc).__name__}: {exc}".replace(str(path), name)  # no paths outside the library
                    self.unreadable.append({"file": name, "error": error[:200]})

    def finish(self, out: dict[str, Any], list_unreadable: bool = False) -> dict[str, Any]:
        out = {"files": len(self.files), **out}
        if self.unreadable_count:
            out["unreadable"] = ({"files": self.unreadable_count, "first": self.unreadable} if list_unreadable
                                 else self.unreadable_count)
        if self.problems:
            out["problems"] = self.problems[:50]
        for most in (100, 50, 20, 10, 5, 2):
            if len(json.dumps(out, ensure_ascii=False)) <= MAX_RESULT:
                break
            out = _shorten(out, most)
            out["shortened"] = f"too long: only the first {most} entries of each list, and long texts are cut"
        return out


def _shorten(value: Any, most: int) -> Any:
    if isinstance(value, dict):
        return {key: _shorten(item, most) for key, item in list(value.items())[:most]}
    if isinstance(value, list):
        return [_shorten(item, most) for item in value[:most]]
    return value[:most * 50] + "…" if isinstance(value, str) and len(value) > most * 50 else value


def length(seconds: float | None) -> str:
    """3:05, or 1:02:03 for an hour or more."""
    if seconds is None:
        return ""
    whole = round(seconds)
    hours, rest = divmod(whole, 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60}:{rest % 60:02}"


# --- Finding tracks and albums ---------------------------------------------------------------------------

def _album_artist(track: Track) -> str:
    return track.get("albumartist") or (track.tags.get("artist") or [""])[0]


def album_key(track: Track) -> tuple[str, ...]:
    """Tracks of one album: the same album and album artist; without an album artist, the same album in the
    same folder (so two artists' Greatest Hits stay apart, and a compilation's tracks stay together)."""
    if albumartist := track.get("albumartist"):
        return fold(albumartist), fold(track.get("album"))
    return "", fold(track.get("album")), str(PurePosixPath(track.file).parent)


def matcher(wanted: dict[str, Any]):
    """A test for one track from the filters given."""
    tests = []
    if words := fold(wanted.get("words", "")).split():
        def text(track: Track) -> str:
            return fold(" ".join([*(track.get(name) for name in tags.FIELDS if name not in ("track", "disc")),
                                  track.file]))
        tests.append(lambda track, words=words: all(word in text(track) for word in words))
    for key, names in (("artist", ("artist", "albumartist")), ("album", ("album",)), ("title", ("title",)),
                       ("genre", ("genre",)), ("composer", ("composer",))):
        if words := fold(wanted.get(key, "")).split():
            tests.append(lambda track, words=words, names=names: all(
                word in fold(" ".join(track.get(name) for name in names)) for word in words))
    if "year_from" in wanted or "year_to" in wanted:
        low, high = wanted.get("year_from", 0), wanted.get("year_to", 9999)
        tests.append(lambda track: track.year is not None and low <= track.year <= high)
    if fmt := wanted.get("format", "").lower().lstrip("."):
        tests.append(lambda track: track.path.suffix.lower().lstrip(".") == fmt or track.format.lower() == fmt)
    if missing := wanted.get("missing"):
        tests.append(lambda track: not track.tags.get(missing))
    return lambda track: all(test(track) for test in tests)


def _track_row(track: Track) -> dict[str, Any]:
    out: dict[str, Any] = {"file": track.file}
    for name in ("title", "artist", "album", "albumartist", "date", "genre", "composer"):
        if value := track.get(name):
            out[name] = value
    if "albumartist" in out and out["albumartist"] == out.get("artist"):
        del out["albumartist"]
    for name, number, total in (("track", track.track, track.tracks), ("disc", track.disc, track.discs)):
        if number is not None:
            out[name] = f"{number}/{total}" if total else number
    if track.duration:
        out["length"] = length(track.duration)
    out["format"] = track.format
    if track.bitrate:
        out["kbps"] = round(track.bitrate / 1000)
    return out


def _track_order(track: Track):
    return (fold(_album_artist(track)), track.year or 0, fold(track.get("album")), track.disc or 0,
            track.track or 0, track.file)


def _albums(found: list[Track]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[Track]] = {}
    for track in found:
        if track.get("album"):
            groups.setdefault(album_key(track), []).append(track)
    rows = []
    for members in groups.values():
        members.sort(key=_track_order)
        first = members[0]
        artists = {fold(t.get("artist")) for t in members}
        row: dict[str, Any] = {"album": first.get("album"),
                               "artist": first.get("albumartist") or (first.get("artist") if len(artists) == 1
                                                                      else "various artists")}
        years = sorted({t.year for t in members if t.year})
        if years:
            row["year"] = years[0] if len(years) == 1 else f"{years[0]}-{years[-1]}"
        row["tracks"] = len(members)
        discs = sorted({t.disc for t in members if t.disc})
        if len(discs) > 1:
            row["discs"] = len(discs)
        total = sum(t.duration or 0 for t in members)
        if total:
            row["length"] = length(total)
        if genres := Counter(g for t in members for g in t.tags.get("genre", [])):
            row["genre"] = "; ".join(g for g, _ in genres.most_common(3))
        row["formats"] = dict(Counter(t.format for t in members))
        folders = {str(PurePosixPath(t.file).parent) for t in members}
        row["folder"] = folders.pop() if len(folders) == 1 else f"{len(folders)} folders"
        # Track numbers that the tags' totals say should be there but are not, disc by disc.
        gaps = []
        for disc in sorted({t.disc for t in members}, key=lambda d: d or 0):
            on_disc = [t for t in members if t.disc == disc]
            total_tracks = max((t.tracks or 0 for t in on_disc), default=0)
            have = {t.track for t in on_disc if t.track}
            if total_tracks and total_tracks <= 999:
                absent = [n for n in range(1, total_tracks + 1) if n not in have]
                gaps.extend(f"{disc}-{n}" if len(discs) > 1 else n for n in absent)
        if gaps:
            row["missing_tracks"] = gaps[:50]
        repeated = [n for n, c in Counter((t.disc, t.track) for t in members if t.track).items() if c > 1]
        if repeated:
            row["repeated_track_numbers"] = sorted(n for _, n in repeated)[:50]
        rows.append((_track_order(first)[:3], row))
    rows.sort(key=lambda pair: pair[0])
    return [row for _, row in rows]


def search(library: Library, wanted: dict[str, Any], group: str, limit: int, offset: int) -> dict[str, Any]:
    matches = matcher(wanted)
    found = sorted((track for track in library.tracks() if matches(track)), key=_track_order)
    out: dict[str, Any] = {"tracks_found": len(found)}
    rows = _albums(found) if group == "albums" else [_track_row(t) for t in found]
    if group == "albums":
        out["albums_found"] = len(rows)
        if without := sum(1 for t in found if not t.get("album")):
            out["tracks_without_album"] = without
    out[group] = rows[offset:offset + limit]
    if len(rows) > offset + limit:
        out["next_offset"] = offset + limit
    total = sum(t.duration or 0 for t in found)
    if total:
        out["length"] = length(total)
    return library.finish(out)


def overview(library: Library) -> dict[str, Any]:
    found = list(library.tracks())
    artists = Counter(_album_artist(t) for t in found if _album_artist(t))
    albums_by_artist: dict[str, set[str]] = {}
    for track in found:
        if track.get("album"):
            albums_by_artist.setdefault(_album_artist(track), set()).add(fold(track.get("album")))
    out: dict[str, Any] = {
        "tracks": len(found),
        "albums": len({album_key(t) for t in found if t.get("album")}),
        "artists": len(artists),
        "length": length(sum(t.duration or 0 for t in found)),
        "size_mb": round(sum(t.size for t in found) / 2**20, 1),
        "formats": dict(Counter(t.format for t in found).most_common()),
        "top_artists": [{"artist": name, "tracks": count, "albums": len(albums_by_artist.get(name, ()))}
                        for name, count in artists.most_common(MAX_LISTED)],
        "genres": dict(Counter(g for t in found for g in t.tags.get("genre", [])).most_common(MAX_LISTED)),
        "decades": dict(sorted(Counter(f"{t.year // 10 * 10}s" for t in found if t.year).items())),
        "missing": {name: n for name in MISSING if (n := sum(1 for t in found if not t.tags.get(name)))},
    }
    if len(artists) > MAX_LISTED:
        out["more_artists"] = len(artists) - MAX_LISTED
    return library.finish(out, list_unreadable=True)
