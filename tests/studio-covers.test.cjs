const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const source = name => readFileSync(join(__dirname, "../pivocut/web/static", name), "utf8");

test("Studio downloads the current cover only, including clips from previous output folders", async () => {
  const ids = [...source("index.html").matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
  const elements = Object.fromEntries(ids.map(id => [id, {}]));
  const dialog = elements["cover-studio"];
  const image = elements["cover-preview"];
  const link = elements["cover-download"];
  const video = elements["cover-video"];
  const style = { value: "bold" };
  const calls = [];
  let runTimer;
  const media = { pause() {}, load() {}, removeAttribute(key) { delete this[key]; } };
  Object.assign(video, media, { duration: 5 });
  Object.assign(elements["html5-video-player"], media);
  Object.assign(dialog, { showModal() {}, querySelector: () => style });
  Object.assign(image, media, { decode: async () => {}, naturalWidth: 1080, naturalHeight: 1920 });
  Object.assign(link, media, { setAttribute(key, value) { this[key] = value; } });
  elements["cover-title"].maxLength = 38;
  elements["cover-time"].validity = { valid: true };
  const context = {
    document: { getElementById: id => elements[id], querySelector: () => media },
    URL, URLSearchParams, AbortController, location: { href: "http://localhost/" },
    setTimeout(fn) { runTimer = fn; }, clearTimeout() { runTimer = null; },
    currentPreviewMode: "player", pausePreview() {}, outputVideoUrl: (_, url) => url,
    fetch(url, { signal }) {
      return new Promise(resolve => calls.push({ url, signal, resolve }));
    },
  };
  runInNewContext(source("covers.js"), context);
  context.openCoverStudio({ name: "news.mp4", rel_path: "a & b/news.mp4", url: "/api/outputs/a%20%26%20b/news.mp4?job_id=previous" });
  video.onloadedmetadata();
  assert.equal(elements["cover-time"].max, "4.9");
  const old = runTimer();
  elements["cover-title"].value = "Café & tea?";
  elements["cover-time"].value = "1.5";
  elements["cover-crop"].value = "72";
  style.value = "script";
  dialog.oninput();
  assert.ok(calls[0].signal.aborted);
  const current = runTimer();
  const url = new URL(calls[1].url, context.location.href);
  assert.equal(url.pathname, "/api/cover");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    path: "a & b/news.mp4", job_id: "previous", title: "Café & tea?", time: "1.5", x: "72", style: "script",
  });
  const png = { ok: true, blob: async () => new Blob(["fixture"], { type: "image/png" }) };
  calls[1].resolve(png);
  await current;
  const downloaded = link.href;
  assert.match(downloaded, /^blob:/);
  assert.equal(image.src, downloaded);
  assert.equal(link.download, "news-cover.png");
  calls[0].resolve(png);
  await old;
  assert.equal(link.href, downloaded);
  dialog.oninput();
  assert.equal(link.href, undefined);
  const failure = runTimer();
  calls[2].resolve({ ok: false });
  await failure;
  assert.equal(elements["cover-retry"].hidden, false);
  assert.equal(link.href, undefined);
  elements["cover-retry"].onclick();
  const retry = runTimer();
  dialog.onclose();
  calls[3].resolve(png);
  await retry;
  assert.equal(image.src, undefined);
  assert.equal(link.href, undefined);
});


test("Studio restores legacy authentication and sends tokens only to its own API", () => {
  for (const [globals, saved, expected] of [
    [{ __HOOKY_TOKEN__: "legacy-global-token" }, {}, "legacy-global-token"],
    [{}, { hooky_token: "legacy-session-token" }, "legacy-session-token"],
    [{ __PIVOCUT_TOKEN__: "current-global-token", __HOOKY_TOKEN__: "legacy-global-token" }, {}, "current-global-token"],
  ]) {
    const values = new Map(Object.entries(saved));
    const calls = [];
    const window = {
      ...globals,
      location: { href: "http://localhost:8000/", origin: "http://localhost:8000", search: "" },
      fetch(input, init) { calls.push({ input, init }); },
    };
    const context = { window, URL, URLSearchParams, Headers,
      sessionStorage: { getItem: key => values.get(key), setItem: (key, value) => values.set(key, value) } };
    runInNewContext(source("studio.js").split("// State management")[0], context);
    assert.equal(window.__PIVOCUT_TOKEN__, expected);
    assert.equal(window.__HOOKY_TOKEN__, expected);
    window.fetch("/api/jobs");
    assert.equal(calls[0].init.headers["X-Pivocut-Token"], expected);
    window.fetch("https://example.com/api/jobs");
    assert.equal(calls[1].init.headers["X-Pivocut-Token"], undefined);
  }
});
