"use strict";

const { parsePagination } = require("./http-utils");
const { buildSearchQuery } = require("./search-query");
const store = require("./activity-store");

function parseSongId(raw) {
  return /^[1-9][0-9]{0,17}$/.test(String(raw)) ? String(raw) : null;
}

/**
 * Mount likes, history and ranked search. Reads are open like the rest of the
 * catalog; writes need the same fail-closed writeGuard as playlist writes.
 */
function mount(app, pool, { writeGuard, exposeErrorDetails = false }) {
  function fail(res, label, error) {
    console.error(label + ":", error.message);
    res.status(500).json({
      success: false,
      error: label,
      details: exposeErrorDetails ? error.message : undefined
    });
  }

  app.get("/api/search", async (req, res) => {
    const q = typeof req.query.q === "string" ? req.query.q.trim().slice(0, 100) : "";
    if (q === "") {
      return res.status(400).json({ success: false, error: "Search text q is required" });
    }
    try {
      const { limit, offset } = parsePagination(req.query, { defaultSize: 20, maxSize: 100 });
      const query = buildSearchQuery({ q, limit, offset });
      const result = await pool.query(query.text, query.values);
      res.json({ success: true, data: result.rows });
    } catch (error) {
      fail(res, "Unable to search", error);
    }
  });

  app.get("/api/likes", async (req, res) => {
    try {
      const page = parsePagination(req.query, { defaultSize: 100, maxSize: 500 });
      res.json({ success: true, data: await store.listLikes(pool, page) });
    } catch (error) {
      fail(res, "Unable to load likes", error);
    }
  });

  app.put("/api/likes/:songId", writeGuard, async (req, res) => {
    const songId = parseSongId(req.params.songId);
    if (!songId) return res.status(400).json({ success: false, error: "Invalid song ID" });
    try {
      const ok = await store.addLike(pool, songId);
      if (ok === null) return res.status(404).json({ success: false, error: "Song not found" });
      res.json({ success: true, liked: true });
    } catch (error) {
      fail(res, "Unable to like song", error);
    }
  });

  app.delete("/api/likes/:songId", writeGuard, async (req, res) => {
    const songId = parseSongId(req.params.songId);
    if (!songId) return res.status(400).json({ success: false, error: "Invalid song ID" });
    try {
      await store.removeLike(pool, songId);
      res.json({ success: true, liked: false });
    } catch (error) {
      fail(res, "Unable to unlike song", error);
    }
  });

  app.get("/api/history", async (req, res) => {
    try {
      const page = parsePagination(req.query, { defaultSize: 50, maxSize: 200 });
      res.json({ success: true, data: await store.listHistory(pool, page) });
    } catch (error) {
      fail(res, "Unable to load history", error);
    }
  });

  app.post("/api/history/:songId", writeGuard, async (req, res) => {
    const songId = parseSongId(req.params.songId);
    if (!songId) return res.status(400).json({ success: false, error: "Invalid song ID" });
    try {
      const ok = await store.recordPlay(pool, songId);
      if (ok === null) return res.status(404).json({ success: false, error: "Song not found" });
      res.status(201).json({ success: true });
    } catch (error) {
      fail(res, "Unable to record play", error);
    }
  });
}

module.exports = { mount, parseSongId };
