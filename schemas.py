"""Tool schemas the model reads."""

from . import library

_FILTERS = {
    "words": {"type": "string", "description": "Words to find in any tag or the file's path."},
    "artist": {"type": "string", "description": "Words of the artist or album artist."},
    "album": {"type": "string", "description": "Words of the album."},
    "title": {"type": "string", "description": "Words of the track title."},
    "genre": {"type": "string", "description": "Words of the genre."},
    "composer": {"type": "string", "description": "Words of the composer."},
    "year_from": {"type": "integer", "minimum": 0, "maximum": 9999},
    "year_to": {"type": "integer", "minimum": 0, "maximum": 9999},
    "format": {"type": "string", "description": "A file type, by extension (flac, mp3, m4a) or format (FLAC, MP3)."},
    "missing": {"type": "string", "enum": list(library.MISSING),
                "description": "Only tracks without this tag, to find ones to fix."},
    "folder": {"type": "string",
               "description": "Only this folder inside a configured path, as the results name it (Artist/Album)."},
}

MUSIC_TAGS_SEARCH = {
    "name": "music_tags_search",
    "description": (
        "Find tracks or albums in the user's music files (MP3, FLAC, Ogg, Opus, M4A, WMA, WAV, AIFF, WavPack, "
        "Monkey's Audio and more) by their tags: words, artist, album, title, genre, composer, years, file type, "
        "a missing tag, or folder. Tracks come with title, artist, album, track and disc numbers, date, genre, "
        "length and format; albums with year, tracks, length, genre, folder, and track numbers missing or "
        "repeated. Ordered by artist, year, album and track. Words match regardless of case and accents. Read-only."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            **_FILTERS,
            "group": {"type": "string", "enum": ["tracks", "albums"], "description": "Default tracks."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Default 20."},
            "offset": {"type": "integer", "minimum": 0, "description": "Pass next_offset back to read on."},
        },
    },
}

MUSIC_TAGS_OVERVIEW = {
    "name": "music_tags_overview",
    "description": (
        "An overview of the user's music files, or of one folder: how many tracks, albums and artists, total "
        "length and size, file formats, the artists with the most tracks, genres, decades, how many tracks lack "
        "each main tag, and the files that cannot be read. Read-only."
    ),
    "parameters": {
        "type": "object",
        "properties": {"folder": _FILTERS["folder"]},
    },
}
