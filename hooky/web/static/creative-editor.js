const CAPTION_ANIMATIONS = ["none", "pop", "bounce", "slide", "scale"];
const STICKER_PATHS = {
  star: "M50 0 L61 35 98 35 68 57 79 94 50 72 21 94 32 57 2 35 39 35 Z",
  heart: "M50 90 C40 82 0 55 0 25 C0 -5 40 -5 50 20 C60 -5 100 -5 100 25 C100 55 60 82 50 90 Z",
  arrow: "M0 38 L62 38 62 12 100 50 62 88 62 62 0 62 Z",
  spark: "M50 0 L60 40 100 50 60 60 50 100 40 60 0 50 40 40 Z",
};
const CREATIVE_LISTS = {
  overlays: { title: "Timed layers", item: "layer", limit: 24, fields: {
    kind: ["Kind", "text", ["text", "emoji", "sticker"]], text: ["Text, emoji or sticker name", "New layer"],
    start: ["Start (clip seconds)", 0, 0, 86400, .001], end: ["End (clip seconds)", 2, 0, 86400, .001],
    x: ["Horizontal center", .5, 0, 1, .01], y: ["Vertical center", .5, 0, 1, .01],
    size: ["Size (1080px output)", 72, 24, 240, 1], color: ["Color", "#FFFFFF"],
    opacity: ["Opacity", 1, 0, 1, .05], animation: ["Animation", "none", CAPTION_ANIMATIONS],
  } },
  keyframes: { title: "Motion keyframes", item: "keyframe", limit: 64, fields: {
    time: ["Time (clip seconds)", 0, 0, 86400, .001], zoom: ["Zoom", 1, 1, 3, .05],
    x: ["Horizontal center", .5, 0, 1, .01], y: ["Vertical center", .5, 0, 1, .01],
  } },
  segments: { title: "Sequence cuts", item: "cut", limit: 12, fields: {
    start: ["Start (source seconds)", 0, 0, 86400, .001], end: ["End (source seconds)", 2, 0, 86400, .001],
    source: ["Source handle (blank uses original)", ""],
  } },
  tracks: { title: "Video and audio tracks", item: "track", limit: 12, fields: {
    kind: ["Kind", "video", ["video", "audio"]], source: ["Source handle (blank uses original)", ""],
    source_start: ["Media start (source seconds)", 0, 0, 86400, .001],
    start: ["Start (clip seconds)", 0, 0, 86400, .001], end: ["End (clip seconds)", 2, 0, 86400, .001],
    x: ["Horizontal center", .5, 0, 1, .01], y: ["Vertical center", .5, 0, 1, .01],
    width: ["Width (fraction of frame)", .35, .1, 1, .01], volume: ["Volume", 1, 0, 2, .05], opacity: ["Opacity", 1, 0, 1, .05],
  } },
};
let compositionPreview = null, compositionFrame = 0, sourceMotionFrame = 0;
const previewTrackMedia = new Map();

function validCaptionWords(cue) { return cue?.words === undefined || captionWordsMatch(cue); }
function emphasisToken(value) { return value.toLocaleLowerCase().replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, ""); }
function emphasisTokens(value) { return new Set((value || "").split(/[\s,]+/u).map(emphasisToken).filter(Boolean)); }
function creativeDuration(hook) {
  const segments = hook?.effects?.segments;
  return segments?.length ? segments.reduce((total, clip) => total + (Number.isFinite(clip.end - clip.start) ? Math.max(0, clip.end - clip.start) : 0), 0) : Math.max(0, (hook?.end || 0) - (hook?.start || 0));
}
function creativeTime(hook) { return compositionPreview?.hook === hook ? compositionPreview.time : Math.max(0, previewSourceTime - (hook?.start || 0)); }
function sequenceAt(hook, time) {
  const segments = hook.effects?.segments?.length ? hook.effects.segments : [{ start: hook.start, end: hook.end }];
  let offset = 0;
  for (let index = 0; index < segments.length; index++) {
    const segment = segments[index], duration = Math.max(0, segment.end - segment.start);
    if (time < offset + duration || index === segments.length - 1)
      return { ...segment, index, offset, duration, sourceTime: segment.start + Math.max(0, Math.min(duration, time - offset)) };
    offset += duration;
  }
  return null;
}
function creativeValidationError(hook) {
  if (!hook) return "";
  const effects = hook.effects || {}, duration = creativeDuration(hook);
  for (const [group, spec] of Object.entries(CREATIVE_LISTS)) {
    const items = effects[group];
    if (items === undefined) continue;
    if (!Array.isArray(items) || items.length > spec.limit) return "Use at most " + spec.limit + " " + spec.title.toLowerCase() + ".";
    for (const [index, item] of items.entries()) {
      if (!item || typeof item !== "object") return "Check " + spec.item + " " + (index + 1) + ".";
      for (const [key, [, fallback, min, max]] of Object.entries(spec.fields)) {
        const value = item[key] ?? fallback;
        const valid = typeof fallback === "number" ? Number.isFinite(value) && value >= min && value <= max
          : Array.isArray(min) ? min.includes(value) : key === "source" ? value === "" || /^local:[0-9a-f]{32}$/.test(value)
          : fallback.startsWith("#") ? /^#[0-9a-f]{6}$/i.test(value) : validOverlayText(value);
        if (!valid || item[key] === null) return "Check " + spec.item + " " + (index + 1) + ". Enter valid " + key.replaceAll("_", " ") + " within the labeled limits.";
      }
      if (group !== "keyframes" && !(item.end > item.start)) return "End must follow start for " + spec.item + " " + (index + 1) + ".";
      if (["overlays", "tracks"].includes(group) && item.end > duration + .00001) return "A " + spec.item + " extends past the sequence. Shorten it or extend the cuts.";
      if (group === "overlays" && (item.kind === "sticker" ? !STICKER_PATHS[item.text] : !item.text?.trim())) return "Use text, an emoji, or the sticker name star, heart, arrow or spark.";
      if (group === "keyframes" && (item.time > duration + .000001 || index && item.time <= items[index - 1].time)) return "Keyframe times must increase and remain inside the sequence.";
      if (group === "segments" && !item.source && Number.isFinite(currentSourceDuration) && item.end > currentSourceDuration) return "A cut extends past the original source video.";
      if (group === "tracks" && !item.source && Number.isFinite(currentSourceDuration) && item.source_start + item.end - item.start > currentSourceDuration + .00001) return "A track extends past the original source video.";
    }
  }
  return "";
}
function animationAt(name = "none", elapsed = 0) {
  const p = Math.max(0, Math.min(1, elapsed / .28));
  if (p >= 1 || name === "none") return { scaleX: 1, scaleY: 1, y: 0 };
  const peak = (start, high, at) => p < at ? start + (high - start) * p / at : high + (1 - high) * (p - at) / (1 - at);
  if (name === "pop") { const scale = peak(.8, 1.1, .5); return { scaleX: scale, scaleY: scale, y: 0 }; }
  if (name === "bounce") return { scaleX: 1, scaleY: peak(.7, 1.15, .11 / .28), y: 0 };
  if (name === "scale") return { scaleX: .65 + .35 * p, scaleY: .65 + .35 * p, y: 0 };
  return { scaleX: 1, scaleY: 1, y: -.04 * (1 - p) };
}
function motionAt(hook, time) {
  const effects = hook.effects || {}, frames = (effects.keyframes || []).filter(frame => [frame.time, frame.zoom, frame.x, frame.y].every(Number.isFinite));
  let motion = { zoom: effects.zoom || 1, x: hook.crop_x ?? .5, y: hook.crop_y ?? .5 };
  if (frames.length) {
    const before = frames.findLast(frame => frame.time <= time) || frames[0];
    const after = frames.find(frame => frame.time >= time) || frames[frames.length - 1];
    const p = after.time === before.time ? 0 : (time - before.time) / (after.time - before.time);
    motion = Object.fromEntries(["zoom", "x", "y"].map(key => [key, before[key] + (after[key] - before[key]) * p]));
  }
  if (effects.auto_zoom) {
    const selected = sequenceAt(hook, time), sourceTime = selected?.sourceTime ?? hook.start + time;
    const emphasis = emphasisTokens(hook.subtitle_layout?.emphasis_words), cues = editedCaptionCues(hook);
    let punch = 0;
    if (!selected?.source) for (const cue of cues) if (validCaptionWords(cue)) for (const word of cue.words || []) {
      if (!emphasis.has(emphasisToken(word.word))) continue;
      const strength = Math.max(0, Math.min(1, (sourceTime - word.start + .1) / .1, (word.end + .18 - sourceTime) / .18));
      punch = Math.max(punch, .25 * strength);
    }
    motion.zoom = Math.min(3, motion.zoom + punch);
  }
  return motion;
}
function transitionAt(hook, time) {
  const effect = hook.effects || {}, segment = sequenceAt(hook, time);
  const count = effect.segments?.length || 1, half = Math.min((effect.transition_duration ?? .3) / 2, (segment?.duration || 0) / 2);
  if (!segment || !half || effect.transition === "cut" || !effect.transition) return { opacity: 1, x: 0 };
  const local = time - segment.offset;
  const entry = segment.index > 0 ? Math.max(0, 1 - local / half) : 0;
  const exit = segment.index < count - 1 ? Math.max(0, 1 - (segment.duration - local) / half) : 0;
  return effect.transition === "slide" ? { opacity: 1, x: entry - exit } : { opacity: 1 - Math.max(entry, exit), x: 0 };
}

function initializeCreativeEditor() {
  const anchor = document.getElementById("effects-panel");
  if (!anchor || document.getElementById("creative-editor")) return;
  const section = document.createElement("div"); section.id = "creative-editor";
  section.innerHTML = '<p class="editor-help">Layers, motion and track placement use clip seconds. Cuts and word timings use source seconds. Fade and slide transitions pass through black without shortening the sequence.</p>';
  for (const [group, spec] of Object.entries(CREATIVE_LISTS)) {
    const panel = document.createElement("details"); panel.className = "editor-section creative-section"; panel.id = "creative-" + group;
    const summary = document.createElement("summary"); summary.textContent = spec.title; panel.append(summary);
    const help = document.createElement("p"); help.className = "editor-help";
    help.textContent = group === "overlays" ? "Text, emoji and built-in stickers. Sticker names are star, heart, arrow and spark. Later layers appear above earlier layers."
      : group === "keyframes" ? "Add the current zoom and crop at the playhead. Motion interpolates between keyframes. Timed emphasized words can add a short punch-in."
      : group === "segments" ? "Cuts play in this order. An empty list uses the selected trim. Add local media to combine sources."
      : "Layer local video or audio above the sequence. Later video tracks appear above earlier ones. Import only media you are allowed to use.";
    panel.append(help);
    const list = document.createElement("div"); list.id = "creative-list-" + group; panel.append(list);
    const add = document.createElement("button"); add.type = "button"; add.textContent = "Add " + spec.item;
    add.dataset.creativeAction = "add"; add.addEventListener("click", () => addCreativeItem(group)); panel.append(add);
    section.append(panel);
  }
  const playback = document.createElement("details"); playback.className = "editor-section creative-section";
  playback.innerHTML = '<summary>Sequence preview</summary><p class="editor-help">Preview local cuts and tracks on the 9:16 canvas. Use a rendered draft to check unsupported media or linked footage.</p><label for="composition-seek">Playhead (clip seconds)<input id="composition-seek" type="range" min="0" max="1" step="0.001" value="0" /></label><output id="composition-time">0.000s</output><button id="composition-play" type="button">Play sequence</button><button id="composition-stop" type="button">Return to source</button><p id="composition-status" role="status" aria-live="polite"></p>';
  section.append(playback); anchor.after(section);
  document.getElementById("composition-seek").addEventListener("input", event => seekComposition(Number(event.target.value)));
  document.getElementById("composition-play").addEventListener("click", toggleCompositionPreview);
  document.getElementById("composition-stop").addEventListener("click", () => { stopCompositionPreview(true); applyEditorPreview(); });
  const canvas = document.getElementById("preview-canvas-container");
  const media = document.createElement("video"); media.id = "composition-base-video"; media.className = "creative-base-video";
  media.playsInline = true; media.preload = "metadata"; media.hidden = true; media.setAttribute("aria-label", "Composition video preview");
  canvas.prepend(media);
  const layers = document.createElement("div"); layers.id = "creative-preview-layers"; layers.setAttribute("aria-hidden", "true");
  layers.innerHTML = '<div id="creative-preview-tracks"></div><div id="creative-preview-overlays"></div>';
  canvas.insertBefore(layers, document.querySelector(".canvas-captions"));
}
function syncCreativeEditor() {
  const root = document.getElementById("creative-editor");
  if (!root) return;
  const hook = selectedHook(), locked = !hook || studioBusy() || sourceChanged();
  if (compositionPreview && compositionPreview.hook !== hook) stopCompositionPreview(true);
  for (const [group, spec] of Object.entries(CREATIVE_LISTS)) {
    const list = document.getElementById("creative-list-" + group), items = hook?.effects?.[group] || [];
    list.replaceChildren(...items.map((item, index) => creativeItemRow(group, item, index, items.length, locked)));
    document.querySelector("#creative-" + group + ' [data-creative-action="add"]').disabled = locked || items.length >= spec.limit;
  }
  document.getElementById("composition-seek").max = creativeDuration(hook) || 1;
  root.querySelectorAll("#composition-seek, #composition-play, #composition-stop").forEach(field => { field.disabled = locked || Boolean(creativeValidationError(hook)); });
}
function updateCreativeControls() {
  const root = document.getElementById("creative-editor"); if (!root) return;
  const hook = selectedHook(), locked = !hook || studioBusy() || sourceChanged();
  for (const [group, spec] of Object.entries(CREATIVE_LISTS)) {
    const add = document.querySelector("#creative-" + group + ' [data-creative-action="add"]');
    if (add) add.disabled = locked || (hook?.effects?.[group]?.length || 0) >= spec.limit;
  }
  root.querySelectorAll("[data-list-action]").forEach(button => {
    const index = Number(button.dataset.listIndex), count = hook?.effects?.[button.dataset.listGroup]?.length || 0;
    button.disabled = locked || button.dataset.listAction === "up" && !index || button.dataset.listAction === "down" && index >= count - 1;
  });
  root.querySelectorAll("#composition-seek, #composition-play").forEach(field => { field.disabled = locked || Boolean(creativeValidationError(hook)); });
}
function creativeItemRow(group, item, index, count, locked) {
  const spec = CREATIVE_LISTS[group], row = document.createElement("fieldset"); row.className = "creative-item";
  const legend = document.createElement("legend"); legend.textContent = spec.item + " " + (index + 1); row.append(legend);
  const fields = document.createElement("div"); fields.className = "editor-fields";
  for (const [key, [name, fallback, min, max, step]] of Object.entries(spec.fields)) {
    const label = document.createElement("label"), input = document.createElement(Array.isArray(min) ? "select" : "input");
    input.id = "creative-" + group + "-" + index + "-" + key; label.htmlFor = input.id; label.textContent = name;
    if (Array.isArray(min)) min.forEach(value => input.add(new Option(value, value)));
    else if (typeof fallback === "number") { input.type = "number"; input.min = min; input.max = max; input.step = step; input.required = true; }
    else { input.type = fallback.startsWith("#") ? "color" : "text"; input.maxLength = key === "source" ? 38 : 240; }
    input.value = item[key] === null ? "" : item[key] ?? fallback; input.disabled = locked;
    input.setAttribute("aria-describedby", "editor-field-error");
    input.addEventListener("input", () => editCreativeField(group, index, key, input)); label.append(input); fields.append(label);
  }
  row.append(fields);
  const actions = document.createElement("div"); actions.className = "caption-actions";
  for (const [action, label, disabled] of [["up", "Move up", !index], ["down", "Move down", index === count - 1], ["remove", "Remove", false]]) {
    const button = document.createElement("button"); button.type = "button"; button.textContent = label;
    button.setAttribute("aria-label", label + " " + spec.item + " " + (index + 1)); button.disabled = locked || disabled;
    button.dataset.listAction = action; button.dataset.listGroup = group; button.dataset.listIndex = index;
    button.addEventListener("click", () => changeCreativeList(group, action, index)); actions.append(button);
  }
  if (["segments", "tracks"].includes(group)) {
    const label = document.createElement("label"), file = document.createElement("input");
    file.type = "file";
    const videoTypes = document.getElementById("local-video-file").accept;
    const updatePicker = () => {
      const audio = group === "tracks" && item.kind === "audio";
      label.textContent = audio ? "Import audio or a video with sound" : "Import video for this " + spec.item;
      file.accept = audio ? videoTypes + ",.mp3,.m4a,.aac,.wav,.ogg,.flac" : videoTypes;
      label.append(file);
    };
    updatePicker();
    if (group === "tracks") fields.querySelector("select").addEventListener("change", updatePicker);
    file.disabled = locked; file.addEventListener("change", () => uploadCreativeSource(group, index, file)); actions.append(label);
  }
  row.append(actions); return row;
}
function editCreativeField(group, index, key, field) {
  const hook = selectedHook(); if (!hook || field.disabled) return;
  const value = field.type === "number" ? field.value === "" ? null : Number(field.value) : field.value;
  recordEditorChange(hook, "creative-" + group + "-" + index + "-" + key);
  hook.effects[group][index][key] = value;
  field.setAttribute("aria-invalid", String(!field.checkValidity()));
  document.getElementById("editor-field-error").textContent = editorValidationError(hook);
  editorChanged();
}
function addCreativeItem(group) {
  const hook = selectedHook(), spec = CREATIVE_LISTS[group]; if (!hook || studioBusy() || sourceChanged() || (hook.effects?.[group]?.length || 0) >= spec.limit) return;
  const duration = creativeDuration(hook), time = Math.min(Math.max(0, duration - .001), creativeTime(hook));
  const item = Object.fromEntries(Object.entries(spec.fields).map(([key, [, value]]) => [key, value]));
  if (["overlays", "tracks"].includes(group)) Object.assign(item, { start: time, end: Math.min(duration, time + 2) });
  if (group === "tracks") item.source_start = hook.start;
  if (group === "segments") Object.assign(item, { start: hook.start, end: hook.end });
  if (group === "keyframes") Object.assign(item, { time, ...motionAt(hook, time) });
  recordEditorChange(hook); hook.effects = editorValues(EFFECT_FIELDS, hook.effects);
  const list = hook.effects[group] ||= [];
  if (group === "keyframes") { const existing = list.findIndex(frame => Math.abs(frame.time - time) < .001); if (existing >= 0) list[existing] = item; else list.push(item); list.sort((a, b) => a.time - b.time); }
  else list.push(item);
  syncCreativeEditor(); editorChanged();
}
function changeCreativeList(group, action, index) {
  const hook = selectedHook(), list = hook?.effects?.[group]; if (!list || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook);
  if (action === "remove") list.splice(index, 1);
  else { const target = index + (action === "up" ? -1 : 1); if (target < 0 || target >= list.length) return; [list[index], list[target]] = [list[target], list[index]]; }
  stopCompositionPreview(true); syncCreativeEditor(); editorChanged();
}
async function uploadCreativeSource(group, index, field) {
  const file = field.files?.[0], hook = selectedHook(); if (!file || !hook || studioBusy() || sourceChanged()) return;
  sourceUploading = true; updateJobControls();
  field.disabled = true; document.getElementById("editor-status").textContent = "Importing local media for this track.";
  try {
    if (file.size > 2 * 1024 ** 3) throw new Error("Local media must be 2 GiB or smaller.");
    const audio = group === "tracks" && hook.effects[group][index].kind === "audio";
    const response = await fetch("/api/sources" + (audio ? "?kind=audio" : ""), { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(file.name) }, body: file, signal: AbortSignal.timeout(1800000) }), data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Media import failed.");
    if (selectedHook() !== hook || !hook.effects?.[group]?.[index]) return;
    recordEditorChange(hook); const item = hook.effects[group][index]; item.source = data.url;
    if (group === "segments") { item.start = 0; item.end = data.duration; } else { item.source_start = 0; item.end = Math.min(item.end, item.start + data.duration); }
    syncCreativeEditor(); editorChanged();
  } catch (error) { document.getElementById("editor-status").textContent = error.message || "Could not import media. Your existing source is unchanged."; }
  finally { sourceUploading = false; updateJobControls(); field.disabled = false; field.value = ""; }
}

function captionWordEditor(cue, index, locked) {
  const words = cue.words || [], valid = validCaptionWords(cue);
  let content = '<details class="caption-word-editor"><summary>Word timing and emphasis</summary><p class="editor-help">' + (words.length ? "Supplied word timings. Editing text clears these timings. Check each word against the source." : "Phrase timing only. Highlighting waits for real word timings. Enter each boundary manually to enable word highlighting.") + '</p>';
  if (!words.length) content += '<button type="button" onclick="addManualWordTiming(' + index + ')" ' + (locked ? "disabled" : "") + '>Enter word timings</button>';
  else {
    words.forEach((word, wi) => {
      content += '<div class="caption-word-row"><span>' + escapeHtml(word.word) + '</span>';
      for (const edge of ["start", "end"]) content += '<label>' + (edge === "start" ? "Start" : "End") + ' (source seconds)<input type="number" min="' + cue.start + '" max="' + cue.end + '" step="0.001" value="' + (word[edge] ?? "") + '" aria-label="Caption ' + (index + 1) + ' word ' + (wi + 1) + ' ' + edge + '" aria-invalid="' + !valid + '" oninput="editCaptionWord(' + index + ', ' + wi + ', \'' + edge + '\', this)" ' + (locked ? "disabled" : "") + ' /></label>';
      content += '<button type="button" onclick="emphasizeCaptionWord(' + index + ', ' + wi + ')" ' + (locked ? "disabled" : "") + '>Emphasize</button></div>';
    });
    content += '<button type="button" onclick="clearCaptionWords(' + index + ')" ' + (locked ? "disabled" : "") + '>Remove word timings</button>';
  }
  return content + '</details>';
}
function setCaptionWordTrack(hook, cues) { hook.caption_track = { source: hook.cues, cues }; hook.caption_edits = []; }
function addManualWordTiming(index) {
  const hook = selectedHook(); if (!hook || studioBusy() || sourceChanged()) return;
  const cues = editedCaptionCues(hook).map(cue => ({ ...cue })); if (!cues[index]) return;
  if (cues[index].text.trim().split(/\s+/u).length > 200) { document.getElementById("caption-edit-status").textContent = "Split this caption before adding more than 200 word timings."; return; }
  recordEditorChange(hook); cues[index].words = cues[index].text.trim().split(/\s+/u).map(word => ({ word, start: null, end: null }));
  setCaptionWordTrack(hook, cues); renderCaptionEditor(); editorChanged();
}
function clearCaptionWords(index) {
  const hook = selectedHook(); if (!hook || studioBusy() || sourceChanged()) return;
  const cues = editedCaptionCues(hook).map(cue => ({ ...cue })); recordEditorChange(hook); delete cues[index].words;
  setCaptionWordTrack(hook, cues); renderCaptionEditor(); editorChanged();
}
function editCaptionWord(index, wordIndex, edge, field) {
  const hook = selectedHook(); if (!hook || field.disabled) return;
  const cues = JSON.parse(JSON.stringify(editedCaptionCues(hook))); if (!cues[index]?.words?.[wordIndex]) return;
  recordEditorChange(hook, "caption-word-" + index + "-" + wordIndex + "-" + edge);
  cues[index].words[wordIndex][edge] = field.value === "" ? null : Number(field.value);
  setCaptionWordTrack(hook, cues);
  const valid = validCaptionWords(cues[index]);
  field.closest(".caption-word-editor").querySelectorAll("input").forEach(input => input.setAttribute("aria-invalid", String(!valid)));
  editorChanged();
  document.getElementById("caption-edit-status").textContent = valid ? "Word timing saved. Check the highlight against the source." : "Fill each word boundary in order within the caption.";
}
function emphasizeCaptionWord(index, wordIndex) {
  const hook = selectedHook(), word = editedCaptionCues(hook)[index]?.words?.[wordIndex]?.word; if (!word || studioBusy() || sourceChanged()) return;
  const terms = emphasisTokens(hook.subtitle_layout?.emphasis_words), token = emphasisToken(word);
  if (terms.has(token)) terms.delete(token); else terms.add(token);
  const value = [...terms].join(" ");
  if (!validOverlayText(value, 500) || hook.editor_drafts?.["layout-emphasis-words"] !== undefined) {
    document.getElementById("caption-edit-status").textContent = "Check the emphasized words in Subtitle layout. The list can contain up to 500 characters.";
    return;
  }
  recordEditorChange(hook); hook.subtitle_layout = { ...previewSubtitleLayout(hook), emphasis_words: value };
  syncEditor(); editorChanged();
}
function renderCreativeCaption(phrase, cue, hook, time) {
  const layout = previewSubtitleLayout(hook), selected = emphasisTokens(layout.emphasis_words), words = validCaptionWords(cue) ? cue?.words || [] : [];
  const active = words.findIndex(word => word.start <= time && time < word.end);
  const signature = JSON.stringify([cue?.text, layout.highlight_words && active, layout.highlight_color, layout.emphasis_color, layout.emphasis_words]);
  if (phrase.dataset.creativeSignature === signature) return;
  phrase.dataset.creativeSignature = signature;
  if (!selected.size && (!layout.highlight_words || active < 0)) {
    phrase.textContent = cue?.text || "";
    return;
  }
  let index = 0;
  phrase.replaceChildren(...(cue?.text.match(/\S+|\s+/gu) || []).map(token => {
    const span = document.createElement("span"); span.textContent = token;
    if (/\S/u.test(token)) {
      const word = words[index++], emphasis = selected.has(emphasisToken(token));
      const active = layout.highlight_words && word && word.start <= time && time < word.end;
      if (active || emphasis) {
        const key = active ? "highlight_color" : "emphasis_color";
        span.style.color = layout[key] ?? SUBTITLE_FIELDS[key][1];
      }
      if (emphasis) span.style.fontWeight = "800";
    }
    return span;
  }));
}

function localPreviewPath(source) { const match = /^local:([0-9a-f]{32})$/.exec(source || ""); return match ? "/api/sources/" + match[1] + "/video" : ""; }
function seekComposition(time) {
  const hook = selectedHook(); if (!hook || studioBusy() || sourceChanged() || creativeValidationError(hook)) return;
  const playing = compositionPreview?.hook === hook && compositionPreview.playing;
  if (currentPreviewMode !== "canvas") switchPreviewMode("canvas");
  pausePreview(currentPreviewMode); compositionPreview = { hook, time: Math.max(0, Math.min(creativeDuration(hook), time)), playing, last: 0 };
  updateCompositionFrame(); if (playing) startCompositionFrame();
}
function stopCompositionPreview(reset = false) {
  if (compositionFrame && typeof cancelAnimationFrame === "function") cancelAnimationFrame(compositionFrame); compositionFrame = 0;
  if (compositionPreview) compositionPreview.playing = false;
  document.getElementById("composition-base-video")?.pause?.(); previewTrackMedia.forEach(media => media.pause());
  if (reset) { compositionPreview = null; const media = document.getElementById("composition-base-video"); if (media) media.hidden = true; }
  const button = document.getElementById("composition-play"); if (button) button.textContent = "Play sequence";
}
function toggleCompositionPreview() {
  const hook = selectedHook(); if (!hook || creativeValidationError(hook)) return;
  if (compositionPreview?.playing) { stopCompositionPreview(); return; }
  seekComposition(compositionPreview?.hook === hook && compositionPreview.time < creativeDuration(hook) ? compositionPreview.time : 0);
  if (!compositionPreview) return;
  compositionPreview.playing = true; document.getElementById("composition-play").textContent = "Pause sequence";
  document.getElementById("composition-status").textContent = "Playing local sequence preview.";
  startCompositionFrame();
}
function startCompositionFrame() {
  if (compositionFrame) cancelAnimationFrame(compositionFrame);
  const frame = now => {
    compositionFrame = 0; const state = compositionPreview; if (!state?.playing) return;
    const media = document.getElementById("composition-base-video");
    if (state.last && media?.readyState >= 2 && !media.seeking) state.time += Math.min(.1, (now - state.last) / 1000);
    state.last = now;
    if (state.time >= creativeDuration(state.hook)) { state.time = creativeDuration(state.hook); stopCompositionPreview(); }
    updateCompositionFrame(); if (state.playing) compositionFrame = requestAnimationFrame(frame);
  };
  compositionFrame = requestAnimationFrame(frame);
}
function updateCompositionFrame() {
  const state = compositionPreview; if (!state) return;
  const selected = sequenceAt(state.hook, state.time), source = selected?.source || sourceForHooks;
  const video = document.getElementById("composition-base-video"), path = localPreviewPath(source);
  if (!path) { stopCompositionPreview(); document.getElementById("composition-status").textContent = "Local sequence playback needs uploaded media. Render a draft to preview linked footage."; return; }
  video.hidden = false;
  if (video.getAttribute("src") !== path) video.src = path;
  if (!video.seeking && Math.abs(video.currentTime - selected.sourceTime) > .12) video.currentTime = selected.sourceTime;
  if (state.playing && video.paused) video.play().catch(() => { stopCompositionPreview(); document.getElementById("composition-status").textContent = "This media cannot play in the browser. Render a draft to check the sequence."; });
  previewSourceTime = selected.sourceTime; previewTimeConfirmed = video.readyState >= 2;
  renderSubtitles(); applyEditorPreview();
}
function applyCreativePreview(hook, effects, layout, canvas, scale) {
  const layerBox = document.getElementById("creative-preview-layers"); if (!layerBox) return;
  const time = creativeTime(hook), motion = motionAt(hook, time), transition = transitionAt(hook, time);
  const base = document.getElementById("local-source-canvas"), composed = document.getElementById("composition-base-video");
  const activeComposition = compositionPreview?.hook === hook;
  base.style.visibility = activeComposition ? "hidden" : "";
  const media = activeComposition ? composed : base;
  media.style.objectFit = base.style.objectFit; media.style.objectPosition = motion.x * 100 + "% " + motion.y * 100 + "%";
  media.style.transformOrigin = motion.x * 100 + "% " + motion.y * 100 + "%";
  media.style.transform = (transition.x ? "translateX(" + transition.x * 100 + "%) " : "") + "scale(" + motion.zoom + ")";
  media.style.filter = base.style.filter;
  media.style.opacity = fadeAt(time, creativeDuration(hook), effects.video_fade_in, effects.video_fade_out) * transition.opacity;
  if (activeComposition) media.volume = Math.min(1, effects.audio_volume * fadeAt(time, creativeDuration(hook), effects.audio_fade_in, effects.audio_fade_out));
  const cue = activeComposition && sequenceAt(hook, time)?.source ? null : editedCaptionCues(hook).findLast(cue => cue.start <= previewSourceTime && previewSourceTime < cue.end && cue.text.trim());
  const phrase = document.querySelector("#canvas-subtitle-preview > span");
  if (phrase) renderCreativeCaption(phrase, cue, hook, previewSourceTime);
  const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const captionMotion = reduced ? animationAt("none", 0) : animationAt(layout.animation, previewSourceTime - (cue?.start ?? previewSourceTime));
  const captionBox = document.querySelector(".canvas-caption-text");
  if (captionBox) captionBox.style.transform = "translateY(" + captionMotion.y * canvas.clientHeight + "px) scale(" + captionMotion.scaleX + "," + captionMotion.scaleY + ")";
  const trackBox = document.getElementById("creative-preview-tracks"), overlayBox = document.getElementById("creative-preview-overlays");
  overlayBox.replaceChildren();
  const activeTracks = new Set();
  (effects.tracks || []).forEach((track, index) => {
    const path = localPreviewPath(track.source || sourceForHooks), active = time >= track.start && time < track.end;
    if (!path || !active) return;
    activeTracks.add(index);
    let trackMedia = previewTrackMedia.get(index);
    if (trackMedia?.tagName.toLowerCase() !== track.kind) { trackMedia?.pause(); trackMedia?.remove(); trackMedia = document.createElement(track.kind); trackMedia.playsInline = true; trackMedia.preload = "metadata"; previewTrackMedia.set(index, trackMedia); }
    if (trackMedia.getAttribute("src") !== path) trackMedia.src = path;
    const sourceTime = (track.source_start || 0) + time - track.start;
    if (!trackMedia.seeking && Math.abs(trackMedia.currentTime - sourceTime) > .15) trackMedia.currentTime = sourceTime;
    trackMedia.volume = Math.min(1, track.volume ?? 1);
    if (compositionPreview?.playing || isPlaying) { if (trackMedia.paused) trackMedia.play().catch(() => {}); } else trackMedia.pause();
    const ratio = trackMedia.videoWidth && trackMedia.videoHeight ? trackMedia.videoHeight / trackMedia.videoWidth * 1080 / 1920 : 1;
    const trackWidth = Math.min(track.width ?? .35, 1 / ratio), trackHeight = trackWidth * ratio;
    const x = Math.max(trackWidth / 2, Math.min(1 - trackWidth / 2, track.x ?? .5));
    const y = Math.max(trackHeight / 2, Math.min(1 - trackHeight / 2, track.y ?? .5));
    Object.assign(trackMedia.style, { position: "absolute", left: x * 100 + "%", top: y * 100 + "%", width: trackWidth * 100 + "%", maxHeight: "100%", objectFit: "contain", transform: "translate(-50%,-50%)", opacity: track.opacity ?? 1 });
    trackMedia.hidden = false; trackMedia.style.zIndex = index;
    if (trackMedia.parentNode !== trackBox) trackBox.append(trackMedia);
  });
  previewTrackMedia.forEach((media, index) => { if (!activeTracks.has(index)) { media.pause(); media.hidden = true; } });
  (effects.overlays || []).filter(item => time >= item.start && time < item.end).forEach(item => {
    const layer = document.createElement("div"); layer.className = "creative-preview-layer";
    const motion = reduced ? animationAt("none", 0) : animationAt(item.animation, time - item.start);
    Object.assign(layer.style, { left: item.x * 100 + "%", top: item.y * 100 + "%", fontSize: item.size * scale + "px", color: item.color, opacity: item.opacity,
      transform: "translate(-50%,calc(-50% + " + motion.y * canvas.clientHeight + "px)) scale(" + motion.scaleX + "," + motion.scaleY + ")" });
    if (item.kind === "sticker" && STICKER_PATHS[item.text]) {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      svg.setAttribute("viewBox", "0 0 100 100"); svg.style.width = item.size * scale + "px"; svg.style.height = item.size * scale + "px";
      path.setAttribute("d", STICKER_PATHS[item.text]); path.setAttribute("fill", item.color); svg.append(path); layer.append(svg);
    } else layer.textContent = item.text;
    overlayBox.append(layer);
  });
  const seek = document.getElementById("composition-seek"), clock = document.getElementById("composition-time");
  if (seek) { seek.max = creativeDuration(hook) || 1; if (seek !== document.activeElement) seek.value = Math.min(time, creativeDuration(hook)); }
  if (clock) clock.textContent = time.toFixed(3) + "s / " + creativeDuration(hook).toFixed(3) + "s";
  if (!compositionPreview && isPlaying && !sourceMotionFrame && typeof requestAnimationFrame === "function")
    sourceMotionFrame = requestAnimationFrame(() => {
      sourceMotionFrame = 0; if (!isPlaying || compositionPreview) return;
      const playing = document.getElementById(currentPreviewMode === "player" ? "local-source-preview" : "local-source-canvas");
      if (playing?.hasAttribute("src") && Number.isFinite(playing.currentTime)) previewSourceTime = playing.currentTime;
      renderSubtitles(); applyEditorPreview();
    });
}
