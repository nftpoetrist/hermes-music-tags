# hermes-music-tags

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for **your own music files**: the agent
can find tracks and albums by their tags (artist, album, title, genre, composer, year, file type, folder),
list an album with its track numbers, length and genre, point out tracks that lack a tag and albums with track
numbers missing or repeated, and give an overview of a whole collection.

Tags are read on your machine with [mutagen](https://github.com/quodlibet/mutagen), read-only. Nothing is
written, no program is run and nothing goes over the network. This plugin is not affiliated with mutagen or
with any music program or service.

## Tools

| Tool | What it does |
|---|---|
| `music_tags_search` | Tracks, or albums, by words in any tag or the path, artist (or album artist), album, title, genre, composer, years, file type (`flac`, `m4a`, `MP4`), a missing tag (`missing: genre`) or folder. Tracks come with title, artist, album, track and disc numbers, date, genre, composer, length, format and bitrate. Albums come with artist (or "various artists"), year or years, number of tracks and discs, length, the main genres, formats, folder, and the track numbers that the tags' totals say are missing or that appear twice. Ordered by artist, year, album, disc and track; paged with `limit` and `offset`. |
| `music_tags_overview` | For all the configured music or one folder: tracks, albums, artists, total length and size, formats, the artists with the most tracks and albums, genres, decades, how many tracks lack each main tag, and the first files that cannot be read and why. |

Questions they answer: "Which Miles Davis albums do I have?", "What did I add from the 1970s?", "Which tracks
have no genre?", "Is any album missing tracks?", "How much FLAC is in my library?", "What is on disc 2 of
Lemonade?"

They are offered to the model only while at least one path is configured and mutagen is installed.

## Install

```bash
hermes plugins install music-tags --enable
```

Hermes Agent 1.1.0 or later is needed.

This installs mutagen (`mutagen>=1.46.0,<2`) from PyPI. mutagen is licensed GPL-2.0-or-later; this plugin's
own code is MIT and does not include mutagen.

## Configure

```yaml
plugins:
  entries:
    music-tags:
      settings:
        paths:                  # music folders, or audio files
          - ~/Music
          - /Volumes/Archive/FLAC
```

A file named in `paths` is read whatever its name, and a folder named there is looked through whatever its name,
also when they are hidden or symbolic links. In these folders and their subfolders, the files read are those
ending in `.mp3`, `.flac`, `.ogg`, `.oga`, `.opus`, `.spx`, `.m4a`, `.m4b`, `.mp4`, `.aac`, `.wma`, `.asf`,
`.wav`, `.aif`, `.aiff`, `.aifc`, `.wv`, `.ape`, `.mpc`, `.tta`, `.tak`, `.ofr`, `.ofs`, `.dsf` and `.dff`; the
hidden folders, hidden files and symbolic links in them are skipped. A file reached by two paths is read once.
Anything that is not a regular file, such as a named pipe, is counted as unreadable and not read.

Files are named by their path inside the configured folder (`Miles Davis/Kind of Blue/01 So What.flac`); that is
also the `folder` the tools take. `folder` only narrows the search to a part of those files: a hidden folder or a
symbolic link, or anything below one, is not found by naming it either.

## How tags are read

- Every tag type is read into the same fields: title, artist, album, album artist, date, genre, track
  number, disc number and composer. ID3v2 (MP3, WAV, AIFF, DSF), Vorbis comments (FLAC, Ogg Vorbis, Opus,
  Speex), MP4 atoms (M4A, ALAC), APEv2 (WavPack, Monkey's Audio, Musepack, TAK, and on MP3 and TrueAudio
  files) and ASF (WMA) are all read.
- Several values in one field (two artists) are kept apart. Numbered ID3 genres (`(13)`) are named.
- Track and disc numbers are read as `3` or `3/12`; totals in tags of their own (`TRACKTOTAL`, `TOTALTRACKS`,
  `DISCTOTAL`, `TOTALDISCS`) are used when the number has none.
- When an MP3 file has both an ID3v2 and an ID3v1 tag, ID3v2 is the one read; ID3v1 only fills fields that
  ID3v2 lacks.
- Albums are the tracks with the same album and album artist. Tracks without an album artist are grouped by
  album and folder, so two artists' "Greatest Hits" stay apart and a compilation stays together.
- Words match regardless of case and accents: `beyonce` finds `Beyoncé`, `zeki muren` finds `Zeki Müren`.
- A file that cannot be read is counted and named with the reason, and reading goes on.

Not read: RIFF INFO chunks in WAV files (only their ID3 tags), lyrics, cover art and ratings. Tags are never
changed.

## Limits

Each call reads at most 50,000 files, looks through at most 50,000 folders, reads for at most 60 seconds and
answers with at most about 120,000 characters; anything left out is reported. A tag value is cut at 500
characters and a field keeps at most 20 values. Nothing is kept between calls; pass `folder` for big
collections.

## Tests

The plugin is written with Hermes's plugin SDK, `hermes_sdk`, which comes with Hermes Agent 1.1.0 and later and is not on
PyPI. Point `PYTHONPATH` at a Hermes Agent checkout, in a Python that has `pytest` and `pydantic`:

```bash
PYTHONPATH=/path/to/hermes-agent python -m pytest -c tests/pytest.ini tests
```

The tests use small files that ffmpeg wrote in eleven formats (`tests/data`, 51 KB; the WAV file's ID3 tag
was added with mutagen) and copies retagged with mutagen. They pass with mutagen 1.46.0, 1.47.0 and 1.48.1,
on Python 3.11 and 3.14.

Set `MUSIC_TAGS_REAL` to music files or folders to also read real files and compare every file's tags, track
number and length with [ffprobe](https://ffmpeg.org/ffprobe.html)'s. On 48 files that ffmpeg 9.0 wrote in 12
formats with four sets of tags, and the eleven test files, all 341 tag values and all 59 lengths agree. On
mutagen's own 100 test files, the differences are all explained: damaged files that mutagen reads and ffprobe
does not, artists with several values where ffprobe shows only the first, ID3v1 filling a gap, and lengths
of cut test files.

## License

MIT
