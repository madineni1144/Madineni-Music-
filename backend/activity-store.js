"use strict";

const SONG_COLUMNS = `
  songs.id,
  songs.title,
  songs.artist_id,
  artists.name AS artist,
  songs.album_id,
  albums.title AS album,
  songs.duration_seconds,
  COALESCE(NULLIF(albums.cover_path, ''), '/covers/' || songs.id || '.jpg') AS cover_art
`;

const SONG_JOINS = `
  JOIN songs ON songs.id = %SRC%.song_id
  LEFT JOIN artists ON songs.artist_id = artists.id
  LEFT JOIN albums ON songs.album_id = albums.id
`;

function joins(source) {
  return SONG_JOINS.replace("%SRC%", source);
}

const FK_VIOLATION = "23503";

/** Like a song. Returns true, or null when the song does not exist. Idempotent. */
async function addLike(pool, songId) {
  try {
    await pool.query(
      "INSERT INTO madineni_likes (song_id) VALUES ($1) ON CONFLICT (song_id) DO NOTHING",
      [songId]
    );
    return true;
  } catch (error) {
    if (error && error.code === FK_VIOLATION) return null;
    throw error;
  }
}

/** Remove a like. Returns true if one existed. */
async function removeLike(pool, songId) {
  const result = await pool.query(
    "DELETE FROM madineni_likes WHERE song_id = $1",
    [songId]
  );
  return result.rowCount > 0;
}

/** Liked songs, newest like first. */
async function listLikes(pool, { limit, offset }) {
  const result = await pool.query(
    `SELECT ${SONG_COLUMNS}, madineni_likes.liked_at
     FROM madineni_likes ${joins("madineni_likes")}
     ORDER BY madineni_likes.liked_at DESC, songs.id DESC
     LIMIT $1 OFFSET $2`,
    [limit, offset]
  );
  return result.rows;
}

/** Record that a song was played. Returns true, or null when the song does not exist. */
async function recordPlay(pool, songId) {
  try {
    await pool.query("INSERT INTO madineni_play_history (song_id) VALUES ($1)", [songId]);
    return true;
  } catch (error) {
    if (error && error.code === FK_VIOLATION) return null;
    throw error;
  }
}

/** Recently played songs, newest first, one row per play. */
async function listHistory(pool, { limit, offset }) {
  const result = await pool.query(
    `SELECT ${SONG_COLUMNS}, madineni_play_history.played_at
     FROM madineni_play_history ${joins("madineni_play_history")}
     ORDER BY madineni_play_history.played_at DESC, madineni_play_history.id DESC
     LIMIT $1 OFFSET $2`,
    [limit, offset]
  );
  return result.rows;
}

module.exports = { addLike, removeLike, listLikes, recordPlay, listHistory };
