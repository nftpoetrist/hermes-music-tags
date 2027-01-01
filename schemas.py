"""What the model can pass to each tool."""

from typing import Annotated, Literal

from hermes_sdk import ToolParams
from pydantic import Field, model_validator

from . import library

MAX_ARGUMENT_CHARS = 200

Folder = Annotated[str | None, Field(max_length=MAX_ARGUMENT_CHARS, description=(
    "Only this folder inside a configured path, as the results name it (Artist/Album)."))]
Year = Annotated[int | None, Field(ge=0, le=9999)]


def _words(description: str):
    return Field(None, max_length=MAX_ARGUMENT_CHARS, description=description)


class _Params(ToolParams, extra="ignore", str_strip_whitespace=True):
    @model_validator(mode="before")
    @classmethod
    def _leave_out_empty(cls, values):
        """Models send null or "" for an argument they do not use."""
        return {key: value for key, value in values.items()
                if value is not None and not (isinstance(value, str) and not value.strip())}


class Search(_Params):
    words: str | None = _words("Words to find in any tag or the file's path.")
    artist: str | None = _words("Words of the artist or album artist.")
    album: str | None = _words("Words of the album.")
    title: str | None = _words("Words of the track title.")
    genre: str | None = _words("Words of the genre.")
    composer: str | None = _words("Words of the composer.")
    year_from: Year = None
    year_to: Year = None
    format: str | None = _words("A file type, by extension (flac, mp3, m4a) or format (FLAC, MP3).")
    missing: Literal[*library.MISSING] | None = Field(None, description="Only tracks without this tag, to find ones to fix.")
    folder: Folder = None
    group: Literal["tracks", "albums"] = Field("tracks", description="Default tracks.")
    limit: int = Field(20, ge=1, le=200, description="Default 20.")
    offset: int = Field(0, ge=0, le=10_000_000, description="Pass next_offset back to read on.")


class Overview(_Params):
    folder: Folder = None
