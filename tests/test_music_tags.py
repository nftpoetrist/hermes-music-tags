"""Tests on small audio files that ffmpeg wrote (tests/data), and copies of them retagged here with mutagen.

Set ``MUSIC_TAGS_REAL`` to music files or folders (separated by the OS path separator) to also read real files
and compare every file's tags, track and disc numbers and length with ffprobe's.
"""
import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from hermes_sdk import ToolError
from hermes_sdk.testing import FakeServices, TestHost
from hermes_sdk.tools import ArgumentError

mutagen = pytest.importorskip("mutagen")

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data"
SONG = {"title": "Sabah Y\u0131ld\u0131z\u0131", "artist": "Zeki M\u00fcren", "album": "Alt\u0131n \u015eark\u0131lar",
        "albumartist": "Zeki M\u00fcren", "date": "1975", "genre": "T\u00fcrk Sanat M\u00fczi\u011fi",
        "track": "3/12", "disc": "1/2", "composer": "Sadettin Kaynak"}


@pytest.fixture(scope="module")
def plugin():
    sys.path.insert(0, str(ROOT.parent))
    try:
        return importlib.import_module(ROOT.name)
    finally:
        sys.path.remove(str(ROOT.parent))


@pytest.fixture(scope="module")
def tags(plugin):
    return sys.modules[f"{ROOT.name}.tags"]


@pytest.fixture(scope="module")
def library_module(plugin):
    return sys.modules[f"{ROOT.name}.library"]


def _host(plugin, **settings):
    return TestHost(plugin.plugin, services=FakeServices(settings=settings))


def _call(host, name, args):
    """A tool's answer as the model gets it: an error, or a result that survives JSON."""
    try:
        out = host.call_tool(name, args)
    except ArgumentError as refused:
        return {"error": str(refused)}
    return {"error": out.message} if isinstance(out, ToolError) else json.loads(json.dumps(out, allow_nan=False))


def _tools(plugin, *paths):
    def caller(name):
        def call(**args):
            with _host(plugin, paths=[str(p) for p in paths]) as host:
                return _call(host, name, args)
        return call
    return {tool.name: caller(tool.name) for tool in plugin.plugin.tools}


def _flac(path: Path, **fields):
    """A copy of the FLAC fixture at *path*, with only the Vorbis comments given (names as written)."""
    from mutagen.flac import FLAC
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(DATA / "song.flac", path)
    audio = FLAC(path)
    audio.delete()
    for key, value in fields.items():
        audio[key.replace("_", " ") if key == "album_artist" else key] = value
    audio.save()
    return path


def _mp3(path: Path, frames=(), v1=None, keep_v2=True):
    """A copy of the MP3 fixture at *path* with the ID3v2 frames given, and optionally an ID3v1 tag."""
    from mutagen.id3 import ID3
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(DATA / "song.mp3", path)
    tag = ID3(path)
    tag.delete()
    tag = ID3()
    for frame in frames:
        tag.add(frame)
    if keep_v2:
        tag.save(path, v1=0, v2_version=4)
    if v1 is not None:
        data = path.read_bytes()
        path.write_bytes(data + v1)
    return path


def _v1(title=b"", artist=b"", album=b"", year=b"", genre=255, track=0):
    def pad(text, size):
        return text[:size].ljust(size, b"\x00")
    return (b"TAG" + pad(title, 30) + pad(artist, 30) + pad(album, 30) + pad(year, 4) + pad(b"", 28) + b"\x00"
            + bytes([track, genre]))


def test_declares_its_tools_and_offers_them_only_while_configured(plugin, tags, monkeypatch):
    names, declared = [tool.name for tool in plugin.plugin.tools], (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    assert names == ["music_tags_search", "music_tags_overview"]
    assert all(f"  - {name}\n" in declared for name in names)
    assert {tool.toolset for tool in plugin.plugin.tools} == {"music_tags"}
    with _host(plugin) as host:
        settings = host.services.settings
        assert not any(map(host.is_tool_available, names))
        settings.set("paths", "~/Music")
        assert all(map(host.is_tool_available, names))
        monkeypatch.setattr(tags, "available", lambda: False)
        assert not any(map(host.is_tool_available, names))
        assert _call(host, "music_tags_overview", {})["error"] == "the mutagen package is not installed"
        monkeypatch.undo()
        settings.set("paths", [3])
        assert not any(map(host.is_tool_available, names))
        assert "settings.paths" in _call(host, "music_tags_search", {})["error"]
        settings.set("paths", [])
        assert "no paths" in _call(host, "music_tags_search", {})["error"]


# --- Reading tags, format by format ---------------------------------------------------------------------

@pytest.mark.parametrize("name, fmt, rate, kbps", [
    ("song.mp3", "MP3", 16000, 16), ("song-v23.mp3", "MP3", 16000, 16), ("song.flac", "FLAC", 8000, 49),
    ("song.opus", "OggOpus", None, 9), ("song.oga", "OggFLAC", 8000, None), ("song.m4a", "MP4", 8000, 18),
    ("song.wma", "ASF", 22050, 32), ("song.aiff", "AIFF", 8000, 128), ("song.wv", "WavPack", 8000, None),
    ("song.tta", "TrueAudio", 8000, None), ("song.wav", "WAVE", 8000, 384),  # 24-bit: WAVE_FORMAT_EXTENSIBLE
])
def test_every_format(tags, name, fmt, rate, kbps):
    track = tags.read(DATA / name, name)
    assert track.format == fmt
    assert {field: track.get(field) for field in tags.FIELDS} == SONG
    assert (track.track, track.tracks, track.disc, track.discs) == (3, 12, 1, 2)
    assert track.year == 1975 and track.size == (DATA / name).stat().st_size
    assert 0.29 <= track.duration <= 0.45  # encoders add a little at the start and end
    if fmt == "OggOpus" and tuple(mutagen.version) < (1, 48):
        kbps = None  # mutagen gives Opus a bitrate from 1.48.0 on
    assert track.sample_rate == rate and (round(track.bitrate / 1000) if track.bitrate else None) == kbps


@pytest.mark.parametrize("text, expected", [
    ("3", (3, None)), ("03", (3, None)), ("3/12", (3, 12)), (" 3 / 12 ", (3, 12)), ("/12", (None, 12)),
    ("", (None, None)), ("A", (None, None)), ("3 of 12", (None, None)), ("1234567", (None, None)),
])
def test_numbers(tags, text, expected):
    assert tags._number(text) == expected


def test_id3_genres_several_values_and_dates(tags, tmp_path):
    from mutagen.id3 import TCON, TDRC, TIT2, TPE1, TRCK
    path = _mp3(tmp_path / "a.mp3", [TIT2(encoding=3, text=["One", "One"]), TPE1(encoding=3, text=["A", "B"]),
                                     TCON(encoding=3, text=["(13)", "Rock", "17"]), TDRC(encoding=3, text="0000"),
                                     TRCK(encoding=3, text="x")])
    track = tags.read(path, "a.mp3")
    assert track.tags == {"title": ["One"], "artist": ["A", "B"], "genre": ["Pop", "Rock"], "track": ["x"]}
    assert track.get("artist") == "A; B" and track.track is None and track.year is None


def test_id3v1_only_fills_what_id3v2_lacks(tags, tmp_path):
    from mutagen.id3 import TIT2, TYER
    v1 = _v1(b"Old title", b"Old artist", b"Old album", b"1337", genre=8, track=4)
    only_v1 = tags.read(_mp3(tmp_path / "v1.mp3", keep_v2=False, v1=v1), "v1.mp3")
    assert only_v1.tags == {"title": ["Old title"], "artist": ["Old artist"], "album": ["Old album"],
                            "date": ["1337"], "genre": ["Jazz"], "track": ["4"]}
    # A v2.3-style TYER in the v2 tag and a different year in the v1 tag: the v2 year is the one.
    both = tags.read(_mp3(tmp_path / "both.mp3", [TIT2(encoding=3, text="New title"), TYER(encoding=3, text="2004")],
                          v1=v1), "both.mp3")
    assert both.get("title") == "New title" and both.get("date") == "2004" and both.get("album") == "Old album"


def test_vorbis_comment_names_and_totals(tags, tmp_path):
    path = _flac(tmp_path / "a.flac", TITLE="T", ARTIST=["A", "B"], album_artist="AA", YEAR="1999",
                 TRACKNUMBER="03", TRACKTOTAL="09", DISCNUMBER="2", TOTALDISCS="3", GENRE="Folk")
    track = tags.read(path, "a.flac")
    assert track.tags == {"title": ["T"], "artist": ["A", "B"], "albumartist": ["AA"], "date": ["1999"],
                          "genre": ["Folk"], "track": ["03"], "disc": ["2"]}
    assert (track.track, track.tracks, track.disc, track.discs) == (3, 9, 2, 3)
    assert tags.read(_flac(tmp_path / "b.flac", DATE="2001-02-03", YEAR="1999"), "b.flac").get("date") == "2001-02-03"
    # The other names of the totals; a total in the number wins; of several numbers, the first counts.
    other = tags.read(_flac(tmp_path / "c.flac", TRACKNUMBER=["5", "6"], TOTALTRACKS="8", DISCNUMBER="1/4",
                            DISCTOTAL="2"), "c.flac")
    assert (other.track, other.tracks, other.disc, other.discs) == (5, 8, 1, 4)


def test_stream_facts_and_files_mutagen_does_not_know(tags, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="not an audio file mutagen knows"):
        (tmp_path / "notes.txt").write_text("not music")
        tags.read(tmp_path / "notes.txt", "notes.txt")
    info = type("Info", (), {"length": 0.0, "bitrate": 0, "sample_rate": -1, "channels": 2.0})()
    monkeypatch.setattr(mutagen, "File", lambda path: type("Audio", (), {"info": info, "tags": None})())
    track = tags.read(DATA / "song.flac", "x.flac")
    assert (track.duration, track.bitrate, track.sample_rate, track.channels) == (None, None, None, 2)


def test_mp4_ape_and_asf_details(tags, tmp_path):
    from mutagen.apev2 import BINARY, APEv2, APEValue
    from mutagen.mp4 import MP4
    m4a = tmp_path / "a.m4a"
    shutil.copy(DATA / "song.m4a", m4a)
    audio = MP4(m4a)
    audio["trkn"], audio["disk"], audio["\u00a9gen"] = [(7, 0)], [(1, 1)], ["Jazz"]
    audio.save()
    track = tags.read(m4a, "a.m4a")
    assert (track.track, track.tracks, track.disc, track.discs, track.get("genre")) == (7, None, 1, 1, "Jazz")
    # An APEv2 tag on an MP3 file without ID3 is read too.
    mp3 = _mp3(tmp_path / "ape.mp3", keep_v2=False)
    ape = APEv2()
    ape["Title"], ape["Artist"], ape["Track"] = "Ape title", "X\x00Y", "5/6"
    ape["Genre"] = APEValue(b"\x89PNG", BINARY)  # not text: left out
    ape.save(mp3)
    track = tags.read(mp3, "ape.mp3")
    assert track.tags == {"title": ["Ape title"], "artist": ["X", "Y"], "track": ["5/6"]}


def test_long_and_many_values_are_cut(tags, tmp_path, monkeypatch):
    path = _flac(tmp_path / "a.flac", TITLE="x " * 400 + "end", ARTIST=[f"artist {n}" for n in range(30)])
    track = tags.read(path, "a.flac")
    assert len(track.get("title")) == tags.MAX_VALUE_CHARS and len(track.tags["artist"]) == tags.MAX_VALUES


# --- Finding tracks and albums --------------------------------------------------------------------------

@pytest.fixture
def music(tmp_path):
    root = tmp_path / "Music"
    blue = dict(ALBUM="Kind of Blue", ALBUMARTIST="Miles Davis", ARTIST="Miles Davis", DATE="1959", GENRE="Jazz")
    _flac(root / "Miles Davis/Kind of Blue/01 So What.flac", TITLE="So What", TRACKNUMBER="1/5", **blue)
    _flac(root / "Miles Davis/Kind of Blue/02 Freddie Freeloader.flac", TITLE="Freddie Freeloader",
          TRACKNUMBER="2/5", **blue)
    _flac(root / "Miles Davis/Kind of Blue/04 All Blues.flac", TITLE="All Blues", TRACKNUMBER="4/5",
          COMPOSER="Miles Davis", **blue)
    _flac(root / "Miles Davis/Kind of Blue/04 copy.flac", TITLE="All Blues (copy)", TRACKNUMBER="4/5", **blue)
    beyonce = dict(ALBUM="Lemonade", ARTIST="Beyonc\u00e9", DATE="2016-04-23", GENRE="R&B")
    _flac(root / "Beyonce/Lemonade/1-01 Pray You Catch Me.flac", TITLE="Pray You Catch Me", TRACKNUMBER="1",
          DISCNUMBER="1/2", **beyonce)
    _flac(root / "Beyonce/Lemonade/2-01 Formation.flac", TITLE="Formation", TRACKNUMBER="1", DISCNUMBER="2/2",
          **beyonce)
    _flac(root / "Compilations/Now 1/01.flac", TITLE="Song A", ARTIST="Artist A", ALBUM="Now 1", DATE="1983")
    _flac(root / "Compilations/Now 1/02.flac", TITLE="Song B", ARTIST="Artist B", ALBUM="Now 1", DATE="1983")
    _flac(root / "Queen/Greatest Hits/01.flac", TITLE="Bohemian Rhapsody", ARTIST="Queen", ALBUM="Greatest Hits",
          DATE="1981")
    _flac(root / "ABBA/Greatest Hits/01.flac", TITLE="SOS", ARTIST="ABBA", ALBUM="Greatest Hits", DATE="1975")
    _flac(root / "Unsorted/untitled.flac")
    shutil.copy(DATA / "song.mp3", root / "Unsorted/song.mp3")
    (root / "Unsorted/broken.flac").write_bytes(b"fLaC" + b"\x00" * 100)
    (root / "Unsorted/notes.txt").write_text("not music")
    return root


@pytest.fixture
def tools(plugin, music):
    return _tools(plugin, music)


def _files(out, key="tracks"):
    return [row["file"] for row in out[key]]


def test_tracks_in_order_with_their_details(tools):
    out = tools["music_tags_search"](limit=200)
    assert out["files"] == 13 and out["tracks_found"] == 12 and out["unreadable"] == 1
    assert _files(out) == [
        "Unsorted/untitled.flac", "ABBA/Greatest Hits/01.flac", "Compilations/Now 1/01.flac",
        "Compilations/Now 1/02.flac", "Beyonce/Lemonade/1-01 Pray You Catch Me.flac",
        "Beyonce/Lemonade/2-01 Formation.flac", "Miles Davis/Kind of Blue/01 So What.flac",
        "Miles Davis/Kind of Blue/02 Freddie Freeloader.flac", "Miles Davis/Kind of Blue/04 All Blues.flac",
        "Miles Davis/Kind of Blue/04 copy.flac", "Queen/Greatest Hits/01.flac", "Unsorted/song.mp3"]
    assert out["tracks"][8] == {
        "file": "Miles Davis/Kind of Blue/04 All Blues.flac", "title": "All Blues", "artist": "Miles Davis",
        "album": "Kind of Blue", "date": "1959", "genre": "Jazz", "composer": "Miles Davis", "track": "4/5",
        "length": "0:00", "format": "FLAC", "kbps": out["tracks"][8]["kbps"]}
    assert "albumartist" not in out["tracks"][11]  # the same as the artist
    assert out["tracks"][5]["disc"] == "2/2" and out["tracks"][5]["track"] == 1
    assert out["length"] == "0:04"


@pytest.mark.parametrize("args, files", [
    ({"artist": "beyonce"}, ["Beyonce/Lemonade/1-01 Pray You Catch Me.flac", "Beyonce/Lemonade/2-01 Formation.flac"]),
    ({"artist": "BEYONC\u00c9"}, ["Beyonce/Lemonade/1-01 Pray You Catch Me.flac",
                                  "Beyonce/Lemonade/2-01 Formation.flac"]),
    ({"words": "miles blues"}, ["Miles Davis/Kind of Blue/04 All Blues.flac", "Miles Davis/Kind of Blue/04 copy.flac"]),
    ({"words": "miles blue"}, ["Miles Davis/Kind of Blue/01 So What.flac",
                               "Miles Davis/Kind of Blue/02 Freddie Freeloader.flac",
                               "Miles Davis/Kind of Blue/04 All Blues.flac", "Miles Davis/Kind of Blue/04 copy.flac"]),
    ({"words": "unsorted"}, ["Unsorted/untitled.flac", "Unsorted/song.mp3"]),
    ({"title": "all blues"}, ["Miles Davis/Kind of Blue/04 All Blues.flac", "Miles Davis/Kind of Blue/04 copy.flac"]),
    ({"album": "greatest"}, ["ABBA/Greatest Hits/01.flac", "Queen/Greatest Hits/01.flac"]),
    ({"genre": "r&b"}, ["Beyonce/Lemonade/1-01 Pray You Catch Me.flac", "Beyonce/Lemonade/2-01 Formation.flac"]),
    ({"composer": "kaynak"}, ["Unsorted/song.mp3"]),
    ({"artist": "zeki muren"}, ["Unsorted/song.mp3"]),
    ({"year_from": 1980, "year_to": 1990}, ["Compilations/Now 1/01.flac", "Compilations/Now 1/02.flac",
                                            "Queen/Greatest Hits/01.flac"]),
    ({"year_to": 1960}, ["Miles Davis/Kind of Blue/01 So What.flac",
                         "Miles Davis/Kind of Blue/02 Freddie Freeloader.flac",
                         "Miles Davis/Kind of Blue/04 All Blues.flac", "Miles Davis/Kind of Blue/04 copy.flac"]),
    ({"format": "mp3"}, ["Unsorted/song.mp3"]),
    ({"format": ".MP3"}, ["Unsorted/song.mp3"]),
    ({"format": "flac", "missing": "title"}, ["Unsorted/untitled.flac"]),
    ({"missing": "composer", "genre": "jazz"}, ["Miles Davis/Kind of Blue/01 So What.flac",
                                                "Miles Davis/Kind of Blue/02 Freddie Freeloader.flac",
                                                "Miles Davis/Kind of Blue/04 copy.flac"]),
    ({"folder": "Beyonce"}, ["Beyonce/Lemonade/1-01 Pray You Catch Me.flac", "Beyonce/Lemonade/2-01 Formation.flac"]),
    ({"folder": "/Compilations/Now 1/"}, ["Compilations/Now 1/01.flac", "Compilations/Now 1/02.flac"]),
    ({"artist": "nobody"}, []),
])
def test_filters(tools, args, files):
    assert _files(tools["music_tags_search"](**args)) == files


def test_albums(tools):
    out = tools["music_tags_search"](group="albums")
    assert out["albums_found"] == 6 and out["tracks_without_album"] == 1 and out["tracks_found"] == 12
    albums = {(a["artist"], a["album"]): a for a in out["albums"]}
    assert list(albums) == [("ABBA", "Greatest Hits"), ("various artists", "Now 1"), ("Beyonc\u00e9", "Lemonade"),
                            ("Miles Davis", "Kind of Blue"), ("Queen", "Greatest Hits"),
                            (SONG["albumartist"], SONG["album"])]
    assert albums[("Miles Davis", "Kind of Blue")] == {
        "album": "Kind of Blue", "artist": "Miles Davis", "year": 1959, "tracks": 4, "length": "0:01",
        "genre": "Jazz", "formats": {"FLAC": 4}, "folder": "Miles Davis/Kind of Blue", "missing_tracks": [3, 5],
        "repeated_track_numbers": [4]}
    lemonade = albums[("Beyonc\u00e9", "Lemonade")]
    assert lemonade["discs"] == 2 and lemonade["year"] == 2016 and "missing_tracks" not in lemonade
    assert albums[("various artists", "Now 1")]["folder"] == "Compilations/Now 1"
    assert albums[(SONG["albumartist"], SONG["album"])]["missing_tracks"] == [1, 2] + list(range(4, 13))
    assert "discs" not in albums[(SONG["albumartist"], SONG["album"])]  # disc 1 of 2, but only disc 1 is here


def test_album_years_formats_and_lengths(tags, library_module):
    def track(file, date):
        return tags.Track(file, Path(file), format="MP4", tags={"album": ["A"], "albumartist": ["B"], "date": [date]})
    rows = library_module._albums([track("x/1.m4a", "1990"), track("x/2.m4a", "1993-05-01")])
    assert rows[0]["year"] == "1990-1993"
    m4a = tags.read(DATA / "song.m4a", "song.m4a")
    assert library_module.matcher({"format": "mp4"})(m4a) and library_module.matcher({"format": "m4a"})(m4a)
    assert not library_module.matcher({"format": "mp3"})(m4a)
    assert [library_module.length(s) for s in (None, 59.6, 3723, 36000)] == ["", "1:00", "1:02:03", "10:00:00"]


def test_pages(tools):
    first = tools["music_tags_search"](limit=5)
    assert len(first["tracks"]) == 5 and first["next_offset"] == 5
    last = tools["music_tags_search"](limit=2, offset=10)
    assert len(last["tracks"]) == 2 and "next_offset" not in last
    assert tools["music_tags_search"](group="albums", limit=2, offset=4)["albums"][0]["artist"] == "Queen"


def test_overview(tools):
    out = tools["music_tags_overview"]()
    assert {k: out[k] for k in ("files", "tracks", "albums", "artists", "length", "formats", "decades", "missing")} == {
        "files": 13, "tracks": 12, "albums": 6, "artists": 7, "length": "0:04", "formats": {"FLAC": 11, "MP3": 1},
        "decades": {"1950s": 4, "1970s": 2, "1980s": 3, "2010s": 2},
        "missing": {"title": 1, "artist": 1, "album": 1, "albumartist": 7, "date": 1, "genre": 5, "track": 5,
                    "composer": 10}}
    assert out["top_artists"][0] == {"artist": "Miles Davis", "tracks": 4, "albums": 1}
    assert out["genres"] == {"Jazz": 4, "R&B": 2, SONG["genre"]: 1}
    assert out["unreadable"]["files"] == 1
    assert out["unreadable"]["first"][0]["file"] == "Unsorted/broken.flac"
    assert str(Path.home()) not in json.dumps(out) and "/tmp" not in json.dumps(out)
    assert tools["music_tags_overview"](folder="Beyonce")["tracks"] == 2


def test_overview_lists_and_unreadable_files(plugin, library_module, music, monkeypatch):
    monkeypatch.setattr(library_module, "MAX_LISTED", 2)
    out = _tools(plugin, music)["music_tags_overview"]()
    assert len(out["top_artists"]) == 2 and out["more_artists"] == 5 and len(out["genres"]) == 2
    for n in range(24):
        (music / f"Unsorted/broken{n:02}.flac").write_bytes(b"fLaC" + b"\x00" * 100)
    out = _tools(plugin, music)["music_tags_overview"]()
    assert out["unreadable"]["files"] == 25 and len(out["unreadable"]["first"]) == 20
    assert _tools(plugin, music)["music_tags_search"]()["unreadable"] == 25


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a file its owner cannot read")
def test_errors_name_files_without_their_paths(plugin, tmp_path):
    locked = _flac(tmp_path / "Music/locked.flac", TITLE="locked")
    locked.chmod(0)
    try:
        out = _tools(plugin, tmp_path / "Music")["music_tags_overview"]()
    finally:
        locked.chmod(0o644)
    error = out["unreadable"]["first"][0]
    assert error["file"] == "locked.flac" and "locked.flac" in error["error"] and str(tmp_path) not in error["error"]


@pytest.mark.parametrize("tool, args, message", [
    ("music_tags_search", {"artist": 3}, "artist: Input should be a valid string"),
    ("music_tags_search", {"words": "x" * 201}, "at most 200"),
    ("music_tags_search", {"group": "artists"}, "group: Input should be 'tracks' or 'albums'"),
    ("music_tags_search", {"missing": "lyrics"}, "missing: Input should be 'title', "),
    ("music_tags_search", {"limit": 0}, "limit: Input should be greater than or equal to 1"),
    ("music_tags_search", {"limit": True}, "limit: Input should be a valid integer"),
    ("music_tags_search", {"year_from": "1990"}, "year_from: Input should be a valid integer"),
    ("music_tags_search", {"folder": "../elsewhere"}, "folder must be a folder inside a configured path"),
    ("music_tags_overview", {"folder": "No Such Artist"}, "no audio files in a folder named 'No Such Artist'"),
])
def test_bad_arguments(tools, tool, args, message):
    assert message in tools[tool](**args)["error"]


def test_errors_come_back_as_answers(tools, library_module, monkeypatch):
    assert tools["music_tags_overview"](folder="nope")["error"].startswith("no ")
    monkeypatch.setattr(library_module, "overview", lambda *args: 1 / 0)
    assert tools["music_tags_overview"]()["error"] == "music_tags_overview failed: division by zero"


def test_empty_and_unknown_arguments_count_as_not_given(tools):
    plain = tools["music_tags_search"](artist="miles")
    assert plain["tracks"]
    assert tools["music_tags_search"](artist=" miles ", genre="", missing=None, group=None, limit=20.0, unknown=1) == plain
    assert tools["music_tags_overview"](folder=" Queen ") == tools["music_tags_overview"](folder="Queen")


# --- Files, safety and limits ------------------------------------------------------------------------------

def test_files_folders_names_and_links(plugin, tmp_path):
    _flac(tmp_path / "a/x/song.flac", TITLE="A")
    _flac(tmp_path / "b/x/song.flac", TITLE="B")
    _flac(tmp_path / "a/.hidden/song.flac", TITLE="hidden")
    _flac(tmp_path / "a/.song.flac", TITLE="hidden")
    (tmp_path / "a/linked.flac").symlink_to(_flac(tmp_path / "elsewhere/song.flac", TITLE="linked"))
    single = _flac(tmp_path / "c/One Song.FLAC", TITLE="single")
    tools = _tools(plugin, tmp_path / "a", tmp_path / "b", single, tmp_path / "a", tmp_path / "missing")
    out = tools["music_tags_search"]()
    assert sorted((t["file"], t["title"]) for t in out["tracks"]) == [
        ("One Song.FLAC", "single"), ("b/x/song.flac", "B"), ("x/song.flac", "A")]
    assert out["problems"] == [f"{tmp_path / 'missing'}: no such file or folder"]


def test_what_the_settings_name_is_read_whatever_its_name(plugin, tmp_path):
    """Folders are filtered inside; a file or folder the user names is not, also when it is hidden or a link."""
    any_name, hidden = _flac(tmp_path / "1/any.data", TITLE="x"), _flac(tmp_path / "2/.s.flac", TITLE="x")
    link, linked, dotted = tmp_path / "l.data", tmp_path / "linked", tmp_path / ".dotted"
    link.symlink_to(_flac(tmp_path / "3/s.flac", TITLE="x"))
    linked.symlink_to(_flac(tmp_path / "4/s.flac", TITLE="x").parent, target_is_directory=True)
    for name in ("s.flac", ".s.flac", "s.data", ".in/s.flac"):
        _flac(dotted / name, TITLE="x")
        _flac(tmp_path / "4" / name, TITLE="x")
    (dotted / "link.flac").symlink_to(tmp_path / "3/s.flac")
    out = _tools(plugin, any_name, hidden, link, dotted, linked)["music_tags_search"]()
    assert sorted(_files(out)) == sorted(["any.data", ".s.flac", "l.data", "s.flac", "linked/s.flac"])
    assert "problems" not in out


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes on this system")
def test_a_named_pipe_is_reported_and_never_waited_for(plugin, tmp_path):
    _flac(tmp_path / "a/x.flac", TITLE="x")
    os.mkfifo(tmp_path / "a/pipe.flac")
    tools, done = _tools(plugin, tmp_path / "a"), {}
    calls = {"music_tags_search": {}, "music_tags_overview": {}}

    def call():
        done.update({name: tools[name](**args) for name, args in calls.items()})

    thread = threading.Thread(target=call, daemon=True)  # opening the pipe would wait for a writer
    thread.start()
    thread.join(10)
    assert done, "a tool waits for the pipe"
    assert done["music_tags_search"]["unreadable"] == 1 and _files(done["music_tags_search"]) == ["x.flac"]
    assert done["music_tags_overview"]["unreadable"] == {
        "files": 1, "first": [{"file": "pipe.flac", "error": "ValueError: not a regular file"}]}


@pytest.fixture
def partly_hidden(tmp_path):
    """A library with hidden folders and links, at the top and below; what they hold is titled secret."""
    root = tmp_path / "Music"
    _flac(root / "Open/a.flac", TITLE="a", ALBUM="Open")
    _flac(root / "Open/Sub/b.flac", TITLE="b", ALBUM="Open")
    for place in ("Music/.hidden", "Music/.hidden/Sub", "Music/Open/.private", "Music/Open/.private/Sub", "outside",
                  "outside/Sub"):
        _flac(tmp_path / place / "c.flac", TITLE="secret", ALBUM="secret")
    (root / "Link").symlink_to(tmp_path / "outside", target_is_directory=True)
    (root / "Open/Inner").symlink_to(root / ".hidden", target_is_directory=True)
    (root / "Loop").symlink_to(root, target_is_directory=True)
    return root


@pytest.mark.parametrize("folder", [
    ".hidden", "/.hidden/", "./.hidden", ".hidden/Sub", "Open/.private", "Open/.private/Sub", "Open/./.private", "Link",
    "link", "Link/Sub", "Open/Inner", "Open/Inner/Sub", "Loop", "Loop/Open", "Loop/.hidden", "Open/a.flac",
])
def test_folder_reaches_nothing_the_whole_library_leaves_out(plugin, partly_hidden, folder):
    tools = _tools(plugin, partly_hidden)
    for out in (tools["music_tags_search"](folder=folder), tools["music_tags_search"](folder=folder, group="albums"),
                tools["music_tags_overview"](folder=folder)):
        assert out == {"error": f"no audio files in a folder named {folder!r} in the configured paths"}


@pytest.mark.parametrize("folder, files", [
    (None, ["Open/Sub/b.flac", "Open/a.flac"]), ("/", ["Open/Sub/b.flac", "Open/a.flac"]),
    ("Open", ["Open/Sub/b.flac", "Open/a.flac"]), ("./Open/", ["Open/Sub/b.flac", "Open/a.flac"]),
    ("Open/Sub", ["Open/Sub/b.flac"]), ("open/SUB", ["Open/Sub/b.flac"]),
])
def test_folder_narrows_the_whole_library(plugin, partly_hidden, folder, files):
    args = {"folder": folder} if folder else {}
    tools = _tools(plugin, partly_hidden)
    searched, over = tools["music_tags_search"](**args), tools["music_tags_overview"](**args)
    assert sorted(_files(searched)) == files and over["tracks"] == over["files"] == len(files)
    assert "problems" not in searched and "problems" not in over
    assert "secret" not in json.dumps([searched, over, tools["music_tags_search"](group="albums", **args)])


def test_a_configured_folder_may_itself_be_hidden_or_a_link(plugin, partly_hidden):
    hidden = _tools(plugin, partly_hidden / ".hidden")["music_tags_search"](folder="Sub")
    linked = _tools(plugin, partly_hidden / "Link")["music_tags_search"](folder="Sub")
    assert _files(hidden) == _files(linked) == ["Sub/c.flac"]


def test_folder_names_match_exactly_first_then_by_case_and_accents(library_module):
    named = library_module._named
    decomposed = "Beyonce\u0301"  # as macOS disks may hold it
    assert named("Beyonc\u00e9", ["ABBA", decomposed]) == named("beyonce", ["ABBA", decomposed]) == [decomposed]
    assert named("abba", ["ABBA", "abba"]) == ["abba"] and named("Abba", ["ABBA", "abba"]) == ["ABBA", "abba"]
    assert named("AB", ["ABBA"]) == []


def test_reads_nothing_but_audio_files_and_writes_nothing(plugin, music, monkeypatch):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in music.rglob("*") if p.is_file()}

    def no_network(*args, **kwargs):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    tools = _tools(plugin, music)
    assert tools["music_tags_search"](group="albums")["albums_found"] == 6
    assert tools["music_tags_overview"]()["tracks"] == 12
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in music.rglob("*") if p.is_file()} == before


def test_limits(plugin, library_module, music, monkeypatch):
    monkeypatch.setattr(library_module, "MAX_FILES", 3)
    out = _tools(plugin, music)["music_tags_overview"]()
    assert out["files"] == 3 and out["problems"] == ["only the first 3 audio files are read; pass folder"]
    monkeypatch.setattr(library_module, "MAX_FILES", 100)
    monkeypatch.setattr(library_module, "WALK_BUDGET", 2)
    out = _tools(plugin, music)["music_tags_overview"]()
    assert out["problems"] == [f"{music}: stopped looking after 2 folders"]
    assert "problems" not in _tools(plugin, music / "Beyonce")["music_tags_overview"]()  # Beyonce and Lemonade
    monkeypatch.setattr(library_module, "WALK_BUDGET", 1)
    assert _tools(plugin, music / "Beyonce")["music_tags_overview"]()["problems"]
    out = _tools(plugin, music)["music_tags_overview"](folder="Beyonce")
    assert out["files"] == 0 and out["problems"] == [f"{music}: stopped looking after 1 folders"]
    monkeypatch.setattr(library_module, "WALK_BUDGET", 3)  # Music, Beyonce, Lemonade: the way there and no more
    assert "problems" not in _tools(plugin, music)["music_tags_overview"](folder="Beyonce")
    monkeypatch.setattr(library_module, "WALK_BUDGET", 100)
    monkeypatch.setattr(library_module, "MAX_SECONDS", -1)
    out = _tools(plugin, music)["music_tags_overview"]()
    assert out["tracks"] == 0 and out["problems"][0].endswith("were not read: more than -1 s; pass folder")


def test_long_answers_are_shortened(plugin, library_module, tmp_path):
    for n in range(200):
        _flac(tmp_path / f"m/{n:03}.flac", TITLE=f"title {n} " + "word " * 80, ARTIST=f"artist {n}",
              ALBUM=f"album {n} " + "word " * 80)
    out = _tools(plugin, tmp_path / "m")["music_tags_search"](limit=200)
    assert len(json.dumps(out, ensure_ascii=False)) <= library_module.MAX_RESULT and "shortened" in out


def test_hostile_files_stay_fast(plugin, tmp_path):
    folder = tmp_path / "hostile"
    folder.mkdir()
    (folder / "zeros.mp3").write_bytes(b"\x00" * 20_000_000)
    (folder / "sync.mp3").write_bytes(b"\xff\xfb" * 5_000_000)
    (folder / "id3.mp3").write_bytes(b"ID3\x04\x00\x00\x7f\x7f\x7f\x7f" + b"\x00" * 1_000_000)
    (folder / "blocks.flac").write_bytes(b"fLaC" + b"\x06\xff\xff\xff" + b"\x00" * 1_000_000)
    (folder / "atoms.m4a").write_bytes(b"\x00\x00\x00\x08moov" * 500_000)
    (folder / "pages.ogg").write_bytes((b"OggS\x00\x02" + b"\x00" * 20 + b"\x01\x00") * 300_000)
    (folder / "ape.wv").write_bytes(b"wvpk" + b"\x00" * 28 + b"APETAGEX" + b"\xff" * 1_000_000)
    deep = folder
    for _ in range(200):
        deep = deep / "d"
    deep.mkdir(parents=True)
    shutil.copy(DATA / "song.flac", deep / "deep.flac")
    for n in range(300):
        shutil.copy(DATA / "song.opus", folder / f"many{n}.opus")
    tools = _tools(plugin, folder)
    start = time.monotonic()
    searched = tools["music_tags_search"](words="zzz")
    over = tools["music_tags_overview"]()
    assert time.monotonic() - start < 60
    assert "error" not in searched and over["tracks"] >= 301 and over["files"] == 308


# --- Real files -------------------------------------------------------------------------------------------

def _real_files():
    roots = [Path(p) for p in os.environ.get("MUSIC_TAGS_REAL", "").split(os.pathsep) if p]
    return sorted({p for root in roots for p in ([root] if root.is_file() else root.rglob("*")) if p.is_file()})


@pytest.mark.skipif(not _real_files(), reason="set MUSIC_TAGS_REAL to compare real files with ffprobe")
def test_real_files_agree_with_ffprobe(tags):
    if not shutil.which("ffprobe"):
        pytest.skip("ffprobe is not installed")
    keys = {"title": ["title"], "artist": ["artist"], "album": ["album"], "albumartist": ["album_artist"],
            "date": ["date"], "genre": ["genre"], "composer": ["composer"]}
    compared, values, differences = 0, 0, []
    for path in _real_files():
        try:
            mine = tags.read(path, path.name)
        except Exception:
            continue
        probe = json.loads(subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format",
                                           "-show_streams", str(path)], capture_output=True, text=True).stdout or "{}")
        if not probe.get("format"):
            continue
        theirs = {}
        for stream in probe.get("streams", [])[:1]:
            theirs.update({k.lower(): v for k, v in (stream.get("tags") or {}).items()})
        theirs.update({k.lower(): v for k, v in (probe["format"].get("tags") or {}).items()})
        for name, names in keys.items():
            value = next((theirs[k] for k in names if k in theirs), "")
            value = "; ".join(part.strip() for part in value.split(";") if part.strip())
            if " ".join(mine.get(name).split()) != " ".join(value.split()):
                differences.append((path.name, name, mine.get(name), value))
            values += bool(value)
        for name in ("track", "disc"):
            text = theirs.get(name, "")
            if tags._number(text)[0] != getattr(mine, name):
                differences.append((path.name, name, getattr(mine, name), text))
        seconds = float(probe["format"].get("duration") or 0)
        if mine.duration and seconds and abs(mine.duration - seconds) > max(0.15, 0.01 * seconds):
            differences.append((path.name, "length", mine.duration, seconds))
        compared += 1
    print(f"\n{compared} files and {values} tag values compared with ffprobe; differences: {differences}")
    assert compared and not differences
