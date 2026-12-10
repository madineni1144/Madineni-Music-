"""Decide whether an incoming album matches an existing album.

Albums are never merged on title alone. Existing rows are never
modified; the decision is only reuse, create, or ask a human.
"""

REUSE = "reuse"
CREATE = "create"
AMBIGUOUS = "ambiguous"


def _norm(value):
    return " ".join(str(value or "").split()).casefold()


def _year_relation(candidate_year, year):
    """EQUAL, DIFFERENT (both known, not equal) or UNKNOWN (one side only)."""
    if candidate_year is None and year is None:
        return "equal"
    if candidate_year is None or year is None:
        return "unknown"
    return "equal" if int(candidate_year) == int(year) else "different"


def choose_album(candidates, title, artist_id, year=None):
    """candidates: iterable of (album_id, album_title, album_artist_id[, year]).

    A missing fourth value means the year is not recorded.

    - an album with a different known year is never the same release
    - exactly one same-title, same-year album of this artist -> reuse it
    - more than one such album                               -> ambiguous
    - same-title album(s) with no artist recorded            -> ambiguous
      (cannot prove they are the same release)
    - same artist but only one side has a year               -> ambiguous
      (cannot prove they are the same release)
    - same-title albums only for other artists or other years -> create new
    - nothing with that title                                 -> create new
    """
    same_title = [
        row for row in candidates if _norm(row[1]) == _norm(title)
    ]

    def relation(row):
        return _year_relation(row[3] if len(row) > 3 else None, year)

    comparable = [row for row in same_title if relation(row) != "different"]

    mine_equal = [
        row for row in comparable
        if row[2] == artist_id and relation(row) == "equal"
    ]
    mine_unknown = [
        row for row in comparable
        if row[2] == artist_id and relation(row) == "unknown"
    ]
    unowned = [row for row in comparable if row[2] is None]

    if len(mine_equal) == 1 and not unowned and not mine_unknown:
        return REUSE, mine_equal[0][0]

    if len(mine_equal) > 1 or mine_unknown or unowned:
        return AMBIGUOUS, None

    return CREATE, None
