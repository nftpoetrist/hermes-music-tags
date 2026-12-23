"""Music file tags for Hermes: find tracks and albums by their tags and see what a collection holds, read-only.

Configure ``plugins.entries.music-tags.settings.paths`` with music folders or audio files (see README.md). The
plugin registers two fixed tools, offered to the model only while a path is configured and the mutagen package
is installed. Tags are read locally with mutagen; nothing is written and nothing goes over the network.
"""
from __future__ import annotations

import json
import logging

from . import library, schemas, tags

logger = logging.getLogger(__name__)

TOOLSET = "music_tags"
MAX_ARGUMENT_CHARS = 200


class _BadArgument(ValueError):
    pass


def _text(args: dict, keys: tuple[str, ...]) -> dict[str, str]:
    out = {}
    for key in keys:
        value = args.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if not isinstance(value, str) or len(value) > MAX_ARGUMENT_CHARS:
            raise _BadArgument(f"{key} must be text of at most {MAX_ARGUMENT_CHARS} characters")
        out[key] = value.strip()
    return out


def _number(args: dict, key: str, default: int | None, low: int, high: int) -> int | None:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise _BadArgument(f"{key} must be an integer from {low} to {high}")
    return value


def _choice(args: dict, key: str, choices: tuple[str, ...], default: str | None) -> str | None:
    value = args.get(key)
    if value is None or value == "":
        return default
    if value not in choices:
        raise _BadArgument(f"{key} must be one of: " + ", ".join(choices))
    return value


def register(ctx):
    def paths():
        return library.configured_paths(ctx.get_config("paths", default=[]))

    def music(args):
        chosen = paths()
        if not chosen:
            raise library.SettingsError("no paths are configured (plugins.entries.music-tags.settings.paths)")
        if not tags.available():
            raise library.SettingsError("the mutagen package is not installed")
        return library.Library(chosen, _text(args, ("folder",)).get("folder"))

    def search(args):
        wanted: dict = _text(args, ("words", "artist", "album", "title", "genre", "composer", "format"))
        if missing := _choice(args, "missing", library.MISSING, None):
            wanted["missing"] = missing
        for key in ("year_from", "year_to"):
            if (value := _number(args, key, None, 0, 9999)) is not None:
                wanted[key] = value
        group = _choice(args, "group", ("tracks", "albums"), "tracks")
        limit, offset = _number(args, "limit", 20, 1, 200), _number(args, "offset", 0, 0, 10_000_000)
        return library.search(music(args), wanted, group, limit, offset)

    def overview(args):
        return library.overview(music(args))

    def handler(name, work):
        def handle(args: dict, **kwargs) -> str:
            try:
                result = work(args or {})
            except (_BadArgument, library.SettingsError, library.LookupFailed) as exc:
                result = {"error": str(exc)}
            except Exception as exc:
                logger.warning("%s failed: %s", name, exc)
                result = {"error": f"{name} failed: {exc}"}
            return json.dumps(result, ensure_ascii=False)
        return handle

    def available() -> bool:
        try:
            return bool(paths()) and tags.available()
        except library.SettingsError:
            return False

    for name, schema, work, description in (
        ("music_tags_search", schemas.MUSIC_TAGS_SEARCH, search, "Find tracks and albums by their tags"),
        ("music_tags_overview", schemas.MUSIC_TAGS_OVERVIEW, overview, "Overview of a music collection"),
    ):
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=handler(name, work),
                          check_fn=available, description=description)
