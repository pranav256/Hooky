const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");

const tools = {};
runInNewContext(readFileSync(join(__dirname, "../pivocut/web/static/caption-tools.js"), "utf8"), tools);
const plain = value => JSON.parse(JSON.stringify(value));

test("split uses the Android code point timing and keeps the source unchanged", () => {
  const cue = { start: 1, end: 5, text: "Café 😊 你好" };
  const before = { ...cue };
  const pair = plain(tools.splitCaptionCue(cue, 5));
  assert.deepEqual(pair, [{ start: 1, end: 3.222, text: "Café" },
    { start: 3.222, end: 5, text: "😊 你好" }]);
  assert.deepEqual(cue, before);
});

test("split rejects selections inside graphemes and empty or sub-millisecond parts", () => {
  for (const [text, offset] of [["a😊b", 2], ["ae\u0301b", 2], ["a👨‍👩‍👧b", 3], [" abc", 1], ["abc", 0], ["abc", 3]]) {
    assert.equal(tools.splitCaptionCue({ start: 0, end: 1, text }, offset), null);
  }
  assert.equal(tools.splitCaptionCue({ start: 0, end: 0.001, text: "a b" }, 1), null);
});

test("merge preserves a line break and covers both cue intervals", () => {
  assert.deepEqual(plain(tools.mergeCaptionCues({ start: 2, end: 3, text: "Café" },
    { start: 4, end: 5, text: "你好" })), { start: 2, end: 5, text: "Café\n你好" });
  assert.equal(tools.mergeCaptionCues({ start: 0, end: 1, text: "x".repeat(1000) },
    { start: 1, end: 2, text: "y" }), null);
});

test("shift is atomic, millisecond precise and bounded by the source", () => {
  const cues = [{ start: 0.1, end: 0.3, text: "First" }, { start: 0.8, end: 1, text: "Last" }];
  assert.deepEqual(plain(tools.shiftCaptionCues(cues, -0.1, 1)), [
    { start: 0, end: 0.2, text: "First" }, { start: 0.7, end: 0.9, text: "Last" }]);
  assert.equal(tools.shiftCaptionCues(cues, -0.2, 1), null);
  assert.equal(tools.shiftCaptionCues(cues, 0.1, 1), null);
  assert.equal(cues[0].start, 0.1);
});

test("restoration rejects stale source text and retains incomplete timing drafts", () => {
  const source = [{ start: 1, end: 2, text: "Before" }];
  const track = { source, cues: [{ start: null, end: 1.5, text: "After" }] };
  assert.deepEqual(plain(tools.restoreCaptionTrack(track, source)), track);
  assert.equal(tools.restoreCaptionTrack(track, [{ ...source[0], text: "Changed" }]), undefined);
  assert.equal(tools.restoreCaptionTrack({ source, cues: Array(201).fill(source[0]) }, source), undefined);
});


test("supplied words survive exact split, merge, shift and draft restoration", () => {
  const cue = {start:1,end:4,text:"First second",words:[{start:1.1,end:2,word:"First"},{start:2.2,end:3.8,word:"second"}]};
  const pair = plain(tools.splitCaptionCue(cue, 5));
  assert.equal(pair[0].end, 2.2);
  assert.deepEqual(pair[0].words, [cue.words[0]]);
  assert.deepEqual(pair[1].words, [cue.words[1]]);
  assert.deepEqual(plain(tools.mergeCaptionCues(...pair)).words, cue.words);
  const shifted = plain(tools.shiftCaptionCues([cue], .1, 5))[0];
  assert.deepEqual(shifted.words, [{start:1.2,end:2.1,word:"First"},{start:2.3,end:3.9,word:"second"}]);
  assert.deepEqual(plain(tools.restoreCaptionTrack({source:[cue],cues:[cue]},[cue])).cues[0].words, cue.words);
  const partial = plain(tools.splitCaptionCue(cue, 2));
  assert.equal(partial[0].words, undefined);
  assert.equal(partial[1].words, undefined);
  assert.deepEqual(cue.words[0], {start:1.1,end:2,word:"First"});
});
