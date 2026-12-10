-- Likes and listening history. New tables only: nothing here changes songs, albums,
-- artists, audio, artwork, playlists or lyrics. REVIEW BEFORE APPLYING; it is never
-- applied automatically. Single-owner model for now: no user column (accounts are a
-- later batch).
CREATE TABLE IF NOT EXISTS madineni_likes (
  song_id BIGINT PRIMARY KEY REFERENCES songs(id) ON DELETE CASCADE,
  liked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS madineni_play_history (
  id BIGSERIAL PRIMARY KEY,
  song_id BIGINT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
  played_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS madineni_play_history_played_at_idx
  ON madineni_play_history (played_at DESC);
