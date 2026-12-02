"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const store = require("../activity-store");
const { buildSearchQuery } = require("../search-query");
const { mount, parseSongId } = require("../activity-routes");

function fakePool(handler) {
  const calls = [];
  return {
    calls,
    async query(sql, params) {
      calls.push({ sql: String(sql).replace(/\s+/g, " ").trim(), params });
      return handler ? handler(sql, params) : { rows: [], rowCount: 0 };
    }
  };
}

function fakeApp() {
  const routes = {};
  const reg = (method) => (path, ...handlers) => { routes[method + " " + path] = handlers; };
  return { routes, get: reg("GET"), put: reg("PUT"), post: reg("POST"), delete: reg("DELETE") };
}

function fakeRes() {
  return {
    statusCode: 200, body: null,
    status(code) { this.statusCode = code; return this; },
    json(body) { this.body = body; return this; }
  };
}

async function call(app, key, req) {
  const handlers = app.routes[key];
  const res = fakeRes();
  for (const h of handlers) {
    let advanced = false;
    await h(req, res, () => { advanced = true; });
    if (!advanced) break;
  }
  return res;
}

test("parseSongId accepts positive integers only", () => {
  assert.equal(parseSongId("42"), "42");
  for (const bad of ["0", "-1", "1.5", "abc", "1; DROP TABLE songs", "", "01", "9".repeat(30)]) {
    assert.equal(parseSongId(bad), null, bad);
  }
});

test("addLike is idempotent SQL and maps a missing song to null", async () => {
  const pool = fakePool();
  assert.equal(await store.addLike(pool, "5"), true);
  assert.match(pool.calls[0].sql, /ON CONFLICT \(song_id\) DO NOTHING/);
  assert.deepEqual(pool.calls[0].params, ["5"]);

  const missing = fakePool(() => { const e = new Error("fk"); e.code = "23503"; throw e; });
  assert.equal(await store.addLike(missing, "999"), null);

  const broken = fakePool(() => { throw new Error("db down"); });
  await assert.rejects(store.addLike(broken, "5"), /db down/);
});

test("removeLike reports whether a row existed", async () => {
  assert.equal(await store.removeLike(fakePool(() => ({ rows: [], rowCount: 1 })), "5"), true);
  assert.equal(await store.removeLike(fakePool(() => ({ rows: [], rowCount: 0 })), "5"), false);
});

test("list queries only read and always page with params", async () => {
  const pool = fakePool(() => ({ rows: [{ id: 1 }] }));
  assert.deepEqual(await store.listLikes(pool, { limit: 10, offset: 20 }), [{ id: 1 }]);
  await store.listHistory(pool, { limit: 5, offset: 0 });
  for (const c of pool.calls) {
    assert.match(c.sql, /^SELECT /);
    assert.doesNotMatch(c.sql, /INSERT|UPDATE|DELETE/);
  }
  assert.deepEqual(pool.calls[0].params, [10, 20]);
});

test("search query is parameterised and escapes wildcards", () => {
  const q = buildSearchQuery({ q: "50%_off'; --", limit: 20, offset: 0 });
  assert.equal(q.values.length, 5);
  assert.doesNotMatch(q.text, /off'; --/);
  assert.ok(q.values[1].startsWith("50"));
  assert.ok(q.values[1].includes("\\%") || q.values[1].includes("\\_"));
  assert.match(q.text, /ORDER BY score DESC, id ASC/);
});

test("routes: reads are open, writes sit behind the guard", async () => {
  const app = fakeApp();
  const pool = fakePool(() => ({ rows: [{ id: 1 }], rowCount: 1 }));
  const guard = (req, res, next) => (req.authorized ? next() : res.status(401).json({ success: false }));
  mount(app, pool, { writeGuard: guard });

  assert.equal((await call(app, "GET /api/likes", { query: {} })).statusCode, 200);
  assert.equal((await call(app, "GET /api/history", { query: {} })).statusCode, 200);

  const denied = await call(app, "PUT /api/likes/:songId", { params: { songId: "5" } });
  assert.equal(denied.statusCode, 401);
  assert.equal(pool.calls.filter((c) => /INSERT/.test(c.sql)).length, 0);

  const ok = await call(app, "PUT /api/likes/:songId", { authorized: true, params: { songId: "5" } });
  assert.equal(ok.statusCode, 200);

  const deniedPlay = await call(app, "POST /api/history/:songId", { params: { songId: "5" } });
  assert.equal(deniedPlay.statusCode, 401);
});

test("routes: bad ids and empty search are 400, errors hide details", async () => {
  const app = fakeApp();
  const pool = fakePool(() => { throw new Error("secret password=hunter2"); });
  mount(app, pool, { writeGuard: (req, res, next) => next() });

  assert.equal((await call(app, "PUT /api/likes/:songId", { params: { songId: "x" } })).statusCode, 400);
  assert.equal((await call(app, "GET /api/search", { query: { q: "  " } })).statusCode, 400);

  const failed = await call(app, "GET /api/search", { query: { q: "love" } });
  assert.equal(failed.statusCode, 500);
  assert.equal(failed.body.details, undefined);
  assert.doesNotMatch(JSON.stringify(failed.body), /hunter2/);
});
