// Security & Auth Token Integration

const _bootstrapToken = window.__PIVOCUT_TOKEN__ || window.__HOOKY_TOKEN__ || "";
const _injectedToken =
  !_bootstrapToken.includes("PLACEHOLDER") &&
  _bootstrapToken.length > 10
    ? _bootstrapToken
    : null;
const _urlParams = new URLSearchParams(window.location.search);
const _queryToken = _urlParams.get("token");

if (_injectedToken) {
  window.__PIVOCUT_TOKEN__ = _injectedToken;
  try {
    sessionStorage.setItem("pivocut_token", _injectedToken);
  } catch (e) {
    /* Storage and URL cleanup are optional; retain the in-memory session. */
  }
  if (_queryToken) {
    const cleanUrl = window.location.pathname + (window.location.hash || "");
    try {
      window.history.replaceState({}, document.title, cleanUrl);
    } catch (e) {
      /* Storage and URL cleanup are optional; retain the in-memory session. */
    }
  }
} else if (_queryToken) {
  window.__PIVOCUT_TOKEN__ = _queryToken;
  try {
    sessionStorage.setItem("pivocut_token", _queryToken);
  } catch (e) {
    /* Storage and URL cleanup are optional; retain the in-memory session. */
  }
} else {
  try {
    const _saved = sessionStorage.getItem("pivocut_token") || sessionStorage.getItem("hooky_token");
    if (_saved) {
      window.__PIVOCUT_TOKEN__ = _saved;
    }
  } catch (e) {
    /* Storage and URL cleanup are optional; retain the in-memory session. */
  }
}

window.__HOOKY_TOKEN__ = window.__PIVOCUT_TOKEN__;

// Intercept fetch to automatically include X-Pivocut-Token header on all API calls
const _nativeFetch = window.fetch;
window.fetch = function (input, init) {
  init = init || {};
  init.credentials = init.credentials || "same-origin";
  init.headers = init.headers || {};
  const token = window.__PIVOCUT_TOKEN__;
  const target = new URL(
    typeof input === "string" ? input : input.url || input,
    window.location.href,
  );
  if (
    target.origin === window.location.origin &&
    target.pathname.startsWith("/api/") &&
    token &&
    !token.includes("PLACEHOLDER")
  ) {
    if (init.headers instanceof Headers) {
      init.headers.set("X-Pivocut-Token", token);
    } else if (Array.isArray(init.headers)) {
      init.headers.push(["X-Pivocut-Token", token]);
    } else {
      init.headers["X-Pivocut-Token"] = token;
    }
  }
  return _nativeFetch(input, init);
};

// State management (starts clean with no preloaded video or fake hooks)
let CURRENT_HOOKS = [];
let currentSourceVideoTitle = "";
let currentSourceDuration = Infinity;
let currentAnalysisTopic = "", analysisNotice = "";
let selectedHookId = null;
let activeFramingMode = "auto";
let activeSubtitleMode = "auto";
let autoDetectedFraming = "fit";
let autoDetectedStyle = "gold";
let currentPreviewMode = "canvas";
let cachedChannels = [];
let savedChannels = "[]";
let channelsLoaded = false;
let channelsSaving = false;
let cachedEnvConfig = { raw: "", values: {} };
let isPlaying = false;
let clipCues = [];
let captionExporting = false;
let envFormBaseline = {};
let envDraftOperations = [],
  envEditorDirty = false;

const TERMINAL_JOBS = new Set([
  "completed",
  "failed",
  "cancelled",
  "interrupted",
]);
let jobs = [],
  activeJobId = null,
  selectedAnalysisId = null,
  sourceForHooks = "",
  activeTab = "studio";
let jobStarting = false,
  recoveryChecking = false,
  sourceUploading = false,
  jobLoopRunning = false,
  jobsLoading = false,
  jobsFailed = false,
  cancelPending = false;
let pageLeaving = false,
  pollController = null;
const jobLogOffsets = new Map();
let envLoaded = false,
  envLoading = false,
  envSaving = false,
  envDirty = false,
  envTab = "form",
  envSwitching = false;
let outputsLoading = false,
  doctorReady = false,
  onboardingDismissed = false;
let outputPlayerTrigger = null;
let outputReviewFiles = [];
let outputReviewCurrent = null;
const ENV_FIELDS = {
  GEMINI_API_KEY: "env-gemini-key",
  GEMINI_MODEL: "env-gemini-model",
  SUB_STYLE: "env-sub-style",
  GEMINI_MODEL_FALLBACKS: "env-gemini-fallbacks",
  AUTO_CLIP_DENSITY_MINUTES: "env-density-minutes",
  FFMPEG_THREADS: "env-ffmpeg-threads",
};
async function apiJson(url, init = {}) {
  const response = await fetch(url, {
    ...init,
    signal: init.signal || AbortSignal.timeout(15000),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(
      typeof data.detail === "string"
        ? data.detail
        : "Request failed (HTTP " + response.status + ")",
    );
    error.status = response.status;
    throw error;
  }
  return data;
}
function persistStudio() {
  const source = document.getElementById("source-url").value.trim();
  let sourceSafe = source;
  try {
    if (/^local:[0-9a-f]{32}$/.test(source)) sourceSafe = source;
    else {
    const url = new URL(source);
    if (
      url.username ||
      url.password ||
      [...url.searchParams.keys()].some(
        (key) => !["v", "t", "start"].includes(key),
      )
    )
      sourceSafe = "";
    }
  } catch {
    sourceSafe = "";
  }
  const edits = CURRENT_HOOKS.length ? CURRENT_HOOKS.slice(0, 100).map((hook) => ({
    id: hook.id,
    title: hook.title,
    ...hookEditorFields(hook),
    ...(hook.editor_drafts ? { editor_drafts: hook.editor_drafts } : {}),
    start: hook.start,
    end: hook.end,
    crop_x: hook.crop_x ?? 0.5,
    crop_y: hook.crop_y ?? 0.5,
    export_selected: Boolean(hook.export_selected),
    caption_edits: hook.caption_edits || [],
    ...(hook.caption_track ? { caption_track: hook.caption_track } : {}),
  })) : (selectedAnalysisId || currentProject ? window._restoredTiming || [] : []);
  if (CURRENT_HOOKS.length) window._restoredTiming = edits;
  updateProjectControls();
  try {
    localStorage.setItem(
      "hooky_studio_v1",
      JSON.stringify({
        source: sourceSafe,
        cropX: Number(document.getElementById("crop-x").value) / 100,
        cropY: Number(document.getElementById("crop-y").value) / 100,
        topic: document.getElementById("clip-topic").value,
        project: currentProject,
        projectName: document.getElementById("project-name").value,
        selectedAnalysisId,
        edits,
        selected: selectedHookId,
        framing: activeFramingMode,
        subtitle: activeSubtitleMode,
        activeJobId,
        activeTab,
        onboardingDismissed,
      }),
    );
    return true;
  } catch {
    /* Storage and URL cleanup are optional; retain the in-memory session. */
    return false;
  }
}
function restoreStudio() {
  try {
    const saved = JSON.parse(localStorage.getItem("hooky_studio_v1") || "null");
    if (!saved) return;
    document.getElementById("source-url").value =
      typeof saved.source === "string" ? saved.source : "";
    if (Number.isFinite(saved.cropX)) document.getElementById("crop-x").value = saved.cropX * 100;
    if (Number.isFinite(saved.cropY)) document.getElementById("crop-y").value = saved.cropY * 100;
    document.getElementById("clip-topic").value = typeof saved.topic === "string" ? saved.topic.slice(0, 500) : "";
    if (saved.project && /^[0-9a-f]{32}$/.test(saved.project.id) && Number.isInteger(saved.project.revision))
      currentProject = { id: saved.project.id, revision: saved.project.revision, name: String(saved.project.name || "").slice(0, 100) };
    document.getElementById("project-name").value = typeof saved.projectName === "string" ? saved.projectName.slice(0, 100) : "";
    selectedAnalysisId = saved.selectedAnalysisId || null;
    selectedHookId = saved.selected;
    activeJobId = saved.activeJobId || null;
    activeTab = saved.activeTab || "studio";
    onboardingDismissed = Boolean(saved.onboardingDismissed);
    window._restoredTiming = Array.isArray(saved.edits)
      ? saved.edits.slice(0, 100)
      : [];
    activeFramingMode = ["auto", "fit", "center"].includes(saved.framing)
      ? saved.framing
      : "auto";
    activeSubtitleMode = ["auto", ...Object.keys(SUBTITLE_PRESETS)].includes(saved.subtitle)
      ? saved.subtitle
      : "auto";
  } catch {
    /* Storage and URL cleanup are optional; retain the in-memory session. */
  }
}
function updateOnboarding() {
  const hasKey = Boolean(cachedEnvConfig.values?.GEMINI_API_KEY);
  const exported =
    Number(document.getElementById("gallery-count").textContent) > 0;
  document.getElementById("first-run").hidden = onboardingDismissed || exported;
  document.getElementById("setup-health").hidden = doctorReady;
  document.getElementById("setup-key").hidden = !doctorReady || hasKey;
  document.getElementById("setup-analysis").hidden =
    !doctorReady || !hasKey || CURRENT_HOOKS.length > 0;
  document.getElementById("setup-export").hidden = !CURRENT_HOOKS.length;
  document.getElementById("setup-health").textContent = doctorReady
    ? "System health checked"
    : "Check system health";
  document.getElementById("setup-key").textContent = cachedEnvConfig.values
    ?.GEMINI_API_KEY
    ? "API key configured"
    : "Configure API key";
  document.getElementById("setup-analysis").textContent = CURRENT_HOOKS.length
    ? "Choose a moment to export"
    : "Analyze your first source";
}
function dismissOnboarding() {
  onboardingDismissed = true;
  updateOnboarding();
  persistStudio();
}

document.addEventListener("DOMContentLoaded", () => {
  lucide.createIcons();
  new MutationObserver(renderJobHistory).observe(document.querySelector(".jobs-history"), {
    attributeFilter: ["open"],
  });
  document.querySelectorAll("label").forEach((label) => {
    const input = label.parentElement.querySelector("input,select,textarea");
    if (!label.htmlFor && input?.id) label.htmlFor = input.id;
  });
  document.getElementById("source-url").addEventListener("keydown", (event) => {
    if (event.key === "Enter") triggerAnalyze();
  });
  document
    .getElementById("new-channel-input")
    .addEventListener("keydown", (event) => {
      if (event.key === "Enter") addNewChannel();
    });
  document.querySelectorAll("button").forEach((button) => {
    if (!button.textContent.trim() && !button.getAttribute("aria-label"))
      button.setAttribute(
        "aria-label",
        button
          .querySelector("[data-lucide]")
          ?.getAttribute("data-lucide")
          ?.replaceAll("-", " ") || "Studio action",
      );
  });
  restoreStudio();
  initializeEditor();
  document.getElementById("source-url").addEventListener("input", () => {
    persistStudio();
    updateJobControls();
  });
  document.getElementById("clip-topic").addEventListener("input", persistStudio);
  document.getElementById("local-video-file").addEventListener("change", uploadLocalVideo);
  for (const axis of ["x", "y"]) {
    document.getElementById(`crop-${axis}`).addEventListener("input", (event) => {
      const hook = selectedHook();
      if (hook) {
        recordEditorChange(hook, `crop-${axis}`);
        hook[`crop_${axis}`] = Number(event.target.value) / 100;
      }
      applyVisualFramingState();
      editorChanged();
    });
  }
  document.getElementById("clip-topic").addEventListener("keydown", (event) => {
    if (event.key === "Enter") triggerAnalyze();
  });
  document
    .querySelectorAll(
      "#env-form-view input, #env-form-view select, #env-raw-textarea",
    )
    .forEach((field) =>
      field.addEventListener("input", () => {
        envDirty = true;
        envEditorDirty = true;
        setEnvStatus(
          "Unsaved settings. Save configuration to apply them to future jobs.",
          "unsaved",
        );
      }),
    );
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.getElementById("cover-studio").open) closeActivePlayer();
    if (
      (event.ctrlKey || event.metaKey) &&
      event.key === "Enter" &&
      event.target.id === "env-raw-textarea"
    ) {
      event.preventDefault();
      saveEnvForm();
    }
  });
  switchTab(activeTab);
  setFramingMode(activeFramingMode);
  setSubtitleMode(activeSubtitleMode, false);
  switchPreviewMode("canvas");
  renderHooksList();
  updateSelectedHookDetails();
  loadDoctorReport();
  loadChannels();
  loadOutputs();
  loadEnvConfig();
  loadProjects(true).finally(loadJobs);
  updateOnboarding();
});

function switchTab(tabId) {
  if (activeTab === "studio" && tabId !== "studio") {
    pausePreview(currentPreviewMode);
    document.querySelector("#draft-preview video").pause();
  }
  activeTab = ["studio", "radar", "gallery", "settings", "doctor"].includes(
    tabId,
  )
    ? tabId
    : "studio";
  tabId = activeTab;
  if (document.readyState !== "loading") persistStudio();
  const names = {
    studio: "Clip studio",
    radar: "Channel radar",
    gallery: "Your clips",
    settings: "Settings",
    doctor: "System health",
  };
  document.getElementById("workspace-label").textContent =
    names[tabId] || "Clip studio";
  ["studio", "radar", "gallery", "settings", "doctor"].forEach((t) => {
    document
      .getElementById(`view-${t}`)
      .classList.toggle("hidden", t !== tabId);
    const btn = document.getElementById(`tab-${t}`);
    if (btn) {
      if (t === tabId) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
      btn.className = "tab-btn";
    }
  });
  lucide.createIcons();
  scheduleCaptionPreview();
}

function selectMode(prefix, mode) {
  for (const button of document.querySelectorAll(`button[id^="${prefix}-mode-"]`)) {
    const active = button.id === `${prefix}-mode-${mode}`;
    button.setAttribute("aria-pressed", String(active));
    button.className = active
      ? "px-2.5 py-0.5 bg-[var(--pivocut-raised)] text-white font-medium rounded transition-all"
      : "px-2.5 py-0.5 text-slate-400 hover:text-white rounded transition-all";
  }
}

function setFramingMode(mode) {
  activeFramingMode = mode;
  selectMode("frame", mode);
  applyVisualFramingState();
  invalidateDraftPreview();
  if (document.readyState !== "loading") persistStudio();
}

function setSubtitleMode(style, record = true) {
  const hook = selectedHook();
  if (record && hook) {
    if (studioBusy() || sourceChanged()) return;
    if (hook.style !== style) recordEditorChange(hook);
    hook.style = style;
    invalidateDraftPreview();
  }
  activeSubtitleMode = style;
  selectMode("sub", style);
  prepareSubtitles();
  if (record) syncEditor();
  if (document.readyState !== "loading") persistStudio();
}

function applyVisualFramingState() {
  const effectiveMode =
    activeFramingMode === "auto" ? autoDetectedFraming : activeFramingMode;
  const cropBox = document.getElementById("crop-box");
  const tag = document.getElementById("preview-mode-tag");
  let center = 50;

  if (effectiveMode === "fit") {
    cropBox.style.width = "40%";
    cropBox.style.left = "30%";
    cropBox.style.height = "100%";
    cropBox.style.top = "0";
    cropBox.style.bottom = "auto";
    tag.innerText = "Canvas fit (ambient blur)";
  } else {
    const x = Number(document.getElementById("crop-x").value) / 100, y = Number(document.getElementById("crop-y").value) / 100;
    const aspect = (Number(document.getElementById("crop-x").dataset.width) || 16) / (Number(document.getElementById("crop-y").dataset.height) || 9);
    const sourceWidth = aspect >= 16 / 9 ? 100 : aspect / (16 / 9) * 100;
    const sourceHeight = aspect >= 16 / 9 ? 16 / 9 / aspect * 100 : 100;
    const cropWidth = aspect > 9 / 16 ? 9 / 16 / aspect * 100 : 100;
    const cropHeight = aspect < 9 / 16 ? aspect / (9 / 16) * 100 : 100;
    const width = sourceWidth * cropWidth / 100;
    const height = sourceHeight * cropHeight / 100;
    cropBox.style.width = `${width}%`;
    cropBox.style.height = `${height}%`;
    cropBox.style.bottom = "auto";
    const left = (100 - sourceWidth) / 2 + (sourceWidth - width) * x;
    center = left + width / 2;
    cropBox.style.left = `${left}%`;
    cropBox.style.top = `${(100 - sourceHeight) / 2 + (sourceHeight - height) * y}%`;
    tag.innerText = `Crop · ${Math.round(x * 100)}% / ${Math.round(y * 100)}%`;
  }
  cropBox.parentElement.style.setProperty("--crop-center", `${center}%`);
}

function pausePreview(mode) {
  stopCompositionPreview();
  isPlaying = false;
  const player = mode === "player";
  document.getElementById(player ? "local-source-preview" : "local-source-canvas").pause();
  const frame = document.getElementById(player ? "youtube-embed-frame" : "canvas-video-frame");
  if (frame.hasAttribute("src")) frame.contentWindow?.postMessage(
    JSON.stringify({ event: "command", func: "pauseVideo", args: [] }),
    "https://www.youtube-nocookie.com",
  );
}

function switchPreviewMode(mode) {
  if (mode !== currentPreviewMode) { stopCompositionPreview(true); pausePreview(currentPreviewMode); }
  currentPreviewMode = mode;
  scheduleCaptionPreview();
  const isPlayer = mode === "player";
  const localCanvas = document.getElementById("local-source-canvas");
  localCanvas.classList.toggle("hidden", isPlayer || !localCanvas.src);
  document.getElementById("preview-play-btn").hidden = isPlayer;
  document
    .getElementById("preview-tab-player")
    .setAttribute("aria-pressed", String(isPlayer));
  document
    .getElementById("preview-tab-canvas")
    .setAttribute("aria-pressed", String(!isPlayer));
  document
    .getElementById("preview-player-container")
    .classList.toggle("hidden", !isPlayer);
  document
    .getElementById("preview-canvas-container")
    .classList.toggle("hidden", isPlayer);
  updateTimelineClock();

  const tabPlayer = document.getElementById("preview-tab-player");
  const tabCanvas = document.getElementById("preview-tab-canvas");

  if (isPlayer) {
    tabPlayer.className =
      "px-3 py-1 bg-[var(--pivocut-raised)] text-white font-medium rounded border border-white/10 transition-all";
    tabCanvas.className =
      "px-3 py-1 text-slate-400 hover:text-white rounded transition-all";
  } else {
    tabCanvas.className =
      "px-3 py-1 bg-[var(--pivocut-raised)] text-white font-medium rounded border border-white/10 transition-all";
    tabPlayer.className =
      "px-3 py-1 text-slate-400 hover:text-white rounded transition-all";
  }
}

function extractYouTubeId(url) {
  if (!url) return null;
  const m = url.match(
    /(?:youtu\.be\/|youtube\.com\/(?:watch\?v=|embed\/|v\/|shorts\/))([\w-]{11})/i,
  );
  return m ? m[1] : null;
}

function selectedHook() {
  return CURRENT_HOOKS.find((hook) => String(hook.id) === String(selectedHookId));
}

function selectHook(hookId) {
  const index = CURRENT_HOOKS.findIndex((hook) => String(hook.id) === String(hookId));
  if (index < 0 || projectLoading) return;
  const list = document.getElementById("hooks-container");
  list.querySelector('.hook-select[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
  list.children[index].querySelector(".hook-select").setAttribute("aria-pressed", "true");
  selectedHookId = String(hookId);
  endEditorChange();
  persistStudio();
  updateSelectedHookDetails();
}

function updateSelectedHookDetails() {
  const hook = selectedHook();
  const changedHook = activateEditorHook(hook);
  const iframe = document.getElementById("youtube-embed-frame");
  const placeholder = document.getElementById("player-placeholder");
  const timeBadge = document.getElementById("transcript-time-badge");
  document.getElementById("timing-error").textContent = "";
  if (hook) {
    setSubtitleMode(hook.style || activeSubtitleMode, false);
    document.getElementById("crop-x").value = (hook.crop_x ?? 0.5) * 100;
    document.getElementById("crop-y").value = (hook.crop_y ?? 0.5) * 100;
    applyVisualFramingState();
  }

  const localMatch = sourceForHooks.match(/^local:([0-9a-f]{32})$/);
  const videoId = extractYouTubeId(sourceForHooks);
  const embedUrl = videoId
    ? "https://www.youtube-nocookie.com/embed/" +
      videoId +
      "?enablejsapi=1" +
      (hook ? "&start=" + Math.floor(hook.start) : "")
    : "";
  for (const player of [
    iframe,
    document.getElementById("canvas-video-frame"),
  ]) {
    if (embedUrl && !localMatch) {
      if (player.dataset.videoId !== videoId) { player.src = embedUrl; player.dataset.videoId = videoId; }
    } else { player.removeAttribute("src"); delete player.dataset.videoId; }
    player.classList.toggle("hidden", !embedUrl);
  }
  for (const id of ["local-source-preview", "local-source-canvas"]) {
    const video = document.getElementById(id);
    if (localMatch) {
      const path = `/api/sources/${localMatch[1]}/video`;
      if (video.getAttribute("src") !== path) video.src = path;
      if (changedHook) video.currentTime = previewSourceTime;
    } else if (video.hasAttribute("src")) {
      video.pause();
      video.removeAttribute("src");
      video.load();
    }
    video.classList.toggle("hidden", !localMatch || (id === "local-source-canvas" && currentPreviewMode !== "canvas"));
  }
  placeholder.classList.toggle("hidden", Boolean(embedUrl || localMatch));
  placeholder.querySelector("p").textContent = hook
    ? "Source playback is unavailable here. Preview captions in the 9:16 canvas, then export to watch your clip."
    : "Enter a source URL, then detect hooks or run the pipeline.";
  document.getElementById("timing-start").value = hook?.start ?? "";
  document.getElementById("timing-end").value = hook?.end ?? "";
  for (const id of ["timing-start", "timing-end"]) {
    const field = document.getElementById(id);
    if (Number.isFinite(currentSourceDuration)) field.max = currentSourceDuration; else field.removeAttribute("max");
  }
  timeBadge.textContent = hook ? hookTimingLabel(hook) : "--:-- - --:--";
  prepareSubtitles();
  renderCaptionEditor();
  syncEditor();
  if (changedHook && hook) seekEditor(hook.start);
}

function editedCaptionCues(hook) {
  if (hook?.caption_track) return hook.caption_track.cues;
  const edits = new Map(hook?.caption_edits?.map(cue => [`${cue.start}:${cue.end}`, cue.text]));
  return (hook?.cues || []).map(cue => {
    const text = edits.get(`${cue.start}:${cue.end}`) ?? cue.text, edited = { ...cue, text };
    if (text !== cue.text) delete edited.words;
    return edited;
  });
}
function captionValidationError(hook) {
  const cues = editedCaptionCues(hook);
  if (cues.some(cue => typeof cue.text !== "string" || !cue.text.trim() || cue.text.length > 1000 || cue.text.includes("\0")))
    return "Enter caption text of 1 to 1000 characters before exporting, or reset the captions.";
  if (cues.some(cue => !validCaptionCue(cue, currentSourceDuration)))
    return "Each caption needs a valid start and end within the source video. End must be after start.";
  if (cues.some(cue => !validCaptionWords(cue))) return "Fill each word boundary in order within its caption, or remove the incomplete word timings.";
  if (cues.length > 200 || new Set(cues.map(cue => `${cue.start}:${cue.end}`)).size !== cues.length)
    return "Use at most 200 captions with distinct start and end times.";
  return "";
}
function invalidCaptions(hook) { return Boolean(captionValidationError(hook)); }

function updateCaptionControls() {
  const hook = selectedHook(), locked = studioBusy() || sourceChanged();
  const cues = editedCaptionCues(hook), invalid = invalidCaptions(hook);
  document.getElementById("caption-reset").disabled = locked || !(hook?.caption_edits?.length || hook?.caption_track);
  const cuts = hook?.effects?.segments?.length ? hook.effects.segments : [hook];
  const hasCaptions = cuts.some(cut => cut && !cut.source && cues.some(cue => cue.start < cut.end && cue.end > cut.start));
  document.getElementById("caption-download").disabled = locked || captionExporting || !hasCaptions || invalid;
  document.getElementById("draft-render-btn").disabled = locked || !hook || invalid || Boolean(editorValidationError(hook));
  document.getElementById("caption-undo").disabled = locked || !hook || !historyFor(hook).undo.length;
  for (const [id, delta] of [["caption-earlier", -0.1], ["caption-later", 0.1]])
    document.getElementById(id).disabled = locked || invalid || !shiftCaptionCues(cues, delta, currentSourceDuration);
  document.querySelectorAll(".caption-phrase").forEach(row => updateCaptionActions(Number(row.dataset.index)));
  return locked;
}
function updateCaptionActions(index) {
  const hook = selectedHook(), cues = editedCaptionCues(hook), field = document.getElementById(`caption-${index}`);
  const locked = studioBusy() || sourceChanged() || invalidCaptions(hook);
  const split = document.getElementById(`caption-split-${index}`), merge = document.getElementById(`caption-merge-${index}`);
  if (split) split.disabled = locked || cues.length >= 200 || !field || field.dataset.composing === "true" ||
    field.selectionStart !== field.selectionEnd || !splitCaptionCue(cues[index], field.selectionStart);
  if (merge) merge.disabled = locked || Boolean(document.getElementById("caption-search").value.trim()) ||
    !mergeCaptionCues(cues[index], cues[index + 1]);
}

function renderCaptionEditor() {
  const hook = selectedHook(),
    box = document.getElementById("dialogue-lines-box"),
    status = document.getElementById("caption-edit-status"),
    search = document.getElementById("caption-search"),
    locked = updateCaptionControls();
  search.disabled = !hook?.cues?.length;
  if (search.disabled) {
    box.innerHTML = hook?.dialogue?.map((line) => `<p>${escapeHtml(line.time)} · ${escapeHtml(line.text)}</p>`).join("") || "Select a moment to edit its captions.";
    status.textContent = hook ? "Analyze this source again to enable caption editing." : "";
    return;
  }
  const query = search.value.trim().toLowerCase(),
    cues = editedCaptionCues(hook),
    visible = cues.map((cue, index) => ({ ...cue, index })).filter(({ text }) => text.toLowerCase().includes(query));
  box.innerHTML = visible.map(({ start, end, text, index }) => `
    <div class="caption-phrase" data-index="${index}">
      <label for="caption-${index}">Caption ${index + 1} at ${Number.isFinite(start) ? start.toFixed(3) : "unset"}s</label>
      <textarea id="caption-${index}" rows="2" maxlength="1000" ${locked ? "disabled" : ""} aria-invalid="${!text.trim()}" aria-describedby="caption-edit-status caption-timing-help" oninput="editCaption(${index}, this)" onselect="updateCaptionActions(${index})" onkeyup="updateCaptionActions(${index})" onclick="updateCaptionActions(${index})" onfocus="updateCaptionActions(${index})" oncompositionstart="this.dataset.composing='true';updateCaptionActions(${index})" oncompositionend="delete this.dataset.composing;updateCaptionActions(${index})">${escapeHtml(text)}</textarea>
      <div class="caption-timing">
        <label for="caption-start-${index}">Start (seconds)<input id="caption-start-${index}" type="number" min="0" step="0.001" value="${Number.isFinite(start) ? start : ""}" ${locked ? "disabled" : ""} aria-invalid="${!validCaptionCue(cues[index], currentSourceDuration)}" aria-describedby="caption-edit-status caption-timing-help" oninput="editCaptionTiming(${index}, 'start', this)" /></label>
        <label for="caption-end-${index}">End (seconds)<input id="caption-end-${index}" type="number" min="0" step="0.001" value="${Number.isFinite(end) ? end : ""}" ${locked ? "disabled" : ""} aria-invalid="${!validCaptionCue(cues[index], currentSourceDuration)}" aria-describedby="caption-edit-status caption-timing-help" oninput="editCaptionTiming(${index}, 'end', this)" /></label>
      </div>
      <div class="caption-actions">
        <button id="caption-split-${index}" type="button" onclick="applyCaptionTool('split', ${index})" aria-label="Split caption ${index + 1} at cursor" disabled>Split at cursor</button>
        <button id="caption-merge-${index}" type="button" onclick="applyCaptionTool('merge', ${index})" aria-label="Merge caption ${index + 1} with next" title="Clear search to merge adjacent captions" disabled>Merge with next</button>
      </div>
      ${captionWordEditor(cues[index], index, locked)}
    </div>`).join("") || "No captions match your search. Clear the search to show this clip's captions.";
  updateCaptionControls();
  status.textContent = captionValidationError(hook) ||
    `${visible.length} of ${cues.length} captions shown. ${hook.caption_edits?.length || hook.caption_track ? "Edits restored." : ""}`;
}
function editCaption(index, field) {
  const hook = selectedHook(), cue = editedCaptionCues(hook)[index];
  if (!cue || field.disabled) return;
  recordEditorChange(hook, `caption-text-${index}`);
  if (hook.caption_track) { hook.caption_track.cues[index] = { ...cue, text: field.value }; delete hook.caption_track.cues[index].words; }
  else {
    const original = hook.cues[index];
    hook.caption_edits = (hook.caption_edits || []).filter(edit => edit.start !== original.start || edit.end !== original.end);
    if (field.value !== original.text) hook.caption_edits.push({ start: original.start, end: original.end, text: field.value });
  }
  field.setAttribute("aria-invalid", String(!field.value.trim()));
  const updated = editedCaptionCues(hook)[index];
  if (cue.words || updated.words)
    field.closest(".caption-phrase").querySelector(".caption-word-editor").outerHTML = captionWordEditor(updated, index, false);
  const saved = persistStudio(), invalid = invalidCaptions(hook);
  document.getElementById("caption-edit-status").textContent = invalid
    ? captionValidationError(hook)
    : saved ? "Caption changes saved in this browser. Export uses these edits." : "Caption changes kept for this session. Browser storage is unavailable.";
  updateCaptionControls();
  const alert = document.getElementById("studio-alert");
  if (!invalid && alert.textContent.startsWith("Correct caption text or timing")) alert.classList.add("hidden");
  prepareSubtitles();
  renderTimeline(); invalidateDraftPreview(); updateEditorControls();
}
function editCaptionTiming(index, edge, field) {
  const hook = selectedHook();
  if (!hook || field.disabled || !["start", "end"].includes(edge)) return;
  const cues = editedCaptionCues(hook).map(cue => ({ ...cue }));
  recordEditorChange(hook, `caption-${edge}-${index}`);
  cues[index][edge] = field.value === "" ? null : Number(field.value);
  if (cues[index].words)
    field.closest(".caption-phrase").querySelector(".caption-word-editor").outerHTML = captionWordEditor({}, index, false);
  delete cues[index].words;
  hook.caption_track = { source: hook.cues, cues };
  hook.caption_edits = [];
  const saved = persistStudio();
  prepareSubtitles();
  renderTimeline(); invalidateDraftPreview(); updateEditorControls();
  updateCaptionControls();
  for (const name of ["start", "end"])
    document.getElementById(`caption-${name}-${index}`).setAttribute("aria-invalid", String(!validCaptionCue(cues[index], currentSourceDuration)));
  document.getElementById("caption-edit-status").textContent = captionValidationError(hook) ||
    (saved ? "Caption timing saved in this browser." : "Caption timing kept for this session. Browser storage is unavailable.");
}
function applyCaptionTool(action, index) {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged() || invalidCaptions(hook)) return;
  const cues = editedCaptionCues(hook);
  let updated, message;
  if (action === "split") {
    const field = document.getElementById(`caption-${index}`);
    if (!field || field.dataset.composing === "true" || field.selectionStart !== field.selectionEnd || cues.length >= 200) return;
    const pair = splitCaptionCue(cues[index], field.selectionStart);
    if (!pair) return;
    updated = [...cues.slice(0, index), ...pair, ...cues.slice(index + 1)];
    message = pair.every(cue => cue.words?.length) ? "Caption split at the supplied word boundary." : "Caption split. Check the estimated timing.";
  } else if (action === "merge") {
    if (document.getElementById("caption-search").value.trim()) return;
    const merged = mergeCaptionCues(cues[index], cues[index + 1]);
    if (!merged) return;
    updated = [...cues.slice(0, index), merged, ...cues.slice(index + 2)];
    message = "Captions merged.";
  } else if (action === "earlier" || action === "later") {
    updated = shiftCaptionCues(cues, action === "earlier" ? -0.1 : 0.1, currentSourceDuration);
    message = `All captions moved 0.1 seconds ${action}.`;
  }
  if (!updated) return;
  recordEditorChange(hook);
  hook.caption_track = { source: hook.cues, cues: updated };
  hook.caption_edits = [];
  const saved = persistStudio();
  prepareSubtitles();
  renderCaptionEditor();
  renderTimeline(); invalidateDraftPreview(); updateEditorControls();
  document.getElementById("caption-edit-status").textContent = message +
    (saved ? " Saved in this browser." : " Kept for this session. Browser storage is unavailable.");
  (document.getElementById(`caption-${index ?? 0}`) || document.getElementById("caption-search")).focus();
}
function undoCaptionChange() {
  undoEditor();
  document.getElementById("caption-edit-status").textContent = "Caption change undone.";
  document.getElementById("caption-search").focus();
}
async function downloadCaptions() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged() || captionExporting || invalidCaptions(hook)) return;
  const payload = JSON.stringify({start: hook.start, end: hook.end, cues: hook.cues, effects: hookEditorFields(hook).effects, caption_edits: hook.caption_edits || [],
    ...(hook.caption_track ? { caption_track: hook.caption_track } : {})});
  const status = document.getElementById("caption-edit-status");
  captionExporting = true;
  updateCaptionControls();
  status.textContent = "Preparing SRT captions…";
  try {
    const response = await fetch("/api/captions/export", {method: "POST", headers: {"Content-Type": "application/json"}, body: payload, signal: AbortSignal.timeout(15000)});
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(typeof error.detail === "string" ? error.detail : "Could not prepare captions. Try again.");
    }
    const url = URL.createObjectURL(await response.blob()), link = document.createElement("a");
    link.href = url;
    link.download = "pivocut-captions.srt";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (selectedHook() === hook) status.textContent = "SRT download started. Timestamps start at the beginning of this clip.";
  } catch (error) {
    if (selectedHook() === hook) status.textContent = error.message || "Could not prepare captions. Your edits are kept.";
  } finally {
    captionExporting = false;
    updateCaptionControls();
  }
}

function resetCaptions() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook);
  hook.caption_edits = [];
  delete hook.caption_track;
  persistStudio();
  prepareSubtitles();
  renderCaptionEditor();
  renderTimeline(); invalidateDraftPreview(); updateEditorControls();
  document.getElementById("caption-edit-status").textContent = "Original captions restored.";
  const alert = document.getElementById("studio-alert");
  if (alert.textContent.startsWith("Correct caption text or timing")) alert.classList.add("hidden");
  document.getElementById("caption-search").focus();
}

function prepareSubtitles() {
  const hook = selectedHook(), preview = document.getElementById("canvas-subtitle-preview");
  clipCues = editedCaptionCues(hook).filter(cue => validCaptionCue(cue, currentSourceDuration) && cue.end > hook.start && cue.start < hook.end);
  const phrase = document.createElement("span");
  phrase.style.color = "inherit";
  phrase.style.backgroundColor = "inherit";
  preview.replaceChildren(phrase);
  renderSubtitles();
  applyEditorPreview();
}

function renderSubtitles() {
  const hook = selectedHook(), phrase = document.querySelector("#canvas-subtitle-preview > span");
  if (!phrase) return;
  const cue = clipCues.findLast(cue => cue.start <= previewSourceTime && cue.end > previewSourceTime);
  if (hook) renderCreativeCaption(phrase, cue, hook, previewSourceTime);
  else phrase.textContent = "Subtitle preview will appear here";
}

function hookTimingLabel(hook) {
  return `${hook.start_fmt ?? formatSecondsToMMSS(hook.start)} - ${hook.end_fmt ?? formatSecondsToMMSS(hook.end)} (${hook.duration ?? (hook.end - hook.start).toFixed(1) + "s"})`;
}

function renderHooksList() {
  const container = document.getElementById("hooks-container");
  if (!container) return;

  document.getElementById("hook-count").innerText =
    `${CURRENT_HOOKS.length} hooks detected`;
  const summary = document.getElementById("topic-results-summary");
  summary.hidden = !currentAnalysisTopic;
  summary.textContent = currentAnalysisTopic ? `Topic: ${currentAnalysisTopic}. ${CURRENT_HOOKS.length} matches. ${analysisNotice}` : "";

  if (CURRENT_HOOKS.length === 0) {
    updateJobControls();
    if (selectedAnalysisId && currentAnalysisTopic) {
      container.innerHTML = '<div class="brutal-card p-5"><p>No matching spoken moments found.</p><p>Try a broader topic or clear it to detect general hooks.</p></div>';
      return;
    }
    container.innerHTML = `
          <div class="studio-empty p-8 border border-white/[0.08] bg-[var(--pivocut-panel)] rounded-lg text-center space-y-3">
            <i data-lucide="video" class="w-8 h-8 text-slate-500 mx-auto"></i>
            <div>
              <p class="text-sm font-medium text-slate-300">The next good moment starts here.</p>
              <p class="text-xs text-slate-500 mt-1 font-mono">Paste a video link and choose “Detect hooks”. Your AI-selected moments will appear here.</p>
            </div>
          </div>
        `;
    lucide.createIcons();
    return;
  }

  container.innerHTML = CURRENT_HOOKS.map((h, idx) => {
    const isSelected = String(h.id) === String(selectedHookId);
    return `
            <div
              class="hook-card border border-white/[0.08] bg-[var(--pivocut-panel)] hover:border-white/20 transition-colors space-y-2.5 group"
          >
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                  <span class="min-w-5 h-5 grid place-items-center bg-[var(--pivocut-bg)] text-slate-400 font-mono text-[10px] rounded border border-white/10">${String(idx + 1).padStart(2, "0")}</span>
                <span class="text-[11px] font-mono px-2 py-0.5 bg-white/5 text-slate-300 border border-white/10 rounded">
                  ${escapeHtml(h.category || "AI-selected")}
                </span>
              </div>
              <div class="flex items-center gap-1 font-mono text-xs tabular">
                <span class="text-[var(--pivocut-accent)] font-medium">Suggested #${idx + 1}</span>
              </div>
            </div>

            <div>
              <h4 class="font-medium text-sm text-white group-hover:text-white transition-colors leading-snug">
                <button type="button" class="hook-select" data-hook-id="${escapeHtml(h.id)}" onclick="selectHook(this.dataset.hookId)" aria-pressed="${isSelected}">${escapeHtml(h.title)}</button>
              </h4>
              <p class="text-xs text-slate-400 mt-1 line-clamp-2 font-mono leading-relaxed">
                "${escapeHtml(h.hook_quote)}"
              </p>
              ${currentAnalysisTopic ? `<p class="topic-summary">${escapeHtml(h.reason || "")}</p>` : ""}
            </div>

            <div class="flex items-center justify-between pt-2 border-t border-white/[0.06] text-[11px] font-mono">
              <label class="batch-select-label"><input type="checkbox" data-batch-hook="${escapeHtml(h.id)}" ${h.export_selected ? "checked" : ""} onchange="setBatchSelection(this.dataset.batchHook, this.checked)" aria-label="Select ${escapeHtml(h.title)} for batch export" /> Select for export</label>
                <span class="hook-timing text-slate-400 tabular">${escapeHtml(hookTimingLabel(h))}</span>
              <button
                  data-export-hook="true" data-hook-id="${escapeHtml(h.id)}" onclick="renderSingleHookById(this.dataset.hookId)"
                class="px-2.5 py-1 bg-[var(--pivocut-raised)] hover:bg-white hover:text-black border border-white/10 text-white rounded transition-all"
              >
                Export reel →
              </button>
            </div>
          </div>
        `;
  }).join("");
  updateJobControls();
}

function scheduleCaptionPreview() {
  if (document.hidden || activeTab !== "studio") pausePreview(currentPreviewMode);
  renderSubtitles();
}
document.addEventListener("visibilitychange", scheduleCaptionPreview);
async function togglePreviewPlayback() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  if (compositionPreview?.hook === hook || hook.effects?.segments?.length) return toggleCompositionPreview();
  if (previewSourceTime < hook.start || previewSourceTime >= hook.end) seekEditor(hook.start);
  const local = document.getElementById(currentPreviewMode === "player" ? "local-source-preview" : "local-source-canvas");
  if (local.hasAttribute("src")) {
    if (!local.paused) local.pause();
    else {
      try {
        if (currentPreviewMode === "canvas") local.muted = false;
        await local.play();
      }
      catch { document.getElementById("editor-status").textContent = "Playback could not start. Check source access or render a draft."; }
    }
  } else {
    const frame = document.getElementById(currentPreviewMode === "player" ? "youtube-embed-frame" : "canvas-video-frame");
    if (frame.hasAttribute("src")) {
      isPlaying = !isPlaying;
      frame.contentWindow?.postMessage(JSON.stringify({ event: "command", func: isPlaying ? "playVideo" : "pauseVideo", args: [] }), "https://www.youtube-nocookie.com");
    }
  }
  updateTimelineClock();
}
function validTiming(start, end, duration = currentSourceDuration) {
  return (
    Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end > start && end <= duration
  );
}
function hookTiming(start, end) {
  return { start, end, start_fmt: formatSecondsToMMSS(start), end_fmt: formatSecondsToMMSS(end),
    duration: (end - start).toFixed(1) + "s" };
}
function setHookTiming(start, end, group = "") {
  const hook = selectedHook();
  const alert = document.getElementById("timing-error");
  if (!hook) {
    alert.textContent = "Select a moment before editing timing.";
    return false;
  }
  if (studioBusy() || sourceChanged()) return false;
  if (!validTiming(start, end)) {
    const invalidStart = !Number.isFinite(start) || start < 0;
    alert.textContent = invalidStart
      ? "Start must be finite and zero or later."
      : "End must follow start and stay within the source duration.";
    alert.dataset.field = invalidStart ? "timing-start" : "timing-end";
    return false;
  }
  alert.textContent = "";
  if (hook.start === start && hook.end === end) return true;
  recordEditorChange(hook, group);
  Object.assign(hook, hookTiming(start, end));
  invalidateDraftPreview();
  persistStudio();
  updateSelectedHookDetails();
  const card = document.querySelector('.hook-select[aria-pressed="true"]')?.closest(".hook-card");
  if (card) card.querySelector(".hook-timing").textContent = hookTimingLabel(hook);
  return true;
}
function applyTiming() {
  const startField = document.getElementById("timing-start"),
    endField = document.getElementById("timing-end");
  return setHookTiming(
    startField.value.trim() === "" ? NaN : Number(startField.value),
    endField.value.trim() === "" ? NaN : Number(endField.value),
  );
}
function nudgeTime(type, delta) {
  const hook = selectedHook();
  if (hook)
    setHookTiming(
      type === "start" ? Number(hook.start) + delta : Number(hook.start),
      type === "end" ? Number(hook.end) + delta : Number(hook.end),
    );
}

function formatSecondsToMMSS(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        char
      ],
  );
}
function appendConsoleLog(msg) {
  if (/\[[^\]]*error\]/i.test(msg)) {
    const alert = document.getElementById("studio-alert");
    alert.dataset.state = "error";
    alert.textContent = String(msg).replace(/^\[[^\]]*error\]\s*/i, "");
    alert.classList.remove("hidden");
  }
  const box = document.getElementById("live-engine-console");
  if (!box) return;
  const line = document.createElement("p");
  line.innerText = msg;
  box.appendChild(line);
  while (box.children.length > 200) box.firstElementChild.remove();
  box.scrollTop = box.scrollHeight;
}

function toggleTerminalLogs() {
  const consoleBox = document.getElementById("live-engine-console");
  const label = document.getElementById("terminal-toggle-label");
  consoleBox.classList.toggle("hidden");
  label.innerText = consoleBox.classList.contains("hidden")
    ? "Show console logs"
    : "Hide console logs";
}

// ==================== ENGINE API CALLS ====================

function studioBusy() {
  return jobStarting || recoveryChecking || sourceUploading || Boolean(activeJobId) || jobsLoading || jobsFailed || projectLoading;
}
function sourceChanged() {
  return sourceForHooks !== document.getElementById("source-url").value.trim();
}
function updateJobControls() {
  const busy = studioBusy(), changedSource = sourceChanged();
  document.getElementById("source-state").textContent =
    CURRENT_HOOKS.length && changedSource
      ? "Source changed. Detect hooks before exporting its moments."
      : "";
  document.getElementById("analyze-btn").disabled = busy;
  document.getElementById("execute-make-btn").disabled = busy;
  document.getElementById("top-render-btn").disabled =
    busy || !CURRENT_HOOKS.length || changedSource;
  updateBatchButton();
  document.getElementById("forget-local-source").hidden = !/^local:[0-9a-f]{32}$/.test(document.getElementById("source-url").value.trim());
  document.getElementById("forget-local-source").disabled = busy;
  document.getElementById("source-url").disabled =
    jobStarting || sourceUploading || Boolean(activeJobId) || projectLoading;
  document.getElementById("local-video-file").disabled = busy;
  document.getElementById("clip-topic").disabled = jobStarting || sourceUploading || Boolean(activeJobId) || projectLoading;
  document.querySelectorAll(".studio-overrides button, .hook-select, #timing-start, #timing-end, .timing-controls button, .timing-nudges button, .crop-position-controls input, .crop-position-controls button, #preview-play-btn").forEach((control) => { control.disabled = busy || changedSource; });
  updateProjectControls();
  document.querySelectorAll(".caption-phrase textarea, .caption-phrase input, .caption-word-editor button").forEach((field) => { field.disabled = busy || changedSource; });
  updateCaptionControls();
  updateEditorControls();
  document
    .querySelectorAll("[data-export-hook]")
    .forEach((button) => (button.disabled = busy || changedSource));
  document.getElementById("job-cancel-btn").hidden = !activeJobId;
  document.getElementById("job-cancel-btn").disabled = cancelPending;
}
function plannedJobClips(job) {
  return job.type === "batch" ? job.request?.clips : job.type === "make" ? job.result?.hooks : null;
}
function completedClipIndices(job, seen = new Set()) {
  if (Array.isArray(job.verified_completed_indices)) return new Set(job.verified_completed_indices);
  if (seen.has(job.id)) return new Set();
  seen.add(job.id);
  const planned = plannedJobClips(job) || [], outcomes = job.result?.clips;
  const completed = new Set();
  if (job.status === "completed" || !Array.isArray(outcomes)) {
    const count = job.status === "completed" ? planned.length : Math.min(planned.length, job.output_files?.length || 0);
    for (let i = 0; i < count; i++) completed.add(i);
  } else {
    for (const { index, status } of outcomes) {
      if (status === "completed" && Number.isInteger(index) && index >= 0 && index < planned.length) completed.add(index);
    }
  }
  for (const recovery of jobs) {
    if (recovery.request?.resume_of !== job.id) continue;
    for (const index of completedClipIndices(recovery, seen)) {
      const originalIndex = recovery.request.resume_indices?.[index];
      if (Number.isInteger(originalIndex) && originalIndex >= 0 && originalIndex < planned.length)
        completed.add(originalIndex);
    }
  }
  return completed;
}
function renderJobHistory() {
  if (!document.querySelector(".jobs-history").open) return;
  const container = document.getElementById("jobs-list");
  const focusedJob = container.contains(document.activeElement) ? document.activeElement.closest("li")?.dataset.jobId : null;
  container.replaceChildren();
  jobs.forEach((job) => {
    const row = document.createElement("li"),
      description = document.createElement("span"),
      title = document.createElement("strong"),
      detail = document.createElement("small"),
      status = document.createElement("span");
    row.dataset.jobId = job.id;
    const batchClips = plannedJobClips(job);
    const savedClips = batchClips ? completedClipIndices(job).size : job.output_files?.length || 0;
    title.textContent = job.title || job.url || job.target || job.type || "Job";
    detail.textContent = (job.type || "job") + " · " + job.id + (batchClips ? ` · ${savedClips} of ${batchClips.length} clips ${Array.isArray(job.verified_completed_indices) ? "verified" : "recorded"}` : "");
    description.append(title, detail);
    status.textContent =
      job.status +
      (!TERMINAL_JOBS.has(job.status)
        ? " · " + Math.round(Number(job.progress) || 0) + "%"
        : "");
    row.append(description, status);
    if (!TERMINAL_JOBS.has(job.status)) {
      const cancel = document.createElement("button");
      cancel.textContent = "Cancel";
      cancel.onclick = () => cancelJob(job.id);
      row.append(cancel);
    } else if (
      job.type === "analyze" &&
      job.status === "completed" &&
      job.result?.hooks
    ) {
      const restore = document.createElement("button");
      restore.textContent = "Open analysis";
      restore.disabled = Boolean(activeJobId);
      restore.onclick = () => {
        if (currentProject && !confirmProjectChange("Open this analysis?")) return;
        detachProject();
        hydrateAnalysis(job);
        switchTab("studio");
      };
      row.append(restore);
    } else if (batchClips?.length || ["failed", "cancelled", "interrupted"].includes(job.status)) {
      const retry = document.createElement("button");
      retry.textContent = batchClips?.length ? savedClips === batchClips.length ? "Check saved clips" : "Resume unfinished clips" : "Retry job";
      retry.disabled = Boolean(activeJobId) || jobStarting || recoveryChecking;
      retry.onclick = () => retryJob(job);
      row.append(retry);
    }
    container.append(row);
  });
  if (focusedJob) container.querySelector(`[data-job-id="${CSS.escape(focusedJob)}"] button`)?.focus();
  if (!jobs.length) {
    const row = document.createElement("li");
    row.textContent = "No jobs yet. Detect hooks from a source video.";
    container.append(row);
  }
}
function rememberJob(job) {
  const index = jobs.findIndex((existing) => existing.id === job.id);
  if (index < 0) jobs.unshift(job);
  else {
    job = { ...jobs[index], ...job };
    jobs[index] = job;
  }
  const active = [], terminal = [];
  for (const entry of jobs) {
    if (!TERMINAL_JOBS.has(entry.status)) active.push(entry);
    else if (terminal.length < 100) terminal.push(entry);
  }
  jobs = active.concat(terminal);
  renderJobHistory();
  return job;
}
function showJob(job) {
  job = rememberJob(job);
  document.getElementById("pipeline-stepper").classList.remove("hidden");
  document.getElementById("pipeline-stepper").dataset.state = job.status;
  document.getElementById("active-task-id").textContent = job.id;
  document.getElementById("stepper-status-text").textContent =
    job.status + ": " + (job.step || job.type || "Working");
  const batch = job.result?.batch;
  if (batch) document.getElementById("stepper-status-text").textContent +=
    ` · ${batch.processed}/${batch.total} processed · ${batch.saved} saved · current clip ${batch.clip_progress}%`;
  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
  document.getElementById("stepper-percent").textContent = progress + "%";
  document.getElementById("stepper-progress-fill").style.width = progress + "%";
  const logs = Array.isArray(job.logs) ? job.logs : [],
    offset = Number(job.log_offset) || 0,
    seen = jobLogOffsets.get(job.id) || 0;
  logs.slice(Math.max(0, seen - offset)).forEach(appendConsoleLog);
  jobLogOffsets.set(job.id, offset + logs.length);
  while (jobLogOffsets.size > 100)
    jobLogOffsets.delete(jobLogOffsets.keys().next().value);
  if (
    (job.result?.hooks?.length || (job.type === "analyze" && job.status === "completed" && Array.isArray(job.result?.hooks))) &&
    (selectedAnalysisId !== job.id || !CURRENT_HOOKS.length)
  )
    hydrateAnalysis(job);
  return job;
}
function hydrateAnalysis(job, restoreEdits = false) {
  const source = job.url || job.target || job.result?.url || "";
  if (!source) return;
  sourceForHooks = source;
  document.getElementById("source-url").value = source;
  selectedAnalysisId = job.id;
  CURRENT_HOOKS = Array.isArray(job.result?.hooks)
    ? job.result.hooks.slice(0, 100).map((hook) => ({ ...hook, title: editorClipTitle(hook.title), style: hook.style || activeSubtitleMode }))
    : [];
  currentSourceVideoTitle = job.result?.video_title || "";
  currentSourceDuration = Number.isFinite(job.result?.source_duration) && job.result.source_duration > 0 ? job.result.source_duration : Infinity;
  if (!currentProject && !document.getElementById("project-name").value)
    document.getElementById("project-name").value = currentSourceVideoTitle.slice(0, 100);
  currentAnalysisTopic = job.result?.topic || job.request?.topic || "";
  analysisNotice = job.result?.notice || "";
  document.getElementById("clip-topic").value = currentAnalysisTopic;
  if (restoreEdits && window._restoredTiming?.length) {
    const hooks = new Map();
    for (const hook of CURRENT_HOOKS) {
      const id = String(hook.id);
      if (!hooks.has(id)) hooks.set(id, hook);
    }
    for (const edit of window._restoredTiming) {
      if (!edit || !validTiming(edit.start, edit.end)) continue;
      const hook = hooks.get(String(edit.id));
      if (!hook) continue;
      const edits = Array.isArray(edit.caption_edits) ? edit.caption_edits.slice(0, 200) : [];
      const times = edits.length ? new Set(hook.cues?.map(cue => `${cue.start}:${cue.end}`)) : null;
      Object.assign(hook, hookTiming(edit.start, edit.end), {
        ...(typeof edit.title === "string" ? { title: editorClipTitle(edit.title) } : {}),
        ...hookEditorFields({ ...edit, style: ["auto", ...Object.keys(SUBTITLE_PRESETS)].includes(edit.style) ? edit.style : hook.style }),
        ...(edit.editor_drafts && typeof edit.editor_drafts === "object" ? { editor_drafts: restoreEditorDrafts(edit.editor_drafts) } : {}),
        crop_x: Number.isFinite(edit.crop_x) ? Math.max(0, Math.min(1, edit.crop_x)) : 0.5,
        crop_y: Number.isFinite(edit.crop_y) ? Math.max(0, Math.min(1, edit.crop_y)) : 0.5,
        export_selected: Boolean(edit.export_selected),
        caption_edits: times ? edits.filter(cue => Number.isFinite(cue?.start) && Number.isFinite(cue.end) &&
          typeof cue.text === "string" && cue.text.length <= 1000 && !cue.text.includes("\0") &&
          times.has(`${cue.start}:${cue.end}`)) : [],
        ...(restoreCaptionTrack(edit.caption_track, hook.cues) ? { caption_track: restoreCaptionTrack(edit.caption_track, hook.cues) } : {}),
      });
    }
  }
  if (!selectedHook()) selectedHookId = CURRENT_HOOKS[0]?.id ?? null;
  autoDetectedFraming = job.result?.recommended_framing || "fit";
  autoDetectedStyle = job.result?.recommended_style || "gold";
  document.getElementById("crop-x").dataset.width = job.result?.source_width || "";
  document.getElementById("crop-y").dataset.height = job.result?.source_height || "";
  document.getElementById("smart-recommendation-text").textContent =
    "Auto-tuned: " +
    (autoDetectedFraming === "fit" ? "Canvas fit" : "Center crop") +
    " + " +
    autoDetectedStyle;
  renderHooksList();
  updateSelectedHookDetails();
  updateOnboarding();
  persistStudio();
}
async function finishJob(job) {
  if (job.status === "completed") {
    if (job.type === "draft") {
      const preview = document.getElementById("draft-preview"), video = preview.querySelector("video");
      video.src = job.result?.draft_url || `/api/jobs/${encodeURIComponent(job.id)}/draft`;
      preview.hidden = false;
    }
    const alert = document.getElementById("studio-alert");
    alert.dataset.state = "success";
    alert.replaceChildren(
      document.createTextNode(
        job.type === "analyze"
          ? job.result?.topic && !job.result.hooks?.length ? "No topic matches. Try a broader topic or clear it to detect general hooks." : "Hooks ready. Select a moment to export."
          : job.type === "draft" ? "Draft preview ready. Review it before exporting." : "Export complete. Your clips are saved.",
      ),
    );
    if (!["analyze", "draft"].includes(job.type)) {
      const folder = document.createElement("button"),
        clips = document.createElement("button");
      folder.textContent = "Open folder";
      folder.onclick = () => openOutputFolder(job.output_file, job.id, folder);
      clips.textContent = "View clips";
      clips.onclick = () => switchTab("gallery");
      alert.append(folder, clips);
      if (job.output_file && !(job.output_files?.length > 1)) {
        const edit = document.createElement("button");
        edit.textContent = "Edit cover";
        edit.setAttribute("aria-haspopup", "dialog");
        edit.onclick = () => openCoverStudio({
          name: job.output_file.split("/").pop(), rel_path: job.output_file,
        }, job.id);
        alert.append(edit);
      }
    }
    alert.classList.remove("hidden");
  }
  if (job.status === "failed")
    appendConsoleLog(
      "[job error] " + (job.error || "Job failed. Review the logs and retry."),
    );
  if (job.status === "interrupted")
    appendConsoleLog(
      "[job error] Engine restarted during this job. Retry starts a new job.",
    );
  if (job.status === "cancelled")
    appendConsoleLog(
      "[job] Cancelled. Your source and selected moments are still here.",
    );
  persistStudio();
  updateJobControls();
  renderJobHistory();
  updateOnboarding();
  if (job.output_files?.length || (job.status === "completed" && !["analyze", "draft"].includes(job.type))) await loadOutputs();
}
async function loadJobs() {
  if (jobsLoading) return;
  jobsLoading = true;
  updateJobControls();
  const status = document.getElementById("jobs-status");
  status.textContent = "Loading job history…";
  document.getElementById("jobs-retry-btn").hidden = true;
  try {
    const data = await apiJson("/api/jobs");
    if (!Array.isArray(data.jobs))
      throw new Error("Invalid job history response");
    jobs = data.jobs;
    jobsFailed = false;
    const analysis = jobs.find(
      (job) => job.id === selectedAnalysisId && job.status === "completed",
    );
    if (analysis && !CURRENT_HOOKS.length) {
      const currentSource = document.getElementById("source-url").value;
      hydrateAnalysis(analysis, true);
      if (currentSource !== sourceForHooks)
        document.getElementById("source-url").value = currentSource;
    }
    const previous = jobs.find((job) => job.id === activeJobId);
    if (previous && TERMINAL_JOBS.has(previous.status)) {
      activeJobId = null;
      await finishJob(showJob(previous));
    } else
      activeJobId =
        (previous && !TERMINAL_JOBS.has(previous.status)
          ? previous
          : jobs.find((job) => !TERMINAL_JOBS.has(job.status))
        )?.id || null;
    status.textContent = jobs.length ? "Recent jobs" : "";
    renderJobHistory();
    persistStudio();
  } catch (error) {
    jobsFailed = true;
    status.textContent = "Couldn’t load job history. " + error.message;
    document.getElementById("jobs-retry-btn").hidden = false;
  } finally {
    jobsLoading = false;
    updateJobControls();
  }
  if (activeJobId && !jobsFailed) pollJobs();
}
async function pollJobs() {
  if (jobLoopRunning || pageLeaving) return;
  jobLoopRunning = true;
  let failures = 0;
  try {
    while (activeJobId && !pageLeaving) {
      const id = activeJobId,
        known = jobs.find((job) => job.id === id);
      pollController = new AbortController();
      const timeout = setTimeout(() => pollController?.abort(), 15000);
      try {
        const job = await apiJson(
          known?.type === "analyze"
            ? "/api/analyze/status/" + encodeURIComponent(id)
            : "/api/jobs/" + encodeURIComponent(id),
          { signal: pollController.signal },
        );
        if (activeJobId !== id || pageLeaving) continue;
        if (
          !job.status ||
          !["queued", "running", "cancelling", ...TERMINAL_JOBS].includes(
            job.status,
          )
        )
          throw new Error("Invalid job status response");
        job.id = job.id || id;
        job.type = job.type || known?.type;
        failures = 0;
        document.getElementById("job-retry-btn").hidden = true;
        const current = showJob(job);
        if (TERMINAL_JOBS.has(job.status)) {
          activeJobId = null;
          await finishJob(current);
          activeJobId =
            jobs.find((other) => !TERMINAL_JOBS.has(other.status))?.id || null;
          persistStudio();
          updateJobControls();
        }
      } catch (error) {
        if (pageLeaving) break;
        if (activeJobId !== id) continue;
        failures++;
        const stop = failures >= 5 || [401, 403, 404].includes(error.status);
        document.getElementById("stepper-status-text").textContent =
          "Connection lost. " +
          error.message +
          (stop ? " Retry status to reconnect." : " Reconnecting…");
        if (stop) {
          document.getElementById("job-retry-btn").hidden = false;
          break;
        }
      } finally {
        clearTimeout(timeout);
        pollController = null;
      }
      if (activeJobId && !pageLeaving)
        await new Promise((resolve) =>
          setTimeout(resolve, Math.min(1000 * 2 ** failures, 10000)),
        );
    }
  } finally {
    jobLoopRunning = false;
  }
}
async function cancelJob(id = activeJobId) {
  if (!id || cancelPending) return;
  cancelPending = true;
  updateJobControls();
  try {
    const job = await apiJson(
      "/api/jobs/" + encodeURIComponent(id) + "/cancel",
      { method: "POST" },
    );
    job.id = job.id || id;
    if (id === activeJobId) {
      const current = showJob(job);
      if (TERMINAL_JOBS.has(job.status)) {
        activeJobId = null;
        pollController?.abort();
        await finishJob(current);
        activeJobId =
          jobs.find((other) => !TERMINAL_JOBS.has(other.status))?.id || null;
        if (activeJobId) pollJobs();
      }
    } else rememberJob(job);
    persistStudio();
  } catch (error) {
    appendConsoleLog(
      "[cancel error] Couldn’t cancel the job. " +
        error.message +
        " Try Cancel again.",
    );
  } finally {
    cancelPending = false;
    updateJobControls();
  }
}
async function startJob(type, endpoint, payload) {
  if (jobStarting || recoveryChecking || sourceUploading || activeJobId || jobsLoading || jobsFailed || projectLoading) return;
  if ((type === "make" || type === "analyze") && currentProject && !confirmProjectChange("Analyze a new source?")) return;
  document.getElementById("studio-alert").classList.add("hidden");
  jobStarting = true;
  updateJobControls();
  try {
    const data = await apiJson(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!data.job_id) throw new Error("Server did not return a valid job ID");
    activeJobId = data.job_id;
    if (type === "make" || type === "analyze") {
      detachProject();
      sourceForHooks = payload.url || payload.target;
      CURRENT_HOOKS = [];
      selectedHookId = selectedAnalysisId = null;
      currentSourceVideoTitle = "";
      currentAnalysisTopic = payload.topic || "";
      analysisNotice = "";
      document.getElementById("caption-search").value = "";
      renderHooksList();
      updateSelectedHookDetails();
    }
    showJob({
      id: activeJobId,
      type,
      status: "queued",
      progress: 0,
      step: "Waiting for engine",
      url: payload.url || payload.target,
      title: payload.title,
    });
    persistStudio();
  } catch (error) {
    appendConsoleLog(
      "[job error] " +
        error.message +
        " Checking history before another launch.",
    );
    await loadJobs();
  } finally {
    jobStarting = false;
    updateJobControls();
  }
  if (activeJobId) pollJobs();
}
async function triggerAnalyze() {
  const url = document.getElementById("source-url").value.trim();
  if (!url) return appendConsoleLog("[error] Paste a source video URL first.");
  persistStudio();
  const topic = document.getElementById("clip-topic").value.trim();
  await startJob("analyze", "/api/analyze/start", { url, ...(topic ? { topic } : {}) });
}
function updateBatchButton() {
  const count = CURRENT_HOOKS.filter((hook) => hook.export_selected).length;
  const button = document.getElementById("batch-render-btn");
  button.textContent = `Export selected (${count})`;
  button.disabled = count < 1 || studioBusy() || sourceChanged();
}
function setBatchSelection(id, selected) {
  const hook = CURRENT_HOOKS.find((item) => String(item.id) === String(id));
  if (hook) hook.export_selected = selected;
  updateBatchButton();
  persistStudio();
}
function resetCrop() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged()) return;
  recordEditorChange(hook);
  document.getElementById("crop-x").value = document.getElementById("crop-y").value = 50;
  if (hook) hook.crop_x = hook.crop_y = 0.5;
  applyVisualFramingState();
  editorChanged();
}
async function uploadLocalVideo(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  if (jobStarting || sourceUploading || activeJobId || projectLoading) return;
  if (currentProject && !confirmProjectChange("Upload a new source?")) { event.target.value = ""; return; }
  if (file.size > 2 * 1024 ** 3) return appendConsoleLog("[error] Local videos must be 2 GiB or smaller.");
  const input = event.target;
  sourceUploading = true;
  updateJobControls();
  appendConsoleLog(`[source] Uploading ${file.name}…`);
  try {
    const response = await fetch("/api/sources", { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Filename": encodeURIComponent(file.name) }, body: file, signal: AbortSignal.timeout(1800000) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.detail || "Video upload failed.");
    detachProject();
    CURRENT_HOOKS = [];
    selectedHookId = selectedAnalysisId = null;
    sourceForHooks = data.url;
    currentSourceVideoTitle = data.title;
    document.getElementById("source-url").value = data.url;
    document.getElementById("crop-x").dataset.width = data.width;
    document.getElementById("crop-y").dataset.height = data.height;
    document.getElementById("project-name").value = data.title;
    persistStudio();
    renderHooksList();
    updateSelectedHookDetails();
    switchPreviewMode("player");
    appendConsoleLog(`[source] ${data.title} ready (${Math.round(data.duration)}s).`);
  } catch (error) { appendConsoleLog("[error] " + error.message + " Your current selection was kept."); }
  finally { sourceUploading = false; input.value = ""; updateJobControls(); }
}
async function forgetLocalVideo() {
  const source = document.getElementById("source-url").value.trim();
  if (!/^local:[0-9a-f]{32}$/.test(source) || !window.confirm("Delete this uploaded video from Pivocut's local Studio storage? Saved projects that use it must be removed first.")) return;
  try {
    await apiJson(`/api/sources/${source.slice(6)}`, { method: "DELETE" });
    document.getElementById("source-url").value = "";
    sourceForHooks = "";
    CURRENT_HOOKS = [];
    selectedHookId = selectedAnalysisId = null;
    currentSourceVideoTitle = "";
    detachProject();
    persistStudio();
    renderHooksList();
    updateSelectedHookDetails();
    updateJobControls();
  } catch (error) { appendConsoleLog("[error] " + error.message); }
}
function selectedClipPayload(hook) {
  return { id: hook.id, start: Number(hook.start), end: Number(hook.end), title: hook.title || "Pivocut Reel",
    ...hookEditorFields(hook),
    style: (hook.style || activeSubtitleMode) === "auto" ? autoDetectedStyle : hook.style || activeSubtitleMode,
    framing: activeFramingMode === "auto" ? autoDetectedFraming : activeFramingMode,
    crop_x: hook.crop_x ?? 0.5, crop_y: hook.crop_y ?? 0.5,
    ...(hook.caption_edits?.length ? { caption_edits: hook.caption_edits } : {}),
    ...(hook.caption_track ? { caption_track: hook.caption_track } : {}) };
}
async function renderSelectedClips() {
  if (!applyTiming()) return;
  const clips = CURRENT_HOOKS.filter((hook) => hook.export_selected);
  if (!clips.length || sourceForHooks !== document.getElementById("source-url").value.trim()) return;
  const invalid = clips.find((hook) => !validTiming(Number(hook.start), Number(hook.end)) || invalidCaptions(hook) || editorValidationError(hook));
  if (invalid) { selectHook(invalid.id); return appendConsoleLog("[error] Fix invalid timing, captions or effects on each selected clip before exporting."); }
  const url = document.getElementById("source-url").value.trim();
  const shared = selectedClipPayload(clips[0]);
  await startJob("batch", "/api/jobs/batch", { url, style: shared.style, framing: shared.framing,
    video_title: currentSourceVideoTitle, clips: clips.map((hook) => selectedClipPayload(hook)) });
}
async function renderDraftPreview() {
  const hook = selectedHook();
  if (!hook || studioBusy() || sourceChanged() || invalidCaptions(hook) || editorValidationError(hook) || !applyTiming()) return;
  const payload = { url: document.getElementById("source-url").value.trim(), ...selectedClipPayload(hook), video_title: currentSourceVideoTitle };
  await startJob("draft", "/api/jobs/draft", payload);
}
async function renderSelectedHook() {
  const hook = selectedHook();
  if (!hook)
    return appendConsoleLog("[error] Detect hooks and select a moment first.");
  await renderSingleHookById(hook.id);
}
async function renderSingleHookById(hookId) {
  if (String(hookId) === String(selectedHookId) && !applyTiming()) {
    document
      .getElementById(document.getElementById("timing-error").dataset.field)
      ?.focus();
    return;
  }
  const hook = CURRENT_HOOKS.find((h) => String(h.id) === String(hookId)),
    url = document.getElementById("source-url").value.trim();
  if (!hook || !url || url !== sourceForHooks)
    return appendConsoleLog(
      "[error] Analyze this source before exporting its moments.",
    );
  if (!validTiming(Number(hook.start), Number(hook.end)))
    return appendConsoleLog(
      "[error] Correct clip start and end before exporting.",
    );
  if (invalidCaptions(hook)) {
    document.getElementById("caption-search").value = "";
    selectHook(hook.id);
    appendConsoleLog("[error] Correct caption text or timing before exporting, or reset captions.");
    document.querySelector('#dialogue-lines-box [aria-invalid="true"]')?.focus();
    return;
  }
  if (editorValidationError(hook)) {
    selectHook(hook.id);
    document.querySelector('[data-editor-group][aria-invalid="true"]')?.focus();
    return appendConsoleLog("[error] " + editorValidationError(hook));
  }
  await startJob("render_clip", "/api/jobs/render_clip", {
    url,
    ...selectedClipPayload(hook),
    video_title: currentSourceVideoTitle,
  });
}
async function triggerMakePipeline() {
  const target = document.getElementById("source-url").value.trim();
  if (!target)
    return appendConsoleLog(
      "[error] Paste a source URL before running the pipeline.",
    );
  await startJob("make", "/api/jobs/make", {
    target,
    framing:
      activeFramingMode === "auto" ? autoDetectedFraming : activeFramingMode,
    style:
      activeSubtitleMode === "auto" ? autoDetectedStyle : activeSubtitleMode,
  });
}
async function retryJob(job) {
  if (studioBusy()) return;
  const historyJob = job;
  job = { ...job, ...job.request };
  const source = job.url || job.target;
  if (!source)
    return appendConsoleLog(
      "[error] Paste the source again to retry this job.",
    );
  document.getElementById("source-url").value = source;
  switchTab("studio");
  const plannedClips = plannedJobClips(job);
  if (plannedClips?.length) {
    let checked;
    recoveryChecking = true;
    updateJobControls();
    document.getElementById("jobs-status").textContent = "Checking saved clips...";
    try {
      checked = await apiJson(`/api/jobs/${encodeURIComponent(job.id)}/recovery`, {method: "POST", signal: AbortSignal.timeout(180000)});
      if (checked.active) throw new Error("Recovery is already running. Reload history to follow it.");
      if (!Array.isArray(checked.completed_indices) || !Array.isArray(checked.replace_indices)) throw new Error("Could not verify saved clips. Reload history and try again.");
      historyJob.verified_completed_indices = checked.completed_indices;
      if (checked.replace_indices.length && !window.confirm(`${checked.replace_indices.length} recorded clips are missing or damaged. Recreate them? Existing files will be kept.`)) {
        document.getElementById("jobs-status").textContent = "No clips were regenerated.";
        return;
      }
    } catch (error) {
      appendConsoleLog("[recovery error] " + error.message);
      document.getElementById("jobs-status").textContent = error.message;
      return;
    } finally {
      recoveryChecking = false;
      updateJobControls();
    }
    rememberJob(historyJob);
    const completed = new Set(checked.completed_indices);
    const indices = plannedClips.flatMap((clip, index) => completed.has(index) ? [] : [index]);
    const clips = indices.map(index => plannedClips[index]);
    if (!clips.length) {
      document.getElementById("jobs-status").textContent = "All selected clips are verified.";
      return appendConsoleLog("[job] All selected clips finished; no retry is needed.");
    }
    return startJob("batch", "/api/jobs/batch", { url: source, video_title: job.video_title || job.result?.video_title,
      style: job.style || job.result?.recommended_style, framing: job.framing || job.result?.recommended_framing,
      clips, resume_of: job.id, resume_indices: indices, replace_missing: checked.replace_indices.length > 0 });
  }
  if (job.type === "analyze") {
    document.getElementById("clip-topic").value = job.topic || "";
    return triggerAnalyze();
  }
  if (job.type === "make") return triggerMakePipeline();
  if (!validTiming(Number(job.start), Number(job.end), Infinity))
    return appendConsoleLog("[error] Select a moment and export it again.");
  await startJob("render_clip", "/api/jobs/render_clip", {
    url: source,
    start: Number(job.start),
    end: Number(job.end),
    title: job.title || "",
    video_title: job.video_title || "",
    framing: job.framing || "fit",
    style: job.style || "gold",
    subtitle_layout: job.subtitle_layout ?? null,
    effects: job.effects ?? null,
    crop_x: job.crop_x ?? 0.5,
    crop_y: job.crop_y ?? 0.5,
    ...(job.caption_edits ? { caption_edits: job.caption_edits } : {}),
    ...(job.caption_track ? { caption_track: job.caption_track } : {}),
  });
}
window.addEventListener("pagehide", () => {
  pageLeaving = true;
  pausePreview(currentPreviewMode);
  pollController?.abort();
});

// ==================== SETTINGS & .ENV MANAGEMENT ====================

function setEnvStatus(message, state = "ready") {
  const status = document.getElementById("env-status-alert");
  status.classList.remove("hidden");
  status.textContent = message;
  status.dataset.state = state;
  document.getElementById("env-save-btn").disabled =
    !envLoaded || envSaving || envLoading || envSwitching;
  document.getElementById("env-retry-btn").hidden =
    state !== "error" || envDirty;
  document.getElementById("env-discard-btn").hidden = !envDirty;
  document
    .querySelectorAll(
      "#env-form-view input,#env-form-view select,#env-raw-textarea,#env-tab-form,#env-tab-raw",
    )
    .forEach(
      (field) =>
        (field.disabled =
          !envLoaded || envSaving || envLoading || envSwitching),
    );
}
function envFormValues() {
  return Object.fromEntries(
    Object.entries(ENV_FIELDS)
      .map(([key, id]) => [key, document.getElementById(id).value])
      .filter(([key, value]) => value !== envFormBaseline[key]),
  );
}
function applyEnvDocument(data) {
  if (
    typeof data.raw !== "string" ||
    !data.values ||
    typeof data.values !== "object"
  )
    throw new Error("Invalid settings response");
  cachedEnvConfig = { raw: data.raw, values: data.values };
  for (const [key, id] of Object.entries(ENV_FIELDS)) {
    const field = document.getElementById(id),
      value = data.values[key] || "";
    if (
      field.tagName === "SELECT" &&
      value &&
      ![...field.options].some((option) => option.value === value)
    ) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = value;
      field.append(option);
    }
    field.value = value;
  }
  envFormBaseline = Object.fromEntries(
    Object.entries(ENV_FIELDS).map(([key, id]) => [
      key,
      document.getElementById(id).value,
    ]),
  );
  document.getElementById("env-raw-textarea").value = data.raw;
  updateOnboarding();
}
async function loadEnvConfig(discard = false) {
  if (envLoading || envSaving || (envDirty && !discard)) return;
  if (discard) {
    envDirty = false;
  }
  envLoading = true;
  setEnvStatus("Loading settings…", "loading");
  try {
    applyEnvDocument(await apiJson("/api/env"));
    envDraftOperations = [];
    envEditorDirty = false;
    envLoaded = true;
    envDirty = false;
    setEnvStatus(
      "Settings loaded. Saves apply to new jobs; running jobs keep their starting settings.",
    );
  } catch (error) {
    setEnvStatus(
      "Couldn’t load settings. " + error.message + " Retry loading.",
      "error",
    );
  } finally {
    envLoading = false;
    setEnvStatus(
      document.getElementById("env-status-alert").textContent,
      document.getElementById("env-status-alert").dataset.state,
    );
  }
}
function currentEnvOperation() {
  return envTab === "raw"
    ? { raw: document.getElementById("env-raw-textarea").value }
    : { values: envFormValues() };
}
function draftPayload() {
  const draft = [...envDraftOperations];
  if (envEditorDirty || !draft.length) draft.push(currentEnvOperation());
  return { draft };
}
async function saveEnvForm() {
  if (!envLoaded || envSaving || envLoading || envSwitching) return;
  envSaving = true;
  setEnvStatus("Saving configuration…", "saving");
  try {
    const payload = draftPayload();
    const data = await apiJson("/api/env", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    applyEnvDocument(data);
    envDraftOperations = [];
    envEditorDirty = false;
    envDirty = false;
    const restart =
      Array.isArray(data.restart_required) && data.restart_required.length
        ? " Restart the engine for: " + data.restart_required.join(", ") + "."
        : "";
    setEnvStatus(
      "Configuration saved for new jobs. Running jobs keep their starting settings." +
        restart,
      "saved",
    );
  } catch (error) {
    setEnvStatus(
      "Couldn’t save configuration. Your edits are still here. " +
        error.message,
      "error",
    );
  } finally {
    envSaving = false;
    setEnvStatus(
      document.getElementById("env-status-alert").textContent,
      document.getElementById("env-status-alert").dataset.state,
    );
  }
}
async function switchEnvTab(mode) {
  if (mode === envTab || envSwitching || envSaving || !envLoaded) return;
  if (envEditorDirty && envDraftOperations.length >= 99) {
    setEnvStatus(
      "Save this draft before switching editors again. Your edits are still here.",
      "error",
    );
    return;
  }
  if (envEditorDirty) {
    envSwitching = true;
    setEnvStatus("Checking draft before switching editors…", "loading");
    try {
      const payload = draftPayload();
      const data = await apiJson("/api/env/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      applyEnvDocument(data);
      envDraftOperations = payload.draft;
      envEditorDirty = false;
    } catch (error) {
      setEnvStatus(
        "Couldn’t switch editors. Your draft is still here. " + error.message,
        "error",
      );
      return;
    } finally {
      envSwitching = false;
      setEnvStatus(
        document.getElementById("env-status-alert").textContent,
        document.getElementById("env-status-alert").dataset.state,
      );
    }
  }
  envTab = mode;
  const isRaw = mode === "raw";
  document.getElementById("env-form-view").classList.toggle("hidden", isRaw);
  document.getElementById("env-raw-view").classList.toggle("hidden", !isRaw);
  document
    .getElementById("env-tab-form")
    .setAttribute("aria-pressed", String(!isRaw));
  document
    .getElementById("env-tab-raw")
    .setAttribute("aria-pressed", String(isRaw));
  document
    .getElementById("env-tab-form")
    .classList.toggle("env-tab-active", !isRaw);
  document
    .getElementById("env-tab-raw")
    .classList.toggle("env-tab-active", isRaw);
  setEnvStatus(
    envDirty
      ? "Unsaved draft. Switching editors did not save it."
      : "Settings loaded.",
    envDirty ? "unsaved" : "ready",
  );
}

function togglePasswordVisibility(fieldId, btn) {
  const field = document.getElementById(fieldId);
  if (field.type === "password") {
    field.type = "text";
    btn.innerHTML = `<i data-lucide="eye-off" class="w-4 h-4"></i>`;
  } else {
    field.type = "password";
    btn.innerHTML = `<i data-lucide="eye" class="w-4 h-4"></i>`;
  }
  lucide.createIcons();
}

// ==================== CHANNELS.TXT RADAR ====================
function channelsDirty() {
  return channelsLoaded && JSON.stringify(cachedChannels) !== savedChannels;
}

function setChannelsStatus(message, state = "idle", retry = false) {
  const status = document.getElementById("channels-status");
  status.textContent = message;
  status.dataset.state = state;
  document.getElementById("channels-retry-btn").hidden = !retry;
  document.getElementById("channels-save-btn").disabled =
    !channelsLoaded || channelsSaving || !channelsDirty();
  document.getElementById("channels-save-label").textContent = channelsSaving
    ? "Saving…"
    : "Save channels";
  document.getElementById("new-channel-input").disabled =
    !channelsLoaded || channelsSaving;
  document.getElementById("channels-add-btn").disabled =
    !channelsLoaded || channelsSaving;
  document.querySelectorAll("#channels-table-body button").forEach((button) => {
    button.disabled = channelsSaving;
  });
}

async function loadChannels() {
  if (channelsSaving || channelsDirty()) return;
  channelsLoaded = false;
  setChannelsStatus("Loading channels…", "loading");
  try {
    const res = await fetch("/api/channels", {
      signal: AbortSignal.timeout(15000),
    });
    if (!res.ok) throw new Error("Channel request failed");
    const data = await res.json();
    if (
      !Array.isArray(data.channels) ||
      data.channels.some((line) => typeof line !== "string")
    ) {
      throw new Error("Invalid channel response");
    }
    cachedChannels = data.channels;
    savedChannels = JSON.stringify(cachedChannels);
    channelsLoaded = true;
    renderChannelsTable();
    setChannelsStatus(
      cachedChannels.length
        ? "Channels are up to date."
        : "Add a YouTube channel to get started.",
    );
  } catch (e) {
    document.getElementById("channels-table-body").replaceChildren();
    setChannelsStatus(
      "Couldn’t load channels. Check that Pivocut is running, then retry.",
      "error",
      true,
    );
  }
}

function renderChannelsTable() {
  const tbody = document.getElementById("channels-table-body");
  if (!tbody) return;

  if (cachedChannels.length === 0) {
    tbody.innerHTML = `<tr><td colspan="4" class="p-6 text-center text-slate-500 font-mono">No channels configured in channels.txt</td></tr>`;
    return;
  }

  tbody.innerHTML = cachedChannels
    .map((line, idx) => {
      const parts = line.split("|").map((s) => s.trim());
      const handle = parts[0] || "";
      const clips = parts.find((p) => p.startsWith("limit=")) || "limit=auto";
      const focus =
        parts
          .slice(1)
          .filter((p) => !p.startsWith("limit="))
          .join(" | ") || "Defaults";

      return `
          <tr class="hover:bg-white/[0.02] transition-colors">
            <td class="p-3 font-mono font-medium text-white">${escapeHtml(handle)}</td>
            <td class="p-3 text-slate-400 font-mono tabular">${escapeHtml(clips)}</td>
            <td class="p-3 text-slate-400 font-mono">${escapeHtml(focus)}</td>
            <td class="p-3 text-right">
              <button onclick="removeChannel(${idx})" aria-label="Remove ${escapeHtml(handle)}" class="text-[var(--pivocut-danger)] hover:underline font-mono text-[11px]">
                Remove
              </button>
            </td>
          </tr>
        `;
    })
    .join("");
}

function addNewChannel() {
  if (!channelsLoaded || channelsSaving) return;
  const input = document.getElementById("new-channel-input");
  const val = input.value.trim();
  if (!val) {
    input.focus();
    setChannelsStatus("Enter a YouTube channel handle or URL.", "error");
    return;
  }
  if (cachedChannels.includes(val)) {
    setChannelsStatus("This channel is already in the list.", "error");
    return;
  }
  cachedChannels.push(val);
  input.value = "";
  renderChannelsTable();
  setChannelsStatus(
    "Unsaved changes. Save channels to keep this list.",
    "unsaved",
  );
  input.focus();
}

function removeChannel(idx) {
  if (!channelsLoaded || channelsSaving) return;
  cachedChannels.splice(idx, 1);
  renderChannelsTable();
  setChannelsStatus(
    channelsDirty()
      ? "Unsaved changes. Save channels to keep this list."
      : "Channels are up to date.",
    channelsDirty() ? "unsaved" : "idle",
  );
}

async function saveActiveChannels() {
  if (!channelsLoaded || channelsSaving || !channelsDirty()) return;
  channelsSaving = true;
  setChannelsStatus("Saving channels…", "saving");
  try {
    const res = await fetch("/api/channels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channels: cachedChannels }),
      signal: AbortSignal.timeout(15000),
    });
    if (!res.ok) throw new Error("Channel save failed");
    savedChannels = JSON.stringify(cachedChannels);
    channelsSaving = false;
    setChannelsStatus("Channels saved.", "saved");
    appendConsoleLog("[channels] Successfully saved channels.txt");
  } catch (e) {
    channelsSaving = false;
    setChannelsStatus(
      "Couldn’t save channels. Your edits are still here. Try Save channels again.",
      "error",
    );
  }
}

window.addEventListener("beforeunload", (event) => {
  if (channelsDirty() || envDirty || (currentProject && projectDirty())) {
    event.preventDefault();
    event.returnValue = "";
  }
});

// ==================== GALLERY & OUTPUTS ====================

const clipThumbnails = new IntersectionObserver((entries) => {
  for (const { target, isIntersecting } of entries) {
    if (!isIntersecting) continue;
    clipThumbnails.unobserve(target);
    target.src = target.dataset.src;
  }
});

async function loadOutputs() {
  if (outputsLoading) return;
  outputsLoading = true;
  const status = document.getElementById("outputs-status");
  status.textContent = "Loading clips…";
  status.dataset.state = "loading";
  document.getElementById("outputs-refresh-btn").disabled = true;
  document.getElementById("outputs-retry-btn").hidden = true;
  try {
    const data = await apiJson("/api/outputs");
    if (!Array.isArray(data.files)) throw new Error("Invalid gallery response");
    const files = data.files;
    outputReviewFiles = files;
    const downloadAll = document.getElementById("outputs-download-all");
    downloadAll.hidden = !files.length;
    downloadAll.href = outputVideoUrl("", "/api/outputs/download-all");
    document.getElementById("gallery-count").textContent = files.length;
    const container = document.getElementById("outputs-grid");
    clipThumbnails.disconnect();
    container.replaceChildren();
    if (!files.length) {
      const empty = document.createElement("p");
      empty.textContent =
        "No clips yet. Detect hooks, select a moment, and export your first clip.";
      container.append(empty);
    } else {
      const folders =
        Array.isArray(data.folders) && data.folders.length
          ? data.folders
          : [{ name: "Your clips", files }];
      folders.forEach((folder) => {
        const group = document.createElement("section"),
          heading = document.createElement("h3"),
          grid = document.createElement("div");
        group.className = "output-collection";
        heading.textContent = folder.name;
        const folderActions = document.createElement("div"),
          open = document.createElement("button");
        folderActions.className = "output-actions";
        open.textContent = "Open folder";
        const first = folder.files?.[0];
        open.onclick = () =>
          openOutputFolder(
            first?.rel_path,
            first?.url
              ? new URL(first.url, location.href).searchParams.get("job_id")
              : null,
            open,
          );
        folderActions.append(open);
        grid.className = "output-card-grid";
        (folder.files || []).forEach((file) => {
          const card = document.createElement("article"),
            edit = document.createElement("button"),
            frame = document.createElement("video"),
            label = document.createElement("span"),
            name = document.createElement("h4"),
            meta = document.createElement("p"),
            actions = document.createElement("div"),
            watch = document.createElement("button"),
            download = document.createElement("a"),
            outputUrl = outputVideoUrl(file.rel_path, file.url);
          card.className = "output-card";
          edit.className = "output-cover";
          edit.setAttribute("aria-haspopup", "dialog");
          edit.onclick = () => openCoverStudio(file);
          frame.muted = true;
          frame.playsInline = true;
          frame.preload = "metadata";
          frame.setAttribute("aria-hidden", "true");
          frame.dataset.src = outputUrl + "#t=0.1";
          frame.onerror = () => { frame.hidden = true; };
          clipThumbnails.observe(frame);
          label.textContent = "Edit cover";
          edit.append(frame, label);
          name.textContent = file.name;
          meta.textContent =
            String(file.size_mb) +
            " MB · " +
            new Date(file.mtime * 1000).toLocaleString();
          watch.textContent = "Watch";
          watch.onclick = () =>
            playOutputVideo(file.rel_path, file.name, outputUrl);
          download.textContent = "Download MP4";
          download.href = outputUrl;
          download.download = "";
          actions.className = "output-actions";
          actions.append(watch, download);
          card.append(edit, name, meta, actions);
          grid.append(card);
        });
        group.append(heading, folderActions, grid);
        container.append(group);
      });
    }
    status.textContent = files.length
      ? files.length + " exported " + (files.length === 1 ? "clip" : "clips")
      : "Gallery loaded.";
    status.dataset.state = "ready";
    if (files.length) {
      document.getElementById("setup-export").textContent =
        "First clip exported";
    }
  } catch (error) {
    status.textContent =
      "Couldn’t load clips. " +
      error.message +
      " Retry loading; previously loaded clips remain here.";
    status.dataset.state = "error";
    document.getElementById("outputs-retry-btn").hidden = false;
  } finally {
    outputsLoading = false;
    document.getElementById("outputs-refresh-btn").disabled = false;
  }
}

async function openOutputFolder(filepath, jobId, button) {
  if (button) button.disabled = true;
  const query = new URLSearchParams();
  if (filepath) query.set("filepath", filepath);
  if (jobId) query.set("job_id", jobId);
  try {
    await apiJson("/api/outputs/open-folder?" + query, { method: "POST" });
    document.getElementById("outputs-status").textContent =
      "Opened your clips folder.";
  } catch (error) {
    document.getElementById("outputs-status").textContent = error.message;
    document.getElementById("outputs-status").dataset.state = "error";
    appendConsoleLog("[folder error] " + error.message);
  } finally {
    if (button) button.disabled = false;
  }
}

function outputVideoUrl(filepath, outputUrl) {
  const encodedPath = String(filepath)
    .replace(/\\/g, "/")
    .split("/")
    .map(encodeURIComponent)
    .join("/");
  const url = new URL(
    outputUrl || "/api/outputs/" + encodedPath,
    window.location.href,
  );
  if (
    url.origin !== window.location.origin ||
    !url.pathname.startsWith("/api/outputs/") ||
    url.username ||
    url.password
  )
    throw new Error("Invalid clip URL");
  if (window.__PIVOCUT_TOKEN__)
    url.searchParams.set("token", window.__PIVOCUT_TOKEN__);
  return url.pathname + url.search;
}

function playOutputVideo(filepath, title, outputUrl) {
  const src = outputVideoUrl(filepath, outputUrl);
  const box = document.getElementById("active-video-player-box");
  if (!box.open) outputPlayerTrigger = document.activeElement;
  box.classList.remove("hidden");
  if (!box.open) box.showModal();
  document.getElementById("active-playing-title").innerText = title || filepath;
  outputReviewCurrent = outputReviewFiles.find(file => file.rel_path === filepath && outputVideoUrl(file.rel_path, file.url) === src)
    || { rel_path: filepath, name: title || filepath, url: src };
  const index = outputReviewFiles.indexOf(outputReviewCurrent);
  document.getElementById("review-position").textContent = index >= 0 ? `${index + 1} / ${outputReviewFiles.length}` : "Clip preview";
  for (const id of ["review-previous", "review-next"]) document.getElementById(id).disabled = index < 0 || outputReviewFiles.length < 2;
  document.getElementById("review-download").href = src;
  document.getElementById("review-cover").onclick = () => openCoverStudio(outputReviewCurrent);
  const thumbnails = document.getElementById("review-thumbnails");
  thumbnails.replaceChildren();
  outputReviewFiles.forEach((file, i) => {
    const button = document.createElement("button"), frame = document.createElement("video");
    button.setAttribute("aria-label", `Clip ${i + 1}: ${file.name}`);
    button.setAttribute("aria-pressed", String(i === index));
    button.onclick = () => playOutputVideo(file.rel_path, file.name, file.url);
    frame.src = outputVideoUrl(file.rel_path, file.url) + "#t=0.1";
    frame.muted = true;
    frame.playsInline = true;
    frame.preload = "metadata";
    frame.setAttribute("aria-hidden", "true");
    button.append(frame);
    thumbnails.append(button);
  });

  const player = document.getElementById("html5-video-player");
  const srcElem = document.getElementById("video-source-elem");
  srcElem.src = src;
  player.load();
  player.play().catch(() => {});
  box.scrollIntoView({
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "instant"
      : "smooth",
  });
  document.getElementById("gallery-close-btn").focus();
}

function closeActivePlayer() {
  const box = document.getElementById("active-video-player-box");
  box.classList.add("hidden");
  if (box.open) box.close();
  const player = document.getElementById("html5-video-player");
  player.pause();
  if (outputPlayerTrigger?.isConnected) outputPlayerTrigger.focus();
  outputPlayerTrigger = null;
}

function moveOutputVideo(direction) {
  const index = outputReviewFiles.indexOf(outputReviewCurrent);
  if (index < 0 || outputReviewFiles.length < 2) return;
  const file = outputReviewFiles[(index + direction + outputReviewFiles.length) % outputReviewFiles.length];
  playOutputVideo(file.rel_path, file.name, file.url);
}

// ==================== SYSTEM DOCTOR ====================
async function loadDoctorReport() {
  try {
    document.getElementById("doctor-status").textContent =
      "Checking system health…";
    const data = await apiJson("/api/doctor");
    if (!Array.isArray(data.checks))
      throw new Error("Invalid system health response");
    doctorReady = data.checks.every(
      (check) =>
        check.ok || check.required === false || /key|gemini/i.test(check.name),
    );
    document.getElementById("doctor-status").textContent = doctorReady
      ? "Local checks complete. Configure an API key in Settings, then analyze a source."
      : "Resolve the failed required checks, then run system health again.";
    updateOnboarding();
    const container = document.getElementById("doctor-checks-container");
    if (!container) return;

    if (data.gpu) {
      document.getElementById("gpu-text").innerText = data.gpu;
    }

    const checks = data.checks || [];
    container.innerHTML = checks
      .map(
        (c) => `
          <div class="p-3 bg-[var(--pivocut-panel)] border border-white/[0.08] rounded-md flex items-center justify-between text-xs font-mono">
            <div class="flex items-center gap-2">
              <span class="${c.ok ? "text-[var(--pivocut-accent)]" : c.required === false ? "text-slate-400" : "text-[var(--pivocut-danger)]"} font-medium">
                ${c.ok ? "✓ pass" : c.required === false ? "optional" : "✗ fail"}
              </span>
              <span class="text-white font-medium">${escapeHtml(c.name)}</span>
            </div>
            <span class="text-slate-400 text-[11px] truncate max-w-[200px]" title="${escapeHtml(c.detail)}">${escapeHtml(c.detail)}</span>
          </div>
        `,
      )
      .join("");
  } catch (e) {
    document.getElementById("doctor-status").textContent =
      "Couldn’t check system health. Retry checks. " + e.message;
  }
}
