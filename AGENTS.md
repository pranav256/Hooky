# Pivocut engine and Studio

In the full Pivocut workspace, read [the shared guide](../AGENTS.md) once and use [the current handoff](../TODO.md#current-handoff) for planned work. If those files are absent in a standalone clone, follow the current request and the local checks below. Run commands here from this repo root. Protect unrelated edits.

## Product milestones

Follow [TODO.md](TODO.md) for the shared capability backlog and acceptance cases. Studio and standalone Android should support the same core import, selection, caption-editing, framing and export outcomes. Track differences explicitly. Android must remain usable without the engine. Reuse cross-platform test inputs and compare exported artifacts when implementations differ.

OpusClip is a product reference. Use its official feature descriptions to identify useful workflows. Create original UI, copy and assets. Treat vendor performance claims as unverified. A milestone is complete only when its user workflow and checks pass. Keep benchmark limits visible. The owner authorized merging verified work and continuing through the shared TODO list.

## Trace the right path

- `pivocut/cli.py` dispatches the installed CLI. Use `uv run pivocut web` for Studio. Bare `pivocut` can process pending source lists. Use isolated state, settings, links, channels and output for tests. Never make a real post as a smoke test.
- CLI processing runs through `pivocut/pipeline.py`, `core/highlights.py`, `core/checkpoints.py` and `core/cutter.py` under `pivocut/`. Keep posting in `core/queue.py` separate from render recovery. Preserve unknown-upload review holds and completed source markers. Story parts use `pivocut/parts/`.
- Studio API, jobs and workers live in `pivocut/web/`. Follow `server.py` → `jobs.py` → `worker.py`. Detect hooks uses `analyzer.py`. Run pipeline for a URL or local upload uses `rendering.py`. Inspect `static/studio.js` too. Resume logic exists in both `_completed_job_clips` and `completedClipIndices`. Check selection, saved edits, crop, outcome indices and actual media after restart.
- Before reusing an output, check the owning output root and required streams. Reuse `get_stream_durations` and existing validation where applicable. Preserve intentional deletions, drafts, named projects and delayed retries. Keep settings and log redaction intact.

## Run the applicable checks

Use the locked environment, FFmpeg and FFprobe. The [workflow](.github/workflows/tests.yml) defines the supported matrix. Use Python 3.11 for the paired Studio checks. Run setup only when needed.

```powershell
uv sync --locked --extra all --extra dev
uv run pytest -q tests/test_web_jobs.py tests/test_web_server.py tests/test_web_rendering.py tests/test_web_worker.py
```

For selection and batch changes include `tests/test_highlights.py`, `tests/test_pipeline.py`, `tests/test_cutter_resume.py`, `tests/test_web_source.py` and `tests/test_web_topics.py` as applicable. For release coverage run `uv run pytest -q`, `uv run python -m compileall -q pivocut hooky tests`, `uv run python -m build` and the platform checks in CI. A skipped integration test supplies no media evidence.

Run the synthetic media suite in a fresh PowerShell session with FFmpeg available.

```powershell
$env:PIVOCUT_MEDIA_SMOKE = '1'
uv run pytest -q tests/test_web_media_smoke.py -m integration --run-integration
```

For Studio UI or response changes also follow the sibling website's `AGENTS.md` for browser tests. Inspect any generated static asset diff before sharing. In a standalone checkout report missing paired coverage explicitly.
