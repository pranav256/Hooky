const SUBTITLE_FIELDS = {
  font_size: ["Font size (1080px output)", 60, 24, 100, 1],
  bold: ["Bold captions", true],
  text_color: ["Text color", "#FFFFFF"],
  outline_color: ["Outline color", "#000000"],
  outline_width: ["Outline width (pixels)", 5, 0, 10, 0.5],
  background_color: ["Background color", "#000000"],
  background_opacity: ["Background opacity", 0, 0, 1, 0.05],
  position: ["Caption position", "bottom", ["top", "middle", "bottom"]],
  margin_x: ["Horizontal safe margin", 0.08, 0.04, 0.25, "any"],
  margin_y: ["Vertical safe margin", 0.12, 0.04, 0.35, "any"],
  animation: ["Caption animation", "none", ["none", "pop", "bounce", "slide", "scale"]],
  highlight_words: ["Highlight timed words", false],
  highlight_color: ["Active word color", "#FFD93D"],
  emphasis_words: ["Emphasized words (separate with spaces or commas)", ""],
  emphasis_color: ["Emphasis color", "#FFD93D"],
};
const SUBTITLE_PRESETS = {
  hormozi: { font: "Montserrat", font_size: 68, bold: true, text_color: "#FFD93D", outline_width: 7, margin_y: 520 / 1920, shadow: 0, uppercase: true },
  clean: { font: "Arial", font_size: 46, bold: false, text_color: "#FFFFFF", outline_color: "#101010", outline_width: 3, margin_y: 560 / 1920, shadow: 1, shadow_color: "#0000007f", uppercase: false },
  yellow: { font: "Montserrat", font_size: 54, bold: true, text_color: "#FFE500", outline_width: 4, margin_y: 520 / 1920, shadow: 1, uppercase: false },
  gold: { font: "Montserrat", font_size: 62, bold: true, text_color: "#E5C07B", outline_width: 5, margin_y: 520 / 1920, shadow: 1, uppercase: true },
  minimal: { font: "Georgia", font_size: 50, bold: false, text_color: "#F0F0F0", outline_color: "#151515", outline_width: 2, margin_y: 540 / 1920, shadow: 1, shadow_color: "#0000009f", uppercase: false },
  emerald: { font: "Consolas", font_size: 58, bold: true, text_color: "#34D399", outline_width: 5, margin_y: 520 / 1920, shadow: 1, uppercase: true },
  crimson: { font: "Montserrat", font_size: 64, bold: true, text_color: "#F43F5E", outline_width: 6, margin_y: 520 / 1920, shadow: 1, uppercase: true },
};
SUBTITLE_PRESETS.titanium = SUBTITLE_PRESETS.gold;
const EFFECT_FIELDS = {
  zoom: ["Zoom", 1, 1, 3, 0.05],
  brightness: ["Brightness", 0, -1, 1, 0.05],
  contrast: ["Contrast", 1, 0, 2, 0.05],
  saturation: ["Saturation", 1, 0, 2, 0.05],
  video_fade_in: ["Video fade in (seconds)", 0, 0, 5, 0.1],
  video_fade_out: ["Video fade out (seconds)", 0, 0, 5, 0.1],
  audio_volume: ["Audio volume (1 = original)", 1, 0, 2, 0.05],
  audio_fade_in: ["Audio fade in (seconds)", 0, 0, 5, 0.1],
  audio_fade_out: ["Audio fade out (seconds)", 0, 0, 5, 0.1],
  text_overlay: ["Text overlay", ""],
  text_position: ["Overlay position", "top", ["top", "middle", "bottom"]],
  auto_zoom: ["Punch in on timed emphasized words", false],
  transition: ["Sequence transition", "cut", ["cut", "fade", "slide"]],
  transition_duration: ["Transition duration (seconds)", 0.3, 0.05, 2, 0.05],
};
const EDITOR_FIELDS = ["title", "start", "end", "crop_x", "crop_y",
  "caption_edits", "caption_track", "style", "subtitle_layout", "effects", "editor_drafts"];
const editorHistory = new WeakMap();
let editorHook = null, previewSourceTime = 0, previewTimeConfirmed = false;

function validOverlayText(text, limit = 120) {
  return typeof text === "string" && Array.from(text).length <= limit &&
    !/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F]/u.test(text);
}
function editorValues(fields, value) {
  const normalized = Object.fromEntries(Object.entries(fields).map(([key, [, fallback, min, max]]) => {
    const item = value?.[key];
    const valid = typeof fallback === "number" ? Number.isFinite(item) && item >= min && item <= max
      : typeof fallback === "boolean" ? typeof item === "boolean"
      : Array.isArray(min) ? min.includes(item)
      : fallback.startsWith("#") ? typeof item === "string" && /^#[0-9a-f]{6}$/i.test(item)
      : validOverlayText(item, key === "emphasis_words" ? 500 : 120);
    return [key, valid ? item : fallback];
  }));
  for (const key of fields === EFFECT_FIELDS ? ["auto_zoom", "transition", "transition_duration"] : ["animation", "highlight_words", "highlight_color", "emphasis_words", "emphasis_color"])
    if (normalized[key] === fields[key]?.[1]) delete normalized[key];
  if (fields === EFFECT_FIELDS) for (const key of ["overlays", "keyframes", "segments", "tracks"])
    if (Array.isArray(value?.[key])) normalized[key] = JSON.parse(JSON.stringify(value[key]));
  return normalized;
}
function hookEditorFields(hook) {
  return { style: hook.style || activeSubtitleMode,
    subtitle_layout: hook.subtitle_layout ? editorValues(SUBTITLE_FIELDS, hook.subtitle_layout) : null,
    effects: hook.effects == null ? null : editorValues(EFFECT_FIELDS, hook.effects) };
}
function editorSnapshot(hook) {
  return JSON.parse(JSON.stringify(Object.fromEntries(EDITOR_FIELDS.map(key => [key, hook[key]]))));
}
function historyFor(hook) {
  if (!editorHistory.has(hook)) editorHistory.set(hook, { undo: [], redo: [], group: "" });
  return editorHistory.get(hook);
}
function recordEditorChange(hook, group = "") {
  if (!hook) return;
  const history = historyFor(hook);
  if (!group || history.group !== group) {
    history.undo.push(editorSnapshot(hook));
    if (history.undo.length > 100) history.undo.shift();
  }
  history.group = group;
  history.redo = [];
}
function endEditorChange() {
  const hook = selectedHook();
  if (hook) historyFor(hook).group = "";
  updateEditorControls();
}
function restoreEditorSnapshot(hook, snapshot) {
  for (const key of EDITOR_FIELDS) {
    if (Object.hasOwn(snapshot, key)) hook[key] = JSON.parse(JSON.stringify(snapshot[key]));
    else delete hook[key];
  }
  Object.assign(hook, hookTiming(hook.start, hook.end));
}
function undoEditor(redo = false) {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  const history = historyFor(hook), from = redo ? history.redo : history.undo;
  if (!from.length) return;
  (redo ? history.undo : history.redo).push(editorSnapshot(hook));
  restoreEditorSnapshot(hook, from.pop());
  history.group = "";
  invalidateDraftPreview();
  renderHooksList();
  updateSelectedHookDetails();
  persistStudio();
  document.getElementById("editor-status").textContent = redo ? "Change redone for this clip." : "Change undone for this clip.";
}
function editorFieldId(group, key) {
  return (group === "subtitle_layout" ? "layout-" : "effect-") + key.replaceAll("_", "-");
}
function restoreEditorDrafts(value) {
  const ids = new Set([
    ...Object.keys(SUBTITLE_FIELDS).map(key => editorFieldId("subtitle_layout", key)),
    ...Object.keys(EFFECT_FIELDS).map(key => editorFieldId("effects", key)),
  ]);
  return Object.fromEntries(Object.entries(value || {}).filter(([key, draft]) =>
    ids.has(key) && typeof draft === "string" && draft.length <= 4000));
}
function initializeEditor() {
  for (const [group, fields] of [["subtitle_layout", SUBTITLE_FIELDS], ["effects", EFFECT_FIELDS]]) {
    const box = document.getElementById(group === "subtitle_layout" ? "subtitle-layout-fields" : "effect-fields");
    for (const [key, [name, value, min, max, step]] of Object.entries(fields)) {
      const label = document.createElement("label"), field = document.createElement(Array.isArray(min) ? "select" : key === "text_overlay" ? "textarea" : "input");
      label.textContent = typeof value === "number" ? `${name} (${min} to ${max})` : name;
      field.id = editorFieldId(group, key);
      label.htmlFor = field.id;
      field.dataset.editorGroup = group;
      field.dataset.editorKey = key;
      field.setAttribute("aria-describedby", "editor-field-error");
      if (Array.isArray(min)) min.forEach(option => field.add(new Option(option, option)));
      else if (typeof value === "number") {
        field.type = "number"; field.min = min; field.max = max; field.step = step; field.required = true;
      } else if (typeof value === "boolean") field.type = "checkbox";
      else if (value.startsWith("#")) field.type = "color";
      else if (key === "text_overlay") field.rows = 2;
      else field.type = "text";
      field.addEventListener("input", () => editEditorField(group, key, field));
      label.append(field);
      box.append(label);
    }
  }
  const wall = document.querySelector(".club-video-wall");
  wall.addEventListener("focusout", endEditorChange);
  wall.addEventListener("change", endEditorChange);
  wall.addEventListener("keydown", event => {
    if (event.isComposing || !(event.ctrlKey || event.metaKey) || event.altKey) return;
    if (event.key.toLowerCase() === "z" || event.key.toLowerCase() === "y") {
      event.preventDefault();
      undoEditor(event.shiftKey || event.key.toLowerCase() === "y");
    }
  });
  for (const id of ["local-source-preview", "local-source-canvas"]) {
    const video = document.getElementById(id);
    for (const event of ["timeupdate", "seeked", "play", "pause"]) video.addEventListener(event, () => {
      if (id !== (currentPreviewMode === "player" ? "local-source-preview" : "local-source-canvas")) return;
      if (Number.isFinite(video.currentTime)) {
        previewSourceTime = video.currentTime; previewTimeConfirmed = true;
      }
      isPlaying = !video.paused;
      if (isPlaying && selectedHook() && previewSourceTime >= selectedHook().end) { video.pause(); isPlaying = false; }
      updateTimelineClock();
    });
    video.addEventListener("loadedmetadata", () => { video.currentTime = previewSourceTime; });
  }
  window.addEventListener("message", event => {
    if (!["https://www.youtube-nocookie.com", "https://www.youtube.com"].includes(event.origin)) return;
    const frame = document.getElementById(currentPreviewMode === "player" ? "youtube-embed-frame" : "canvas-video-frame");
    if (event.source !== frame.contentWindow) return;
    let data;
    try { data = typeof event.data === "string" ? JSON.parse(event.data) : event.data; } catch { return; }
    if (data?.event === "infoDelivery" && data.info) {
      if (Number.isFinite(data.info.currentTime)) { previewSourceTime = data.info.currentTime; previewTimeConfirmed = true; }
      if (Number.isFinite(data.info.playerState)) isPlaying = data.info.playerState === 1;
      if (isPlaying && selectedHook() && previewSourceTime >= selectedHook().end) pausePreview(currentPreviewMode);
      updateTimelineClock();
    }
  });
  for (const id of ["youtube-embed-frame", "canvas-video-frame"]) document.getElementById(id).addEventListener("load", () => {
    const frame = document.getElementById(id);
    if (frame.hasAttribute("src")) frame.contentWindow?.postMessage(JSON.stringify({ event: "listening", id }), "https://www.youtube-nocookie.com");
  });
  new ResizeObserver(applyEditorPreview).observe(document.getElementById("preview-canvas-container"));
  renderSavedLayouts();
  initializeCreativeEditor();
}
function activateEditorHook(hook) {
  const changed = editorHook !== hook;
  if (changed) {
    if (editorHook) historyFor(editorHook).group = "";
    pausePreview(currentPreviewMode);
    editorHook = hook; previewSourceTime = hook?.start || 0; previewTimeConfirmed = false;
    document.getElementById("editor-field-error").textContent = "";
    invalidateDraftPreview();
  }
  return changed;
}
function syncEditor() {
  const hook = selectedHook();
  document.getElementById("clip-title").value = hook?.title || "";
  const values = hook ? hookEditorFields(hook) : {};
  for (const field of document.querySelectorAll("[data-editor-group]")) {
    const group = field.dataset.editorGroup, key = field.dataset.editorKey;
    const value = (values[group] || (hook && group === "subtitle_layout" ? previewSubtitleLayout(hook) : editorValues(group === "subtitle_layout" ? SUBTITLE_FIELDS : EFFECT_FIELDS)))[key];
    if (field.type === "checkbox") field.checked = value ?? (group === "subtitle_layout" ? SUBTITLE_FIELDS : EFFECT_FIELDS)[key][1];
    else field.value = value ?? (group === "subtitle_layout" ? SUBTITLE_FIELDS : EFFECT_FIELDS)[key][1];
    if (hook?.editor_drafts?.[field.id] !== undefined) field.value = hook.editor_drafts[field.id];
    field.setAttribute("aria-invalid", String(!validEditorField(field)));
  }
  document.getElementById("layout-mode").textContent = hook?.subtitle_layout ? "Custom layout" : "Using selected subtitle preset";
  document.getElementById("editor-field-error").textContent = editorValidationError(hook);
  updateOverlayCount();
  syncCreativeEditor();
  renderTimeline();
  updateEditorControls();
}
function updateEditorControls() {
  const hook = selectedHook(), locked = !hook || studioBusy() || sourceChanged();
  document.querySelectorAll("[data-editor-group], #clip-title, .editor-timeline input, .editor-timeline button, .editor-library button, .editor-library input, .editor-library select, .creative-section input, .creative-section button, .creative-section select, #reset-effects, #layout-reset")
    .forEach(field => { field.disabled = locked; });
  const history = hook && historyFor(hook);
  document.getElementById("editor-undo").disabled = locked || !history.undo.length;
  document.getElementById("editor-redo").disabled = locked || !history.redo.length;
  document.getElementById("caption-undo").disabled = locked || !history.undo.length;
  updateCreativeControls();
}
function editorClipTitle(value) {
  return Array.from(typeof value === "string" ? value : "").slice(0, 100).join("");
}
function editClipTitle(field) {
  const hook = selectedHook();
  if (!hook || field.disabled) return;
  field.value = editorClipTitle(field.value);
  if (field.value === hook.title) return;
  recordEditorChange(hook, "title"); hook.title = field.value;
  const button = document.querySelector('.hook-select[aria-pressed="true"]');
  if (button) button.textContent = hook.title || "Untitled clip";
  editorChanged();
}
function validEditorField(field) {
  return field.checkValidity() && !field.value.includes("\0") &&
    (field.id !== "effect-text-overlay" || validOverlayText(field.value)) &&
    (field.id !== "layout-emphasis-words" || validOverlayText(field.value, 500));
}
function editorValidationError(hook) {
  if (hook?.editor_drafts?.["layout-emphasis-words"] !== undefined)
    return "Use up to 500 characters for emphasized words. Remove any control characters.";
  return hook?.editor_drafts && Object.keys(hook.editor_drafts).length
    ? "Enter values within the labeled limits. Text overlays allow up to 120 Unicode characters and no control characters except tabs and line breaks." : creativeValidationError(hook);
}
function updateOverlayCount() {
  document.getElementById("overlay-character-count").textContent = `${Array.from(document.getElementById("effect-text-overlay").value).length} / 120 characters`;
}
function editEditorField(group, key, field) {
  const hook = selectedHook();
  if (!hook || field.disabled) return;
  const invalid = !validEditorField(field);
  field.setAttribute("aria-invalid", String(invalid));
  updateOverlayCount();
  if (invalid) {
    recordEditorChange(hook, group + key);
    hook.editor_drafts = { ...hook.editor_drafts, [field.id]: field.value };
    document.getElementById("editor-field-error").textContent = editorValidationError(hook);
    persistStudio(); updateCaptionControls(); updateEditorControls(); return;
  }
  const fields = group === "subtitle_layout" ? SUBTITLE_FIELDS : EFFECT_FIELDS;
  const value = field.type === "checkbox" ? field.checked : field.type === "number" ? Number(field.value) : field.value;
  if (hook[group]?.[key] === value && hook.editor_drafts?.[field.id] === undefined) return;
  recordEditorChange(hook, group + key);
  if (hook.editor_drafts) delete hook.editor_drafts[field.id];
  document.getElementById("editor-field-error").textContent = editorValidationError(hook);
  hook[group] = { ...editorValues(fields, hook[group] || (group === "subtitle_layout" ? previewSubtitleLayout(hook) : null)), [key]: value };
  document.getElementById("layout-mode").textContent = hook.subtitle_layout ? "Custom layout" : "Using selected subtitle preset";
  editorChanged();
}
function editorChanged() {
  const saved = persistStudio();
  prepareSubtitles(); applyEditorPreview(); updateEditorControls(); updateCaptionControls();
  document.getElementById("editor-status").textContent = saved ? "Changes saved in this browser. Save the project to keep a named copy." : "Changes kept for this session. Browser storage is unavailable.";
  invalidateDraftPreview();
}
function invalidateDraftPreview() {
  const draft = document.getElementById("draft-preview");
  draft.querySelector("video").pause(); draft.hidden = true;
}
function resetSubtitleLayout() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook); hook.subtitle_layout = null; clearEditorDrafts(hook, "layout-"); syncEditor(); editorChanged();
}
function resetEffects() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook); hook.effects = editorValues(EFFECT_FIELDS); clearEditorDrafts(hook, "effect-"); syncEditor(); editorChanged();
}
function clearEditorDrafts(hook, prefix) {
  for (const key of Object.keys(hook.editor_drafts || {})) if (key.startsWith(prefix)) delete hook.editor_drafts[key];
}
function savedLayouts() {
  try {
    const layouts = JSON.parse(localStorage.getItem("hooky_subtitle_layouts_v1") || "[]");
    return Array.isArray(layouts) ? layouts.filter(item => typeof item?.name === "string" && item.layout).slice(0, 12) : [];
  } catch { return []; }
}
function renderSavedLayouts() {
  const select = document.getElementById("saved-subtitle-layout");
  select.replaceChildren(new Option("Choose saved layout", ""));
  savedLayouts().forEach((item, index) => select.add(new Option(item.name.slice(0, 40), String(index))));
}
function saveSubtitleLayout() {
  const hook = selectedHook(), field = document.getElementById("subtitle-layout-name"), name = field.value.trim();
  if (!hook || studioBusy() || sourceChanged()) return;
  if (Object.keys(hook.editor_drafts || {}).some(key => key.startsWith("layout-"))) {
    document.getElementById("editor-status").textContent = "Correct the layout values before saving."; return;
  }
  if (!name) { document.getElementById("editor-status").textContent = "Name the layout before saving."; field.focus(); return; }
  const layouts = savedLayouts().filter(item => item.name !== name);
  layouts.unshift({ name: name.slice(0, 40), layout: editorValues(SUBTITLE_FIELDS, hook.subtitle_layout || previewSubtitleLayout(hook)) });
  try {
    localStorage.setItem("hooky_subtitle_layouts_v1", JSON.stringify(layouts.slice(0, 12)));
    renderSavedLayouts(); document.getElementById("saved-subtitle-layout").value = "0";
    document.getElementById("editor-status").textContent = "Layout saved in this browser. Apply it to any clip.";
  } catch { document.getElementById("editor-status").textContent = "Could not save the layout. Browser storage is unavailable."; }
}
function applySavedLayout() {
  const hook = selectedHook(), selected = document.getElementById("saved-subtitle-layout").value;
  const item = selected === "" ? null : savedLayouts()[Number(selected)];
  if (!hook || !item || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook); hook.subtitle_layout = editorValues(SUBTITLE_FIELDS, item.layout); clearEditorDrafts(hook, "layout-"); syncEditor(); editorChanged();
}
function timelineDuration() {
  return Number.isFinite(currentSourceDuration) ? currentSourceDuration : Math.max(1, ...CURRENT_HOOKS.map(hook => hook.end), previewSourceTime);
}
function renderTimeline() {
  const hook = selectedHook(), duration = timelineDuration();
  for (const id of ["timeline-seek", "timeline-trim-start", "timeline-trim-end", "seek-seconds"]) document.getElementById(id).max = duration;
  document.getElementById("timeline-trim-start").value = hook?.start || 0;
  document.getElementById("timeline-trim-end").value = hook?.end || duration;
  document.getElementById("timeline-origin").textContent = "0.000s";
  document.getElementById("timeline-duration").textContent = duration.toFixed(3) + "s";
  const track = document.getElementById("timeline-track"), selected = document.getElementById("timeline-selection");
  selected.style.left = (hook?.start || 0) / duration * 100 + "%";
  selected.style.width = hook ? (hook.end - hook.start) / duration * 100 + "%" : "0";
  document.getElementById("timeline-caption-blocks").replaceChildren(...editedCaptionCues(hook).filter(cue => validCaptionCue(cue, duration)).map((cue, index) => {
    const button = document.createElement("button");
    button.type = "button"; button.className = "timeline-caption";
    button.style.left = cue.start / duration * 100 + "%"; button.style.width = (cue.end - cue.start) / duration * 100 + "%";
    button.textContent = cue.text; button.title = `${cue.start.toFixed(3)} to ${cue.end.toFixed(3)} seconds: ${cue.text}`;
    button.setAttribute("aria-label", `Seek to caption ${index + 1} at ${cue.start.toFixed(3)} seconds`);
    button.dataset.start = cue.start; button.dataset.end = cue.end;
    button.classList.toggle("outside-trim", !hook || cue.end <= hook.start || cue.start >= hook.end);
    button.addEventListener("click", () => seekEditor(cue.start)); return button;
  }));
  track.setAttribute("aria-label", hook ? `Selected clip from ${hook.start.toFixed(3)} to ${hook.end.toFixed(3)} source seconds` : "Select a clip to edit");
  updateTimelineClock();
}
function updateTimelineClock() {
  const duration = timelineDuration();
  document.getElementById("timeline-playhead").style.left = Math.min(100, previewSourceTime / duration * 100) + "%";
  document.getElementById("timeline-seek").value = previewSourceTime;
  const input = document.getElementById("seek-seconds");
  if (input !== document.activeElement) input.value = previewSourceTime.toFixed(3);
  document.getElementById("timeline-time").textContent = `${previewSourceTime.toFixed(3)}s${previewTimeConfirmed ? "" : " requested"}`;
  document.querySelectorAll(".timeline-caption").forEach(block => block.classList.toggle("active", Number(block.dataset.start) <= previewSourceTime && Number(block.dataset.end) > previewSourceTime));
  document.getElementById("preview-play-btn").textContent = isPlaying ? "Pause preview" : "Play preview";
  document.getElementById("preview-play-btn").setAttribute("aria-pressed", String(isPlaying));
  renderSubtitles(); applyEditorPreview();
}
function seekEditor(seconds) {
  if (!selectedHook() || sourceChanged() || studioBusy() || !Number.isFinite(seconds)) return;
  stopCompositionPreview(true);
  previewSourceTime = Math.max(0, Math.min(timelineDuration(), seconds)); previewTimeConfirmed = false;
  for (const id of ["local-source-preview", "local-source-canvas"]) {
    const video = document.getElementById(id);
    if (video.hasAttribute("src")) video.currentTime = previewSourceTime;
  }
  for (const id of ["youtube-embed-frame", "canvas-video-frame"]) {
    const frame = document.getElementById(id);
    if (frame.hasAttribute("src")) frame.contentWindow?.postMessage(JSON.stringify({ event: "command", func: "seekTo", args: [previewSourceTime, true] }), "https://www.youtube-nocookie.com");
  }
  updateTimelineClock();
}
function seekEditorInput(field) {
  const valid = field.value !== "" && field.checkValidity();
  field.setAttribute("aria-invalid", String(!valid));
  if (valid) seekEditor(Number(field.value));
}
function trimTimeline(edge, value) {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  const seconds = Math.round(Number(value) * 1000) / 1000;
  const start = edge === "start" ? Math.min(seconds, hook.end - 0.001) : hook.start;
  const end = edge === "end" ? Math.max(seconds, hook.start + 0.001) : hook.end;
  setHookTiming(start, end, "trim-" + edge);
}
function previewSubtitlePreset(hook) {
  const style = (hook.style || activeSubtitleMode) === "auto" ? autoDetectedStyle : hook.style || activeSubtitleMode;
  return SUBTITLE_PRESETS[style] || SUBTITLE_PRESETS.hormozi;
}
function previewSubtitleLayout(hook) {
  return editorValues(SUBTITLE_FIELDS, hook.subtitle_layout || { ...previewSubtitlePreset(hook), margin_x: 80 / 1080 });
}
function fadeAt(time, duration, fadeIn, fadeOut) {
  fadeIn = Math.min(fadeIn, duration); fadeOut = Math.min(fadeOut, duration);
  return Math.max(0, Math.min(1, fadeIn > 0 ? time / fadeIn : 1)) *
    Math.max(0, Math.min(1, fadeOut > 0 ? (duration - time) / fadeOut : 1));
}
function fitEditorPreviewText(element, height) {
  const renderedHeight = element.getBoundingClientRect().height;
  if (height > 0 && renderedHeight > height)
    element.style.fontSize = parseFloat(element.style.fontSize) * height / renderedHeight + "px";
}
function applyEditorPreview() {
  const hook = selectedHook();
  if (!hook) return;
  const effect = editorValues(EFFECT_FIELDS, hook.effects), layout = previewSubtitleLayout(hook);
  const video = document.getElementById("local-source-canvas"), canvas = document.getElementById("preview-canvas-container");
  const local = /^local:/.test(sourceForHooks), time = creativeTime(hook), duration = creativeDuration(hook);
  const fade = fadeAt(time, duration, effect.video_fade_in, effect.video_fade_out);
  video.style.transform = `scale(${effect.zoom})`;
  video.style.filter = `brightness(${Math.max(0, 1 + effect.brightness)}) contrast(${effect.contrast}) saturate(${effect.saturation})`;
  video.style.opacity = fade;
  video.style.objectFit = (activeFramingMode === "auto" ? autoDetectedFraming : activeFramingMode) === "center" ? "cover" : "contain";
  video.style.objectPosition = `${(hook.crop_x ?? 0.5) * 100}% ${(hook.crop_y ?? 0.5) * 100}%`;
  video.volume = Math.min(1, effect.audio_volume * fadeAt(time, duration, effect.audio_fade_in, effect.audio_fade_out));
  const overlay = document.getElementById("canvas-text-overlay");
  overlay.textContent = effect.text_overlay; overlay.dataset.position = effect.text_position;
  const captions = document.querySelector(".canvas-captions"), text = document.getElementById("canvas-subtitle-preview");
  captions.dataset.position = layout.position;
  captions.style.setProperty("--caption-margin-x", layout.margin_x * 100 + "%");
  captions.style.setProperty("--caption-margin-y", layout.margin_y * 100 + "%");
  const scale = canvas.clientWidth / 1080;
  const preset = previewSubtitlePreset(hook);
  text.style.fontFamily = `${preset.font}, ${preset.font === "Georgia" ? "serif" : preset.font === "Consolas" ? "monospace" : "sans-serif"}`;
  text.style.letterSpacing = "normal";
  text.style.textTransform = !hook.subtitle_layout && preset.uppercase ? "uppercase" : "none";
  text.style.textShadow = !hook.subtitle_layout && preset.shadow
    ? `${preset.shadow * scale}px ${preset.shadow * scale}px 0 ${preset.shadow_color || "#000000"}` : "none";
  text.style.fontSize = layout.font_size * scale + "px"; text.style.fontWeight = layout.bold ? "700" : "400";
  text.style.color = layout.text_color;
  text.style.webkitTextStroke = `${layout.outline_width * scale}px ${layout.outline_color}`;
  const rgb = layout.background_color.match(/[0-9a-f]{2}/gi).map(value => parseInt(value, 16));
  text.style.backgroundColor = `rgba(${rgb.join(",")},${layout.background_opacity})`;
  text.style.paintOrder = "stroke fill";
  Object.assign(overlay.style, { fontFamily: "Arial, sans-serif", fontSize: 60 * scale + "px",
    webkitTextStroke: `${5 * scale}px #000000`, left: "8%", right: "8%",
    top: effect.text_position === "top" ? "12%" : effect.text_position === "middle" ? "50%" : "auto",
    bottom: effect.text_position === "bottom" ? "12%" : "auto",
    transform: effect.text_position === "middle" ? "translateY(-50%)" : "none", opacity: 1 });
  fitEditorPreviewText(text, canvas.clientHeight * (1 - 2 * layout.margin_y) - 2 * layout.outline_width * scale);
  fitEditorPreviewText(overlay, canvas.clientHeight * 0.76 - 10 * scale);
  captions.style.opacity = 1;
  applyCreativePreview(hook, effect, layout, canvas, scale);
  document.getElementById("editor-preview-note").textContent = currentPreviewMode === "player"
    ? "Source playback shows the original video. Switch to canvas for an approximate edit preview, or render a draft to verify the output."
    : local
    ? "Local canvas approximates crop, layout, zoom, color, text, volume and fades. Audio above 1×, ambient blur, overlapping captions and final font rendering need a rendered draft."
    : "Linked video uses requested source times and may seek to a nearby keyframe. Caption and overlay layout is illustrative. Render a draft to verify timing, crop, audio and effects.";
}
