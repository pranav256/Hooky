function openCoverStudio(file, jobId) {
  const dialog = document.getElementById("cover-studio");
  const title = document.getElementById("cover-title");
  const time = document.getElementById("cover-time");
  const crop = document.getElementById("cover-crop");
  const video = document.getElementById("cover-video");
  const watch = document.getElementById("cover-watch");
  const image = document.getElementById("cover-preview");
  const download = document.getElementById("cover-download");
  const status = document.getElementById("cover-status");
  const retry = document.getElementById("cover-retry");
  const media = new URL(outputVideoUrl(file.rel_path, file.url), location.href);
  if (jobId) media.searchParams.set("job_id", jobId);
  const root = media.searchParams.get("job_id");
  const stem = file.name.replace(/\.mp4$/i, "");
  let timer, request, preview;

  function clearPreview() {
    clearTimeout(timer);
    request?.abort();
    download.removeAttribute("href");
    download.setAttribute("aria-disabled", "true");
    image.hidden = true;
    image.removeAttribute("src");
    if (preview) URL.revokeObjectURL(preview);
    preview = null;
  }

  function showCover() {
    video.pause();
    video.hidden = true;
    watch.textContent = "Watch clip";
  }

  async function render(signal) {
    const query = new URLSearchParams({
      path: file.rel_path, title: title.value.trim(),
      style: dialog.querySelector('input[name="cover-style"]:checked').value,
      x: crop.value, time: time.value,
    });
    if (root) query.set("job_id", root);
    try {
      const response = await fetch("/api/cover?" + query, { signal, cache: "no-store" });
      if (!response.ok) throw new Error();
      const png = await response.blob();
      if (signal.aborted) return;
      if (png.type !== "image/png") throw new Error();
      preview = URL.createObjectURL(png);
      image.src = preview;
      await image.decode();
      if (signal.aborted) return;
      image.hidden = !video.hidden;
      download.href = preview;
      download.removeAttribute("aria-disabled");
      status.textContent = `${image.naturalWidth} × ${image.naturalHeight} PNG ready`;
    } catch {
      if (signal.aborted) return;
      clearPreview();
      status.textContent = "Couldn’t render this frame. Try an earlier time or check that the clip still exists.";
      retry.hidden = false;
    }
  }

  function update(delay = 0) {
    showCover();
    clearPreview();
    retry.hidden = true;
    if (!title.value.trim()) {
      status.textContent = "Enter a cover headline.";
      return;
    }
    if (!time.value || !time.validity.valid) {
      status.textContent = time.validationMessage || "Choose a frame time in seconds.";
      return;
    }
    status.textContent = "Rendering preview…";
    request = new AbortController();
    timer = setTimeout(() => render(request.signal), delay);
  }

  function reset() {
    title.value = stem.replace(/[_-]+/g, " ").trim().slice(0, title.maxLength) || "My clip";
    document.getElementById("cover-bold").checked = true;
    time.value = "0";
    crop.value = "50";
    update();
  }

  pausePreview(currentPreviewMode);
  document.querySelector("#draft-preview video").pause();
  document.getElementById("html5-video-player").pause();
  document.getElementById("cover-filename").textContent = file.name;
  document.getElementById("cover-close").onclick = () => dialog.close();
  document.getElementById("cover-reset").onclick = reset;
  download.download = stem + "-cover.png";
  retry.onclick = () => update();
  time.max = "86400";
  video.onloadedmetadata = () => {
    if (!Number.isFinite(video.duration)) return;
    time.max = String(Math.min(86400, Math.max(0, (Math.ceil(video.duration * 10) - 1) / 10)));
    if (time.validity.rangeOverflow) update();
  };
  video.src = media.href;
  watch.onclick = () => {
    if (!video.hidden) {
      time.value = String(Math.min(Number(time.max), Math.floor(video.currentTime * 10) / 10));
      update();
      return;
    }
    image.hidden = true;
    video.hidden = false;
    watch.textContent = "Use this frame";
    video.currentTime = time.validity.valid ? time.valueAsNumber : 0;
    video.play().catch(() => {
      if (!video.hidden) {
        showCover();
        image.hidden = !download.hasAttribute("href");
        status.textContent = "Playback unavailable. Enter a frame time instead.";
      }
    });
  };
  dialog.oninput = () => update(300);
  dialog.onclose = () => {
    showCover();
    clearPreview();
    video.removeAttribute("src");
    video.load();
  };
  dialog.showModal();
  reset();
}
