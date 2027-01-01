"""Music file tags for Hermes: find tracks and albums by their tags and see what a collection holds, read-only.

Configure ``plugins.entries.music-tags.settings.paths`` with music folders or audio files (see README.md). The
plugin declares two fixed tools, offered to the model only while a path is configured and the mutagen package
is installed. Tags are read locally with mutagen; nothing is written and nothing goes over the network.
"""
from __future__ import annotations

import functools
import logging

from hermes_sdk import Plugin, Services, ToolCall, ToolError

from . import library, schemas, tags

logger = logging.getLogger(__name__)
plugin = Plugin()

TOOLSET = "music_tags"


def _paths(services: Services):
    return library.configured_paths(services.settings.get("paths", []))


def _configured(services: Services) -> bool:
    try:
        return bool(_paths(services)) and tags.available()
    except library.SettingsError:
        return False


def _music(services: Services, folder: str | None) -> library.Library:
    chosen = _paths(services)
    if not chosen:
        raise library.SettingsError("no paths are configured (plugins.entries.music-tags.settings.paths)")
    if not tags.available():
        raise library.SettingsError("the mutagen package is not installed")
    return library.Library(chosen, folder)


def _tool(summary: str):
    """Declare a tool that answers with what went wrong instead of raising it."""
    def declare(work):
        @functools.wraps(work)
        def answer(ctx, args):
            try:
                return work(ctx, args)
            except (library.SettingsError, library.LookupFailed) as exc:
                return ToolError(str(exc))
            except Exception as exc:
                logger.warning("%s failed: %s", work.__name__, exc)
                return ToolError(f"{work.__name__} failed: {exc}")
        return plugin.tool(answer, available=_configured, toolset=TOOLSET, summary=summary)
    return declare


@_tool("Find tracks and albums by their tags")
def music_tags_search(ctx: ToolCall, args: schemas.Search) -> dict:
    """Find tracks or albums in the user's music files (MP3, FLAC, Ogg, Opus, M4A, WMA, WAV, AIFF, WavPack, Monkey's
    Audio and more) by their tags: words, artist, album, title, genre, composer, years, file type, a missing tag, or
    folder. Tracks come with title, artist, album, track and disc numbers, date, genre, length and format; albums with
    year, tracks, length, genre, folder, and track numbers missing or repeated. Ordered by artist, year, album and
    track. Words match regardless of case and accents. Read-only.
    """
    wanted = args.model_dump(exclude={"folder", "group", "limit", "offset"}, exclude_none=True)
    return library.search(_music(ctx.services, args.folder), wanted, args.group, args.limit, args.offset)


@_tool("Overview of a music collection")
def music_tags_overview(ctx: ToolCall, args: schemas.Overview) -> dict:
    """An overview of the user's music files, or of one folder: how many tracks, albums and artists, total length and
    size, file formats, the artists with the most tracks, genres, decades, how many tracks lack each main tag, and the
    files that cannot be read. Read-only.
    """
    return library.overview(_music(ctx.services, args.folder))
