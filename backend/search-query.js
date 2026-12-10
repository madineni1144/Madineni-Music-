"use strict";

const { escapeLike } = require("./http-utils");

/**
 * Ranked search over songs. Read-only.
 *
 * Score (higher is better): exact title 100, title prefix 60, title contains 40,
 * artist exact 50, artist prefix 30, artist contains 20, album contains 10.
 * Ties break on songs.id so paging is stable.
 */
function buildSearchQuery({ q, limit, offset }) {
  const exact = q;
  const prefix = escapeLike(q) + "%";
  const contains = "%" + escapeLike(q) + "%";
  const values = [exact, prefix, contains, limit, offset];

  const text = `
    SELECT * FROM (
      SELECT
        songs.id,
        songs.title,
        songs.artist_id,
        artists.name AS artist,
        songs.album_id,
        albums.title AS album,
        songs.duration_seconds,
        COALESCE(NULLIF(albums.cover_path, ''), '/covers/' || songs.id || '.jpg') AS cover_art,
        (
          CASE WHEN LOWER(songs.title) = LOWER($1) THEN 100 ELSE 0 END +
          CASE WHEN songs.title ILIKE $2 THEN 60 ELSE 0 END +
          CASE WHEN songs.title ILIKE $3 THEN 40 ELSE 0 END +
          CASE WHEN LOWER(artists.name) = LOWER($1) THEN 50 ELSE 0 END +
          CASE WHEN artists.name ILIKE $2 THEN 30 ELSE 0 END +
          CASE WHEN artists.name ILIKE $3 THEN 20 ELSE 0 END +
          CASE WHEN albums.title ILIKE $3 THEN 10 ELSE 0 END
        ) AS score
      FROM songs
      LEFT JOIN artists ON songs.artist_id = artists.id
      LEFT JOIN albums ON songs.album_id = albums.id
    ) ranked
    WHERE score > 0
    ORDER BY score DESC, id ASC
    LIMIT $4 OFFSET $5
  `;

  return { text, values };
}

module.exports = { buildSearchQuery };
