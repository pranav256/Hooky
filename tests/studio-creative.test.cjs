const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");
const context = vm.createContext({ console, currentSourceDuration: 60, editedCaptionCues: hook => hook.cues || [] });
for (const name of ["caption-tools.js", "editor.js", "creative-editor.js"])
  vm.runInContext(readFileSync(join(__dirname, "../pivocut/web/static/", name), "utf8"), context);
const run = code => vm.runInContext(code, context);
const plain = code => JSON.parse(run("JSON.stringify(" + code + ")"));

test("timed effect collections survive normalization without shared mutable objects", () => {
  run('const raw = {overlays:[{kind:"text",text:"hello",start:0,end:1}],keyframes:[{time:0,zoom:1,x:.5,y:.5}],segments:[{start:2,end:4}],tracks:[{kind:"audio",start:0,end:1,source_start:0}]}; const normalized = editorValues(EFFECT_FIELDS, raw);');
  for (const key of ["overlays", "keyframes", "segments", "tracks"]) assert.deepEqual(plain("normalized." + key), plain("raw." + key));
  run('normalized.overlays[0].text = "edited"');
  assert.equal(run('raw.overlays[0].text'), "hello");
});

test("caption timing is either supplied and aligned or remains phrase level", () => {
  assert(run('validCaptionWords({start:0,end:2,text:"first second"})'));
  assert(run('validCaptionWords({start:0,end:2,text:"first second",words:[{start:.1,end:.7,word:"first"},{start:1,end:1.6,word:"second"}]})'));
  for (const words of [[], [{start:0,end:1,word:"first"}], [{start:0,end:1.1,word:"first"},{start:1,end:2,word:"second"}], [{start:null,end:1,word:"first"},{start:1,end:2,word:"second"}]])
    assert.equal(run('validCaptionWords({start:0,end:2,text:"first second",words:' + JSON.stringify(words) + '})'), false);
  assert.deepEqual(plain('Array.from(emphasisTokens("Hello, WORLD! hello"))'), ["hello", "world"]);
});

test("emphasis accepts 500 Unicode characters independently of overlay limits", () => {
  const value = "🎞".repeat(500);
  const field = text => ({ id: "layout-emphasis-words", value: text, checkValidity: () => true });
  assert.equal(context.editorValues(run("SUBTITLE_FIELDS"), { emphasis_words: value }).emphasis_words, value);
  assert(context.validEditorField(field(value)));
  assert(!context.validEditorField(field(value + "x")));
  assert(!context.validEditorField(field("text\u007f")));
  assert(!context.validOverlayText(value));
});

test("a keyframe may land on a fractional trim endpoint", () => {
  const error = time => context.creativeValidationError({ start: 10, end: 15.2, effects: { keyframes: [{ time }] } });
  assert.equal(error(5.2), "");
  assert.match(error(5.201), /Keyframe/);
});

test("sequence mapping preserves cut order and total duration", () => {
  run('const sequence = {start:1,end:5,effects:{segments:[{start:10,end:12},{start:3,end:6}],transition:"fade",transition_duration:.4}}');
  assert.equal(run('creativeDuration(sequence)'), 5);
  assert.equal(run('sequenceAt(sequence,1).sourceTime'), 11);
  assert.equal(run('sequenceAt(sequence,2).sourceTime'), 3);
  assert.equal(run('sequenceAt(sequence,5).sourceTime'), 6);
  assert.equal(run('transitionAt(sequence,2).opacity'), 0);
  assert.equal(run('transitionAt(sequence,0).opacity'), 1);
  assert.equal(run('transitionAt(sequence,5).opacity'), 1);
  assert.equal(run('creativeValidationError(sequence)'), "");
});

test("motion interpolates and clamps while true emphasis timing adds a bounded pulse", () => {
  run('const animated = {start:0,end:5,cues:[{start:1,end:2,text:"Hello",words:[{start:1.2,end:1.6,word:"Hello"}]}],subtitle_layout:{emphasis_words:"hello"},effects:{auto_zoom:true,keyframes:[{time:0,zoom:1,x:.3,y:.4},{time:4,zoom:2,x:.7,y:.6}]}}');
  assert.equal(run('motionAt(animated,0).zoom'), 1);
  assert.equal(run('motionAt(animated,2).zoom'), 1.5);
  assert.equal(run('motionAt(animated,6).zoom'), 2);
  assert(Math.abs(run('motionAt(animated,1.4).zoom') - 1.6) < .00001);
  run('delete animated.cues[0].words');
  assert(Math.abs(run('motionAt(animated,1.4).zoom') - 1.35) < .00001, "phrase captions never fabricate emphasis timestamps");
});

test("caption animations match their settled and peak keyframes", () => {
  assert.equal(run('animationAt("pop",.14).scaleX'), 1.1);
  assert.equal(run('animationAt("bounce",.11).scaleY'), 1.15);
  assert.equal(run('animationAt("scale",0).scaleX'), .65);
  assert.equal(run('animationAt("slide",0).y'), -.04);
  for (const name of ["none", "pop", "bounce", "slide", "scale"])
    assert.deepEqual(plain('animationAt("' + name + '",.28)'), {scaleX:1,scaleY:1,y:0});
});

test("creative input rejects nonfinite timing, arbitrary paths and layers outside the sequence", () => {
  for (const effects of [{overlays:[{kind:"text",text:"hi",start:0,end:8}]}, {segments:[{start:0,end:2,source:"file:///private.mp4"}]}, {keyframes:[{time:2,zoom:1,x:.5,y:.5},{time:1,zoom:1,x:.5,y:.5}]}, {tracks:[{kind:"audio",start:0,end:1,source_start:null}]}, {overlays:[{kind:"sticker",text:"script",start:0,end:1}]}])
    assert(run('creativeValidationError({start:0,end:4,effects:' + JSON.stringify(effects) + '})'));
  assert.equal(run('creativeValidationError({start:0,end:4,effects:{overlays:[{kind:"sticker",text:"heart",start:0,end:1,x:.5,y:.5,size:72,color:"#FF0000",opacity:.8,animation:"pop"}]}})'), "");
});
