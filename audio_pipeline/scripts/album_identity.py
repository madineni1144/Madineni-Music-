"""Album identity helpers shared by normalize, register and artwork stages.

An album is identified by (title, year). The release year is kept in the
normalized album string as "Title (YYYY)" so two different movies that share a
title (e.g. "Love Story" 2010 and 2021) get separate albums and folders.
"""

import re

YEAR_SUFFIX = re.compile(r"\s*\(((?:19|20)\d{2})\)\s*$")

# Tags that name no real album. Songs carrying them would all land in one
# shared folder, so they are rejected instead of merged.
GENERIC_ALBUMS = {
    "unknown", "unknown album", "various", "various artists", "singles",
    "single", "songs", "music", "audio", "mp3", "album", "untitled",
}


def split_album_year(album):
    """Return (title, year or None) from "Title (YYYY)" or "Title"."""
    if album is None:
        return None, None
    text = str(album).strip()
    match = YEAR_SUFFIX.search(text)
    if not match:
        return text, None
    return text[: match.start()].strip(), int(match.group(1))


def join_album_year(title, year):
    return f"{title} ({year})" if year else title


def is_generic_album(title):
    return (title or "").strip().casefold() in GENERIC_ALBUMS
