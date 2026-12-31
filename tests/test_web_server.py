import time
import io
import zipfile
import json
import asyncio
import hashlib

import pytest
from unittest.mock import AsyncMock, Mock
from fastapi.testclient import TestClient
from pivocut.web import server
from pivocut.web.server import app, get_web_token

TOKEN = get_web_token()
client = TestClient(app, headers={"X-Pivocut-Token": TOKEN})
unauthed_client = TestClient(app)


@pytest.fixture(autouse=True)
def isolated_studio(tmp_path, monkeypatch):
    """API checks never change user files or start downloads/media jobs."""
    for name, path in {
        "ENV_FILE": tmp_path / ".env",
        "PROJECT_ROOT": tmp_path,
    }.items():
        monkeypatch.setattr(server, name, path)
    monkeypatch.setattr(server.os, "environ", server.os.environ.copy())
    for key in server.DOTENV_KEYS:
        server.os.environ.pop(key, None)
    monkeypatch.setattr(server, "DOTENV_KEYS", set())
    async def fake_start(manager, kind, payload, environment, project_root):
        from uuid import uuid4
        job_id = f"{kind}_{uuid4().hex}"
        job = {"id": job_id, "type": "render_clip" if kind == "render" else kind,
               "status": "running", "progress": 5, "created_at": time.time(),
               "updated_at": time.time(), "logs": [], "log_offset": 0, "request": payload,
               "result": None, "url": payload.get("url", ""), "output_root": environment["OUTPUT_DIR"]}
        manager.jobs[job_id] = job
        return job
    monkeypatch.setattr(server.JobManager, "start", fake_start)
    monkeypatch.setattr(server, "_MANAGER", None)
    monkeypatch.setattr(server, "_STABLE_SETTINGS", {key: "" for key in server._STABLE_SETTINGS})
    for key in ("OUTPUT_DIR", "CHANNELS_FILE", "LINKS_FILE", "STATE_DIR", "IG_SESSION_FILE"):
        server.os.environ.pop(key, None)
    server._JOBS.clear()
    yield
    server._JOBS.clear()


def test_index_endpoint():
    response = unauthed_client.get("/")
    assert response.status_code == 200
    assert "Pivocut Studio" in response.text
    # Verify auth token was injected into HTML
    assert TOKEN in response.text
    # Verify auth cookie is set
    assert response.cookies.get("pivocut_token") == TOKEN


def test_topic_and_caption_edits_survive_validated_job_requests():
    source = "https://example.com/video"
    response = client.post("/api/analyze/start", json={"url": source, "topic": " startup mistakes "})
    job = server._job_manager().jobs[response.json()["job_id"]]
    assert job["request"]["topic"] == "startup mistakes"
    edits = [{"start": 1, "end": 3, "text": "Correct name"}]
    response = client.post("/api/jobs/render_clip", json={"url": source, "start": 1, "end": 10, "caption_edits": edits})
    assert server._job_manager().jobs[response.json()["job_id"]]["request"]["caption_edits"] == edits


def test_batch_export_validates_every_selected_clip_before_launch():
    response = client.post("/api/jobs/batch", json={"url": "https://example.com/video", "clips": [
        {"start": 1, "end": 5, "title": "One"}, {"start": 3, "end": 8, "title": "Two", "crop_x": 0.7},
    ]})
    assert response.status_code == 200
    request = server._job_manager().jobs[response.json()["job_id"]]["request"]
    assert [clip["title"] for clip in request["clips"]] == ["One", "Two"]
    assert request["clips"][1]["crop_x"] == 0.7
    assert client.post("/api/jobs/batch", json={"url": "https://example.com/video", "clips": [
        {"start": 1, "end": 5}, {"start": 8, "end": 3},
    ]}).status_code == 400
    assert client.post("/api/jobs/batch", json={"url": "https://example.com/video", "clips": []}).status_code == 400


def test_batch_resume_relationship_survives_saved_history():
    source = "https://example.com/video"
    manager = server._job_manager()
    original = {"id": "make_original", "type": "make", "status": "failed", "logs": [],
                "request": {"target": source, "style": "gold", "framing": "fit"},
                "result": {"hooks": [{"start": 1, "end": 5}, {"start": 5, "end": 9}]}}
    manager.jobs[original["id"]] = original
    body = {"url": source, "style": "gold", "framing": "fit", "resume_of": original["id"],
            "resume_indices": [1], "clips": [{"start": 5, "end": 9}]}
    response = client.post("/api/jobs/batch", json=body)
    assert response.status_code == 200
    recovery = manager.jobs[response.json()["job_id"]]
    manager._save(original)
    manager._save(recovery)
    restored = server.JobManager(manager.directory).jobs[recovery["id"]]["request"]
    assert restored["resume_of"] == original["id"] and restored["resume_indices"] == [1]
    assert client.post("/api/jobs/batch", json=body).status_code == 409
    recovery["status"] = "failed"
    recovery["result"] = {"clips": [{"index": 0, "status": "completed"}]}
    assert client.post("/api/jobs/batch", json=body).status_code == 409
    assert client.post("/api/jobs/batch", json={**body, "resume_indices": [0]}).status_code == 400
    assert client.post("/api/jobs/batch", json={**body, "resume_indices": [True]}).status_code == 400
    assert client.post("/api/jobs/batch", json={**body, "resume_of": "missing"}).status_code == 400


def test_batch_resume_rechecks_missing_recorded_output_after_restart(tmp_path, monkeypatch):
    manager = server._job_manager()
    root = tmp_path / "original-exports"
    root.mkdir()
    clips = [{"start": index * 5, "end": index * 5 + 5, "title": str(index)} for index in range(3)]
    original = {"id": "batch_missing", "type": "batch", "status": "running", "logs": [],
                "output_root": str(root), "output_files": ["missing.mp4"],
                "request": {"url": "https://example.com/video", "clips": clips},
                "result": {"clips": [{"index": 0, "status": "completed", "output_file": "missing.mp4"},
                                       {"index": 1, "status": "failed"}]}}
    manager._save(original)
    server._MANAGER = server.JobManager(manager.directory)
    response = client.post("/api/jobs/batch", json={"url": original["request"]["url"], "clips": [clips[0]],
                           "resume_of": original["id"], "resume_indices": [0], "replace_missing": True})
    assert response.status_code == 200, response.text
    recovery = server._job_manager().jobs[response.json()["job_id"]]
    assert recovery["output_root"] == str(root)
    assert recovery["request"]["resume_indices"] == [0]
    assert client.post("/api/jobs/batch", json={"url": original["request"]["url"], "clips": [clips[0]],
                       "resume_of": original["id"], "resume_indices": [0], "replace_missing": True}).status_code == 409


@pytest.mark.parametrize("streams,expected", [({"video": 5, "audio": 5}, [0]),
    ({"video": 2, "audio": 5}, []), ({"audio": 5}, []), ({"video": 5}, [])])
def test_recovery_check_validates_each_required_stream(tmp_path, monkeypatch, streams, expected):
    root = tmp_path / "exports"
    root.mkdir()
    (root / "saved.mp4").write_bytes(b"fixture" * 200)
    job = {"id": "batch_streams", "type": "batch", "status": "completed", "logs": [],
           "output_root": str(root), "output_files": ["saved.mp4"],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]},
           "result": {"clips": [{"index": 0, "status": "completed", "output_file": "saved.mp4",
                                  "streams": ["video", "audio"]}]}}
    server._job_manager().jobs[job["id"]] = job
    probe = Mock(return_value=streams)
    monkeypatch.setattr(server, "get_stream_durations", probe)
    response = client.post(f"/api/jobs/{job['id']}/recovery")
    assert response.status_code == 200, response.text
    assert response.json()["completed_indices"] == expected
    assert response.json()["replace_indices"] == ([] if expected else [0])
    assert len(server._job_manager().jobs) == 1
    probe.assert_called_once_with(root / "saved.mp4")


def test_recovery_requires_confirmation_and_blocks_unavailable_storage(tmp_path):
    root = tmp_path / "exports"
    root.mkdir()
    clip = {"start": 0, "end": 5}
    job = {"id": "batch_confirm", "type": "batch", "status": "completed", "logs": [],
           "output_root": str(root), "output_files": ["deleted.mp4"],
           "request": {"url": "https://example.com/video", "clips": [clip]}}
    server._job_manager().jobs[job["id"]] = job
    body = {**job["request"], "resume_of": job["id"], "resume_indices": [0]}
    result = client.post("/api/jobs/batch", json=body)
    assert result.status_code == 409 and "Confirm" in result.json()["detail"]
    root.rmdir()
    assert client.post("/api/jobs/batch", json={**body, "replace_missing": True}).status_code == 409
    assert len(server._job_manager().jobs) == 1


def test_recovery_preserves_nested_recovery_outputs(tmp_path, monkeypatch):
    manager = server._job_manager()
    root = tmp_path / "exports"
    root.mkdir()
    (root / "saved.mp4").write_bytes(b"fixture" * 200)
    def verify_streams(path):
        manager.jobs.setdefault("batch_unrelated", {"id": "batch_unrelated", "request": {}})
        return {"video": 5, "audio": 5}
    monkeypatch.setattr(server, "get_stream_durations", verify_streams)
    clips = [{"start": 0, "end": 5}, {"start": 5, "end": 10}, {"start": 10, "end": 15}]
    original = {"id": "batch_root", "type": "batch", "status": "failed", "logs": [],
                "request": {"url": "https://example.com/video", "clips": clips}}
    child = {"id": "batch_child", "type": "batch", "status": "failed", "logs": [],
             "request": {"url": original["request"]["url"], "clips": [clips[2], clips[0]],
                         "resume_of": original["id"], "resume_indices": [2, 0]}}
    grandchild = {"id": "batch_grandchild", "type": "batch", "status": "completed", "logs": [],
                  "output_root": str(root), "output_files": ["saved.mp4"],
                  "request": {"url": original["request"]["url"], "clips": [clips[0]],
                              "resume_of": child["id"], "resume_indices": [1]}}
    for job in (original, child, grandchild):
        manager.jobs[job["id"]] = job
    response = client.post(f"/api/jobs/{original['id']}/recovery")
    assert response.json() == {"completed_indices": [0], "replace_indices": [], "active": False}
    body = {"url": original["request"]["url"], "clips": [clips[0]],
            "resume_of": original["id"], "resume_indices": [0], "replace_missing": True}
    assert client.post("/api/jobs/batch", json=body).status_code == 409


def test_recovery_finds_a_published_clip_without_its_checkpoint(tmp_path, monkeypatch):
    root = tmp_path / "exports"
    (root / "Video").mkdir(parents=True)
    source = "https://example.com/video"
    job_id = "batch_" + "a" * 32
    identity = hashlib.sha256(f"{source}:0:5".encode()).hexdigest()[:16]
    output = root / "Video" / f"reel_saved_{job_id}_{identity}.mp4"
    output.write_bytes(b"fixture" * 200)
    job = {"id": job_id, "type": "batch", "status": "interrupted", "logs": [],
           "output_root": str(root), "request": {"url": source, "clips": [{"start": 0, "end": 5, "title": "Saved"}]},
           "result": {"clips": []}, "output_files": []}
    server._job_manager().jobs[job_id] = job
    monkeypatch.setattr(server, "get_stream_durations", Mock(return_value={"video": 5, "audio": 5}))
    response = client.post(f"/api/jobs/{job_id}/recovery")
    assert response.status_code == 200
    assert response.json()["completed_indices"] == [0]
    assert output.read_bytes() == b"fixture" * 200


def test_concurrent_batch_retries_start_one_recovery():
    job = {"id": "batch_concurrent", "type": "batch", "status": "interrupted", "logs": [],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]}}
    manager = server._job_manager()
    manager.jobs[job["id"]] = job
    body = json.dumps({**job["request"], "resume_of": job["id"], "resume_indices": [0]}).encode()
    async def submit():
        request = server.Request({"type": "http"}, receive=AsyncMock(return_value={
            "type": "http.request", "body": body, "more_body": False}))
        return await server.render_selected_clips(request)
    async def both():
        return await asyncio.gather(submit(), submit(), return_exceptions=True)
    results = asyncio.run(both())
    assert sum(isinstance(result, dict) and "job_id" in result for result in results) == 1
    assert sum(isinstance(result, server.HTTPException) and result.status_code == 409 for result in results) == 1
    assert len(manager.jobs) == 2


def test_make_recovery_preserves_saved_source_title():
    job = {"id": "make_title", "type": "make", "status": "interrupted", "logs": [],
           "request": {"target": "https://example.com/video", "style": "gold", "framing": "fit"},
           "result": {"video_title": "Original source", "hooks": [{"start": 0, "end": 5, "title": "Moment"}]}}
    manager = server._job_manager()
    manager.jobs[job["id"]] = job
    response = client.post("/api/jobs/batch", json={"url": job["request"]["target"],
        "style": "gold", "framing": "fit", "video_title": "Changed source",
        "resume_of": job["id"], "resume_indices": [0], "clips": job["result"]["hooks"]})
    assert response.status_code == 200, response.text
    assert manager.jobs[response.json()["job_id"]]["request"]["clips"][0]["video_title"] == "Original source"


def test_recovery_blocks_missing_storage_before_scanning_unrecorded_outputs(tmp_path):
    job = {"id": "batch_" + "b" * 32, "type": "batch", "status": "interrupted", "logs": [],
           "output_root": str(tmp_path / "disconnected"), "output_files": [],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]}}
    server._job_manager().jobs[job["id"]] = job
    response = client.post(f"/api/jobs/{job['id']}/recovery")
    assert response.status_code == 409


def test_recovery_keeps_legacy_audio_uncertainty_for_review(tmp_path, monkeypatch):
    (tmp_path / "silent.mp4").write_bytes(b"fixture" * 200)
    job = {"id": "batch_legacy", "type": "batch", "status": "completed", "logs": [],
           "output_root": str(tmp_path), "output_files": ["silent.mp4"],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]}}
    server._job_manager().jobs[job["id"]] = job
    monkeypatch.setattr(server, "get_stream_durations", Mock(return_value={"video": 5}))
    response = client.post(f"/api/jobs/{job['id']}/recovery")
    assert response.status_code == 409
    assert "audio" in response.json()["detail"]
    job["result"] = {"clips": [{"index": 0, "status": "completed", "streams": ["video"]}]}
    assert client.post(f"/api/jobs/{job['id']}/recovery").json()["completed_indices"] == [0]


@pytest.mark.parametrize("filename", ["../outside.mp4", "web_cache/saved.mp4", ".private/saved.mp4", "downloads/saved.mp4"])
def test_recovery_rejects_unsafe_saved_paths_without_probing(tmp_path, monkeypatch, filename):
    job = {"id": "batch_path", "type": "batch", "status": "completed", "logs": [],
           "output_root": str(tmp_path), "output_files": [filename],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]}}
    server._job_manager().jobs[job["id"]] = job
    probe = Mock()
    monkeypatch.setattr(server, "get_stream_durations", probe)
    assert client.post(f"/api/jobs/{job['id']}/recovery").status_code == 409
    probe.assert_not_called()


@pytest.mark.parametrize("failure,code", [(PermissionError("denied"), 409),
    (server.subprocess.TimeoutExpired("ffprobe", 1), 409),
    (server.subprocess.CalledProcessError(1, "ffprobe"), 200), (ValueError("unreadable video"), 200)])
def test_recovery_distinguishes_damaged_media_from_unavailable_probe(tmp_path, monkeypatch, failure, code):
    output = tmp_path / "saved.mp4"
    content = b"fixture" * 200
    output.write_bytes(content)
    job = {"id": "batch_probe", "type": "batch", "status": "completed", "logs": [],
           "output_root": str(tmp_path), "output_files": ["saved.mp4"],
           "request": {"url": "https://example.com/video", "clips": [{"start": 0, "end": 5}]}}
    server._job_manager().jobs[job["id"]] = job
    monkeypatch.setattr(server, "get_stream_durations", Mock(side_effect=failure))
    response = client.post(f"/api/jobs/{job['id']}/recovery")
    assert response.status_code == code, response.text
    if code == 200:
        assert response.json() == {"completed_indices": [], "replace_indices": [0], "active": False}
    assert output.read_bytes() == content


@pytest.mark.parametrize("field,value", [("crop_x", 0.1), ("title", "Changed"),
    ("caption_edits", [{"start": 1, "end": 2, "text": "Different"}]),
    ("caption_track", {"source": [{"start": 1, "end": 2, "text": "Original"}],
                       "cues": [{"start": 1, "end": 2, "text": "Changed"}]})])
def test_batch_resume_rejects_changed_export_edits(field, value):
    clip = {"start": 1, "end": 5, "title": "Original", "crop_x": 0.7}
    job = {"id": "batch_edits", "type": "batch", "status": "failed", "logs": [],
           "request": {"url": "https://example.com/video", "clips": [clip]}}
    server._job_manager().jobs[job["id"]] = job
    response = client.post("/api/jobs/batch", json={"url": job["request"]["url"],
        "resume_of": job["id"], "resume_indices": [0], "clips": [{**clip, field: value}]})
    assert response.status_code == 400


@pytest.mark.parametrize("style", [None, "gold"])
def test_batch_uses_one_settings_snapshot_for_defaults_and_paths(monkeypatch, style):
    manager = server._job_manager()
    server.ENV_FILE.write_text("SUB_STYLE=yellow\nOUTPUT_DIR=exports\n", encoding="utf-8")
    read_settings = Mock(wraps=server._runtime_settings)
    monkeypatch.setattr(server, "_runtime_settings", read_settings)
    body = {"url": "https://example.com/video", "clips": [
        {"start": index, "end": index + 5} for index in range(100)
    ]}
    if style is not None:
        body["style"] = style
    body["clips"][1]["style"] = "clean"
    response = client.post("/api/jobs/batch", json=body)
    assert response.status_code == 200
    job = manager.jobs[response.json()["job_id"]]
    assert job["request"]["clips"][0]["style"] == (style or "yellow")
    assert job["request"]["clips"][1]["style"] == "clean"
    assert job["output_root"] == str(server.PROJECT_ROOT / "exports")
    read_settings.assert_called_once_with()


def test_upload_local_video_keeps_opaque_reference_and_mime(monkeypatch):
    monkeypatch.setattr(server, "probe_video", lambda path: {"duration": 12, "width": 1920, "height": 1080})
    response = client.post("/api/sources", content=b"fixture", headers={"X-Filename": "meeting.webm"})
    assert response.status_code == 200
    data = response.json()
    assert len(data["url"]) == 38 and data["url"].startswith("local:")
    video = client.get(f"/api/sources/{data['id']}/video")
    assert video.status_code == 200 and video.content == b"fixture"
    assert video.headers["content-type"] == "video/webm"
    assert client.post("/api/analyze/start", json={"url": data["url"]}).status_code == 200
    make = client.post("/api/jobs/make", json={"target": data["url"]})
    assert make.status_code == 200
    assert server._job_manager().jobs[make.json()["job_id"]]["request"]["target"] == data["url"]


def test_local_video_deletion_refuses_running_jobs_and_removes_unreferenced_upload():
    from uuid import uuid4
    source_id = uuid4().hex
    folder = server._job_manager().directory.parent / "web_sources" / source_id
    folder.mkdir(parents=True)
    (folder / "source.mp4").write_bytes(b"fixture")
    server._job_manager().jobs["active"] = {"id": "active", "status": "running", "request": {"url": "local:" + source_id}}
    assert client.delete(f"/api/sources/{source_id}").status_code == 409
    server._job_manager().jobs.clear()
    response = client.delete(f"/api/sources/{source_id}")
    assert response.status_code == 200 and not folder.exists()


@pytest.mark.parametrize("filename,mime", [("narration.mp3", "audio/"), ("interview.MP4", "video/mp4")])
def test_uploaded_audio_track_keeps_opaque_reference_and_playable_mime(monkeypatch, filename, mime):
    monkeypatch.setattr(server, "probe_audio", lambda path: {"duration": 8, "kind": "audio"})
    response = client.post("/api/sources?kind=audio", content=b"fixture audio",
                           headers={"X-Filename": filename})
    assert response.status_code == 200
    source = response.json()
    assert source["kind"] == "audio" and source["url"].startswith("local:")
    audio = client.get(f"/api/sources/{source['id']}/video")
    assert audio.status_code == 200 and audio.content == b"fixture audio"
    assert audio.headers["content-type"].startswith(mime)
    assert client.post("/api/sources", content=b"fixture", headers={"X-Filename": "sound.mp3"}).status_code == 400


def test_audio_track_rejects_silent_video_and_removes_the_upload(monkeypatch):
    monkeypatch.setattr("pivocut.web.sources.probe_media", lambda path: {"streams": [{"codec_type": "video"}]})
    response = client.post("/api/sources?kind=audio", content=b"fixture", headers={"X-Filename": "silent.mp4"})
    assert response.status_code == 400 and "audio" in response.json()["detail"]
    assert not list((server._job_manager().directory.parent / "web_sources").iterdir())


@pytest.mark.parametrize("owner", ["job", "project"])
def test_deleting_composition_source_preserves_referenced_media(owner):
    from uuid import uuid4
    source_id = uuid4().hex
    root = server._job_manager().directory.parent
    folder = root / "web_sources" / source_id
    folder.mkdir(parents=True)
    (folder / "source.mp4").write_bytes(b"fixture")
    effects = {"tracks": [{"source": "local:" + source_id}]}
    if owner == "job":
        server._job_manager().jobs["layers"] = {"status": "running", "request": {"clips": [{"effects": effects}]}}
    else:
        projects = root / "web_projects"
        projects.mkdir(parents=True)
        (projects / "fixture.json").write_text(json.dumps({"studio": {"hooks": [{"effects": effects}]}}), encoding="utf-8")
    assert client.delete(f"/api/sources/{source_id}").status_code == 409
    assert (folder / "source.mp4").read_bytes() == b"fixture"


def test_caption_download_uses_reordered_sequence_timing():
    payload = {"start": 0, "end": 1, "cues": [{"start": 10, "end": 12, "text": "First"},
                                                   {"start": 20, "end": 22, "text": "Second"}],
               "effects": {"segments": [{"start": 20, "end": 22}, {"start": 10, "end": 12}]}}
    response = client.post("/api/captions/export", json=payload)
    assert response.status_code == 200
    assert "00:00:00,000 --> 00:00:02,000\r\nSecond" in response.text
    assert "00:00:02,000 --> 00:00:04,000\r\nFirst" in response.text


def test_caption_download_limits_source_cues_before_repeating_cuts():
    cues = [{"start": i, "end": i + 1, "text": f"Line {i}"} for i in range(101)]
    payload = {"start": 0, "end": 1, "cues": cues,
               "effects": {"segments": [{"start": 0, "end": 101}] * 2}}
    response = client.post("/api/captions/export", json=payload)
    assert response.status_code == 200
    assert response.text.endswith("202\r\n00:03:21,000 --> 00:03:22,000\r\nLine 100\r\n\r\n")
    payload["cues"] = cues + [{"start": i, "end": i + 1, "text": "Extra"} for i in range(101, 201)]
    assert client.post("/api/captions/export", json=payload).status_code == 400


def test_caption_download_keeps_distinct_cues_clipped_to_the_same_cut():
    payload = {"start": 0, "end": 1, "cues": [{"start": 1, "end": 5, "text": "First"},
                                              {"start": 2, "end": 6, "text": "Second"}],
               "effects": {"segments": [{"start": 3, "end": 4}]}}
    response = client.post("/api/captions/export", json=payload)
    assert response.status_code == 200
    assert response.text.count("00:00:00,000 --> 00:00:01,000") == 2
    assert "First" in response.text and "Second" in response.text


def test_draft_composition_bounds_layers_and_sequence_without_mutating_final_settings():
    payload = {"url": "https://example.com/video", "start": 0, "end": 30,
               "effects": {"segments": [{"start": 20, "end": 28}, {"start": 1, "end": 9}],
                           "overlays": [{"text": "Later", "start": 11, "end": 14}]}}
    response = client.post("/api/jobs/draft", json=payload)
    assert response.status_code == 200
    saved = server._job_manager().jobs[response.json()["job_id"]]["request"]
    assert saved["effects"]["segments"] == [{"start": 20, "end": 28}, {"start": 1, "end": 3}]
    assert saved["effects"]["overlays"] == []
    assert payload["effects"]["overlays"][0]["start"] == 11


def test_composition_source_ranges_and_layer_bounds_are_validated_before_job_start():
    payload = {"url": "https://example.com/video", "start": 0, "end": 2,
               "effects": {"overlays": [{"text": "Late", "start": 1, "end": 3}]}}
    response = client.post("/api/jobs/render_clip", json=payload)
    assert response.status_code == 400 and "beyond" in response.text
    payload["effects"] = {"tracks": [{"start": 0, "end": 1, "source": "local:" + "a" * 32}]}
    response = client.post("/api/jobs/render_clip", json=payload)
    assert response.status_code == 400 and "unavailable" in response.text


def test_deleting_project_removes_saved_snapshot(project_payload):
    saved = client.post("/api/projects", json=project_payload)
    assert saved.status_code == 200
    project_id = saved.json()["id"]
    assert client.delete(f"/api/projects/{project_id}").json() == {"deleted": True}
    assert client.get(f"/api/projects/{project_id}").status_code == 404


@pytest.mark.parametrize("topic", [None, [], "x" * 501, "null\0byte"])
def test_invalid_topic_never_launches_a_worker(topic):
    response = client.post("/api/analyze/start", json={"url": "https://example.com/video", "topic": topic})
    assert response.status_code == 400
    assert not server._job_manager().jobs


@pytest.mark.parametrize("edits", [None, [{"start": True, "end": 2, "text": "x"}], [{"start": 1, "end": 3, "text": ""}]])
def test_invalid_caption_edits_never_launch_a_worker(edits):
    response = client.post("/api/jobs/render_clip", json={"url": "https://example.com/video", "start": 1, "end": 10, "caption_edits": edits})
    assert response.status_code == 400
    assert not server._job_manager().jobs


def test_index_assets_are_served_locally():
    import re
    fresh_client = TestClient(app)
    index = fresh_client.get("/")
    assets = set(re.findall(r'(?:src|href)="(/static/[^\"]+)"', index.text))
    assert "/static/studio.js" in assets
    assert "/static/projects.js" in assets
    assert {"/static/favicon.svg", "/static/apple-touch-icon.png"} <= assets
    studio_css = fresh_client.get("/static/studio.css").text
    assets.update(re.findall(r"url\(['\"]?(/static/[^)'\"]+)", studio_css))
    assert {"/static/brand-wordmark.svg", "/static/brand-wordmark-light.svg"} <= assets
    for asset in assets:
        response = fresh_client.get(asset)
        assert response.status_code == 200, asset
        assert response.content
    fonts = re.findall(r"url\(['\"]?([^)'\"]+)", fresh_client.get("/static/brand.css").text)
    assert "system-ui" in fresh_client.get("/static/brand.css").text
    for font in fonts:
        assert fresh_client.get(font if font.startswith("/") else "/static/" + font).status_code == 200


def test_studio_script_compression_preserves_the_served_source():
    plain = client.get("/static/studio.js", headers={"Accept-Encoding": "identity"})
    compressed = client.get("/static/studio.js", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers.get("content-encoding") == "gzip"
    assert "content-encoding" not in plain.headers
    assert compressed.content == plain.content == (server.STATIC_DIR / "studio.js").read_bytes()


@pytest.mark.parametrize("path", ["/", "/static/studio.js", "/api/channels"])
@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example", "[::1].evil.example", "[::1", "", "localhost:bad"])
def test_every_route_rejects_foreign_or_malformed_hosts(path, host):
    response = client.get(path, headers={"Host": host})
    assert response.status_code == 403


@pytest.mark.parametrize("host", ["LOCALHOST:8000", "127.0.0.1", "127.0.0.1:8000", "[::1]:8000", "[::1]"])
def test_loopback_host_variants_are_allowed(host):
    assert client.get("/static/studio.js", headers={"Host": host}).status_code == 200


def test_static_mount_does_not_expose_project_files():
    for path in ["/static/missing.js", "/static/%2e%2e/server.py", "/static/%2e%2e/%2e%2e/%2e%2e/.env"]:
        assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/api/channels", "/api/jobs/missing", "/api/outputs/missing.mp4"])
def test_static_access_does_not_bypass_api_auth(path):
    fresh_client = TestClient(app)
    assert fresh_client.get("/static/studio.js").status_code == 200
    assert fresh_client.get(path).status_code == 401


def test_token_auth_enforcement():
    fresh_client = TestClient(app)
    # Without token -> 401
    res = fresh_client.get("/api/doctor")
    assert res.status_code == 401
    assert "Unauthorized" in res.json().get("detail", "")

    # With invalid token -> 401
    bad_res = fresh_client.get("/api/doctor", headers={"X-Pivocut-Token": "invalid_bad_token"})
    assert bad_res.status_code == 401

    # With valid token query param -> 200
    query_res = fresh_client.get(f"/api/doctor?token={TOKEN}")
    assert query_res.status_code == 200

    # With valid token header -> 200
    good_res = client.get("/api/doctor")
    assert good_res.status_code == 200

    # With valid token cookie -> 200
    cookie_client = TestClient(app, cookies={"pivocut_token": TOKEN})
    cookie_res = cookie_client.get("/api/doctor")
    assert cookie_res.status_code == 200


def test_doctor_endpoint():
    response = client.get("/api/doctor")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "online"
    assert "checks" in data
    assert "gpu" in data


def test_channels_endpoint():
    response = client.get("/api/channels")
    assert response.status_code == 200
    data = response.json()
    assert "channels" in data


def test_download_all_keeps_finished_clips_and_cleans_archive(monkeypatch):
    current = server.PROJECT_ROOT / "output"
    old = server.PROJECT_ROOT / "old-output"
    for root in (current, old):
        (root / "session").mkdir(parents=True)
        (root / "session/reel.mp4").write_bytes(b"video" * 400)
        (root / "session/reel.tmp.mp4").write_bytes(b"unfinished" * 400)
        (root / "session/snippet_source.mp4").write_bytes(b"source" * 400)
    server._job_manager().jobs["saved"] = {"id": "saved", "output_root": str(old), "output_file": "session/reel.mp4"}
    temporary = server.tempfile.NamedTemporaryFile
    created = []
    def track_archive(**kwargs):
        file = temporary(dir=server.PROJECT_ROOT, **kwargs)
        created.append(file.name)
        return file
    monkeypatch.setattr(server.tempfile, "NamedTemporaryFile", track_archive)
    assert TestClient(app).get("/api/outputs/download-all").status_code == 401
    response = client.get("/api/outputs/download-all")
    assert response.status_code == 200
    assert 'filename="pivocut-clips.zip"' in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        assert bundle.namelist() == ["output-1/session/reel.mp4", "output-2/session/reel.mp4"]
        assert all(bundle.read(name) == b"video" * 400 for name in bundle.namelist())
    assert created and not any(server.Path(path).exists() for path in created)
    monkeypatch.setattr(server.zipfile.ZipFile, "write", Mock(side_effect=OSError("Disk full")))
    with pytest.raises(OSError, match="Disk full"):
        client.get("/api/outputs/download-all")
    assert not any(server.Path(path).exists() for path in created)


def test_output_folder_only_opens_trusted_current_or_historical_clips(monkeypatch):
    root = server.PROJECT_ROOT / "previous"
    (root / "session").mkdir(parents=True)
    (root / "session/reel.mp4").write_bytes(b"video" * 400)
    server._job_manager().jobs["saved"] = {"id": "saved", "output_root": str(root), "output_file": "session/reel.mp4"}
    opener = Mock(return_value=True)
    monkeypatch.setattr(server, "open_path", opener)
    endpoint = "/api/outputs/open-folder"
    assert TestClient(app).post(endpoint).status_code == 401
    assert client.post(endpoint, params={"job_id": "saved", "filepath": "session/reel.mp4"}).status_code == 200
    opener.assert_called_once_with(root / "session")
    for filepath in ("../outside.mp4", str(server.PROJECT_ROOT / "outside.mp4"), "session/reel.tmp.mp4", ".env"):
        assert client.post(endpoint, params={"job_id": "saved", "filepath": filepath}).status_code == 404
    assert opener.call_count == 1
    assert client.post(endpoint, params={"job_id": "missing"}).status_code == 404
    opener.return_value = False
    assert client.post(endpoint, params={"job_id": "saved"}).status_code == 500


def test_download_all_empty_gallery():
    assert client.get("/api/outputs/download-all").status_code == 404


def test_env_roundtrip():
    res = client.get("/api/env")
    assert res.status_code == 200
    initial = res.json()
    assert "raw" in initial
    assert "values" in initial

    test_key = "PIVOCUT_TEST_VAR"
    test_val = "verified_12345"
    payload = {"values": {test_key: test_val}}
    save_res = client.post("/api/env", json=payload)
    assert save_res.status_code == 200

    res2 = client.get("/api/env")
    assert res2.status_code == 200
    assert res2.json()["values"].get(test_key) == test_val


def test_render_validation():
    # Empty url -> 400
    res1 = client.post("/api/jobs/render_clip", json={"url": ""})
    assert res1.status_code == 400

    # Malicious or flag url -> 400
    res_flag = client.post("/api/jobs/render_clip", json={"url": "--exec rm -rf /"})
    assert res_flag.status_code == 400

    # Invalid timestamps: end <= start -> 400
    res_time = client.post("/api/jobs/render_clip", json={
        "url": "https://www.youtube.com/watch?v=EDCwQe7P8T0",
        "start": 50,
        "end": 20,
    })
    assert res_time.status_code == 400

    # Valid render job -> 200
    res_ok = client.post("/api/render", json={
        "url": "https://www.youtube.com/watch?v=EDCwQe7P8T0",
        "start": 10,
        "end": 20,
    })
    assert res_ok.status_code == 200
    assert "job_id" in res_ok.json()


def test_make_target_validation():
    # Injection attempt in target with leading '-' -> 400
    res_bad = client.post("/api/make", json={"target": "--custom-malicious-arg"})
    assert res_bad.status_code == 400


def test_cors_and_json_content_type():
    # 1. Foreign origin should not receive Access-Control-Allow-Origin
    res_cors = client.get("/api/env", headers={"Origin": "http://evil.example"})
    assert res_cors.headers.get("access-control-allow-origin") is None or res_cors.headers.get("access-control-allow-origin") != "http://evil.example"

    # 2. Local origin should be accepted
    res_local = client.get("/api/env", headers={"Origin": "http://localhost:8000"})
    assert res_local.headers.get("access-control-allow-origin") == "http://localhost:8000"

    # 3. Simple text/plain post without json content-type must be rejected with 415
    res_bad_ct = client.post("/api/env", content="RAW_TEST=1", headers={"Content-Type": "text/plain"})
    assert res_bad_ct.status_code == 415


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://localhost.evil.example", "http://[::1].evil.example"])
def test_foreign_origin_cannot_mutate_sources_even_with_cookie_auth(origin):
    cookies = TestClient(app, cookies={"pivocut_token": TOKEN})
    response = cookies.post("/api/channels", json={"channels": ["@unwanted"]}, headers={"Origin": origin})
    assert response.status_code == 403
    assert not server._configured_path("CHANNELS_FILE").exists()


def test_ipv6_loopback_origin_matches_allowed_host():
    response = client.get("/api/env", headers={"Origin": "http://[::1]:8000"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://[::1]:8000"



def test_outputs_foldering_and_security():
    root = server._configured_path("OUTPUT_DIR")
    for relative in ("session/reel.mp4", "session/snippet_source.mp4", "session/reel.tmp.mp4",
                     "web_cache/cached.mp4", "downloads/source.mp4", ".cache/hidden.mp4", "session/.hidden.mp4"):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video" * 400)
    response = client.get("/api/outputs")
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert [item["rel_path"] for item in data["files"]] == ["session/reel.mp4"]
    assert data["folders"][0]["name"] == "session"
    assert data["folders"][0]["count"] == 1
    assert client.get(data["files"][0]["url"]).content == b"video" * 400
    assert client.get("/api/outputs/../../pyproject.toml").status_code in (403, 404)


@pytest.mark.parametrize("field,path_name", [("channels", "CHANNELS_FILE"), ("links", "LINKS_FILE")])
@pytest.mark.parametrize("payload", [{}, [], None, {"wrong": []}, "invalid"])
def test_source_list_invalid_payload_preserves_file(field, path_name, payload):
    path = server._configured_path(path_name)
    path.write_text("original\n", encoding="utf-8")
    response = client.post(f"/api/{field}", content=server.json.dumps(payload), headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert path.read_text(encoding="utf-8") == "original\n"


@pytest.mark.parametrize("field,path_name", [("channels", "CHANNELS_FILE"), ("links", "LINKS_FILE")])
@pytest.mark.parametrize("value", ["not-a-list", [None], [42], ["first\nsecond"], ["first\rsecond"], ["nul\0"]])
def test_source_list_rejects_invalid_lines(field, path_name, value):
    path = server._configured_path(path_name)
    path.write_text("original\n", encoding="utf-8")
    response = client.post(f"/api/{field}", json={field: value})
    assert response.status_code == 400
    assert path.read_text(encoding="utf-8") == "original\n"


@pytest.mark.parametrize("field,path_name", [("channels", "CHANNELS_FILE"), ("links", "LINKS_FILE")])
def test_source_list_save_creates_parent_and_can_clear(field, path_name, tmp_path):
    path = tmp_path / "nested" / f"{field}.txt"
    server.os.environ[path_name] = str(path)
    response = client.post(f"/api/{field}", json={field: [" @creator ", "", "  ", "second"]})
    assert response.json() == {"status": "saved", "count": 2}
    assert path.read_text(encoding="utf-8") == "@creator\nsecond\n"
    assert client.post(f"/api/{field}", json={field: []}).status_code == 200
    assert path.read_text(encoding="utf-8") == ""


def test_source_list_failed_replace_preserves_previous_file(monkeypatch):
    path = server._configured_path("CHANNELS_FILE")
    path.write_text("original\n", encoding="utf-8")
    def fail_replace(*args):
        raise OSError("Simulated disk failure")
    monkeypatch.setattr(server.Path, "replace", fail_replace)
    with pytest.raises(OSError):
        server._write_source_lines(path, ["replacement"])
    assert path.read_text(encoding="utf-8") == "original\n"
    assert list(path.parent.glob("*.tmp")) == []


@pytest.mark.parametrize("field,value", [("start", "nan"), ("end", "nan"), ("end", "inf"), ("start", "-inf")])
def test_render_rejects_nonfinite_timestamps(field, value):
    payload = {"url": "https://www.youtube.com/watch?v=EDCwQe7P8T0", "start": 10, "end": 20, field: value}
    assert client.post("/api/render", json=payload).status_code == 400
    assert not server._JOBS


@pytest.mark.parametrize("endpoint", ["/api/analyze/start", "/api/analyze", "/api/render"])
@pytest.mark.parametrize("url", [None, 123, [], "--exec something", "file:///tmp/movie.mp4"])
def test_analysis_and_render_reject_invalid_urls(endpoint, url):
    assert client.post(endpoint, json={"url": url}).status_code == 400
    assert not server._JOBS


def test_malformed_json_is_rejected_without_changes():
    assert client.post("/api/channels", content="{", headers={"Content-Type": "application/json"}).status_code == 400
    assert not server._configured_path("CHANNELS_FILE").exists()


JOB_ENDPOINTS = ["/api/render", "/api/make"]


@pytest.mark.parametrize("endpoint,kind", [
    ("/api/jobs/render", "render"), ("/api/jobs/render_clip", "render"),
    ("/api/jobs/make", "make"),
])
def test_job_aliases_validate_and_dispatch_to_the_same_workflow(endpoint, kind, monkeypatch):
    launch = AsyncMock(return_value={"job_id": "alias-job", "status": "started"})
    monkeypatch.setattr(server, "_launch", launch)
    payload = {"url": "https://example.com/video", "target": "https://example.com/video", "start": 1, "end": 10}
    assert client.post(endpoint, json={**payload, "style": []}).status_code == 400
    launch.assert_not_called()
    assert client.post(endpoint, json=payload).json()["job_id"] == "alias-job"
    assert launch.call_args.args[0] == kind
    assert launch.call_args.args[1]["style"] == "gold"



@pytest.mark.parametrize("endpoint", JOB_ENDPOINTS)
@pytest.mark.parametrize("body", ["{", "[]", "null", "42", '"text"'])
def test_job_body_must_be_a_json_object(endpoint, body):
    response = client.post(endpoint, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert not server._JOBS
    assert not (server.PROJECT_ROOT / ".hooky-state").exists()


@pytest.mark.parametrize("endpoint", JOB_ENDPOINTS)
@pytest.mark.parametrize("field,value", [
    ("style", None), ("style", []), ("style", 123), ("style", "unknown"), ("style", ""),
    ("framing", None), ("framing", {}), ("framing", True), ("framing", "unknown"),
])
def test_job_options_are_validated_before_start(endpoint, field, value):
    payload = {"url": "https://example.com/video", "target": "https://example.com/video", "start": 0, "end": 10, field: value}
    assert client.post(endpoint, json=payload).status_code == 400
    assert not server._JOBS
    assert not (server.PROJECT_ROOT / ".hooky-state").exists()


@pytest.mark.parametrize("field", ["title", "video_title", "source_title"])
@pytest.mark.parametrize("value", [None, [], 123, True, "null\0title"])
def test_render_title_types_are_validated_before_launch(field, value, monkeypatch):
    launch = AsyncMock()
    monkeypatch.setattr(server, "_launch", launch)
    payload = {"url": "https://example.com/video", "start": 0, "end": 10, "video_title": "Video", field: value}
    assert client.post("/api/render", json=payload).status_code == 400
    launch.assert_not_called()
    assert not server._JOBS


@pytest.mark.parametrize("field,value", [("start", True), ("end", False), ("start", None), ("end", []), ("end", 10 ** 400)])
def test_render_invalid_numeric_timestamps_do_not_launch_jobs(field, value):
    payload = {"url": "https://example.com/video", "start": 0, "end": 10, field: value}
    assert client.post("/api/render", json=payload).status_code == 400
    assert not server._JOBS


@pytest.mark.parametrize("field", ["target", "url"])
@pytest.mark.parametrize("value", [None, 123, [], {}, True, "https://", "https://example.com/\nsecond", "https://example.com/\0"])
def test_make_invalid_source_does_not_launch_jobs_or_write_target_file(field, value):
    assert client.post("/api/make", json={field: value}).status_code == 400
    assert not server._JOBS
    assert not (server.PROJECT_ROOT / ".hooky-state").exists()


@pytest.mark.parametrize("body", [
    {"raw": 'BAD="unclosed'}, {"raw": "not a setting"}, {"values": {"FFMPEG_THREADS": "nan"}},
    {"values": {"QUEUE_MIN_GAP_MINUTES": "inf"}}, {"values": {"MAKE_COVERS": "maybe"}},
    {"values": {"SUB_STYLE": "fake"}}, {"values": {"IG_PASSWORD": None}},
    {"values": {"VALID_KEY": "line\nbreak"}}, {"values": {"0INVALID": "bad"}},
    {"values": {"CHANNEL_BACKLOG_MAX": ""}}, {"values": {"SOURCE_LONG_THRESHOLD_MINUTES": ""}},
])
def test_invalid_settings_preserve_file(body):
    server.ENV_FILE.write_text("CUSTOM_EXTENSION=unchanged\n", encoding="utf-8")
    before = server.ENV_FILE.read_bytes()
    response = client.post("/api/env", json=body)
    assert response.status_code == 400
    assert server.ENV_FILE.read_bytes() == before


def test_settings_preview_and_mixed_draft_preserve_new_secret_clear_and_extensions():
    server.ENV_FILE.write_text("IG_PASSWORD=old-secret\nGEMINI_API_KEY=old-key\n", encoding="utf-8")
    body = {"draft": [
        {"raw": "IG_PASSWORD=new-secret\nGEMINI_API_KEY=new-key\nCUSTOM=first\n"},
        {"values": {"IG_PASSWORD": server.MASK, "QUALITY": "high"}},
        {"raw": f"IG_PASSWORD={server.MASK}\nGEMINI_API_KEY={server.MASK}\nCUSTOM=second\n"},
        {"values": {"GEMINI_API_KEY": "", "SUB_STYLE": "gold"}},
    ]}
    preview = client.post("/api/env/preview", json=body)
    assert preview.status_code == 200
    assert preview.json()["values"]["IG_PASSWORD"] == server.MASK
    assert "new-secret" not in preview.text
    assert "new-key" not in preview.text
    assert "old-secret" in server.ENV_FILE.read_text(encoding="utf-8")
    saved = client.post("/api/env", json=body)
    assert saved.status_code == 200
    actual = server.parse_dotenv(server.ENV_FILE.read_text(encoding="utf-8"))
    assert actual == {"IG_PASSWORD": "new-secret", "GEMINI_API_KEY": "", "CUSTOM": "second", "SUB_STYLE": "gold"}
    assert "new-secret" not in saved.text
    prior = server.ENV_FILE.read_bytes()
    body["draft"].append({"raw": 'BAD="invalid'})
    assert client.post("/api/env", json=body).status_code == 400
    assert server.ENV_FILE.read_bytes() == prior


def test_settings_exact_masks_all_credentials_and_no_parent_environment_mutation():
    values = {key: f"private-{key}" for key in server.SECRET_KEYS}
    server.ENV_FILE.write_text(server.dump_dotenv(values), encoding="utf-8")
    environment = server.os.environ.copy()
    sanitized = client.get("/api/env").json()
    assert all(sanitized["values"][key] == server.MASK for key in values)
    assert client.post("/api/env", json={"raw": sanitized["raw"]}).status_code == 200
    assert server.parse_dotenv(server.ENV_FILE.read_text(encoding="utf-8")) == values
    assert client.post("/api/env", json={"values": {"IG_PASSWORD": "••new-real-secret", "IG_2FA_CODE": ""}}).status_code == 200
    parsed = server.parse_dotenv(server.ENV_FILE.read_text(encoding="utf-8"))
    assert parsed["IG_PASSWORD"] == "••new-real-secret" and parsed["IG_2FA_CODE"] == ""
    assert server.os.environ == environment


def test_deleted_file_paths_restore_original_defaults(monkeypatch):
    old = server.PROJECT_ROOT / "old-output"
    monkeypatch.setattr(server, "DOTENV_KEYS", {"OUTPUT_DIR", "CHANNELS_FILE", "LINKS_FILE"})
    server.os.environ["OUTPUT_DIR"] = str(old)
    server.ENV_FILE.write_text(f"OUTPUT_DIR={old}\nCHANNELS_FILE=old-channels.txt\nLINKS_FILE=old-links.txt\n", encoding="utf-8")
    assert server._configured_path("OUTPUT_DIR") == old
    assert client.post("/api/env", json={"raw": "CUSTOM=kept\n"}).status_code == 200
    assert server._configured_path("OUTPUT_DIR") == server.PROJECT_ROOT / "output"
    assert server._configured_path("CHANNELS_FILE") == server.PROJECT_ROOT / "channels.txt"
    assert server._configured_path("LINKS_FILE") == server.PROJECT_ROOT / "links.txt"


def test_prior_output_root_remains_streamable_after_settings_change():
    old = server.PROJECT_ROOT / "old-output"
    old.mkdir()
    output = old / "reel.mp4"
    output.write_bytes(b"test-video" * 300)
    manager = server._job_manager()
    manager.jobs["render_saved"] = {"id": "render_saved", "status": "completed", "created_at": 1,
                                    "output_root": str(old), "output_file": "reel.mp4", "logs": []}
    assert client.post("/api/env", json={"values": {"OUTPUT_DIR": "new-output"}}).status_code == 200
    response = client.get("/api/jobs/render_saved")
    assert "output_root" not in response.json()
    assert client.get(response.json()["output_url"]).content == output.read_bytes()
    assert client.get("/api/outputs/reel.mp4").status_code == 404
    assert client.get("/api/outputs/.env?job_id=render_saved").status_code == 404
    assert client.get("/api/outputs/*.mp4?job_id=render_saved").status_code == 404


def test_settings_atomic_replace_failure_preserves_file_and_environment(monkeypatch):
    from pivocut.setup import storage
    server.ENV_FILE.write_text("CUSTOM=original\n", encoding="utf-8")
    environment = server.os.environ.copy()
    def fail_replace(*args):
        raise OSError("Simulated disk failure")
    monkeypatch.setattr(storage.os, "replace", fail_replace)
    response = client.post("/api/env", json={"values": {"CUSTOM": "changed"}})
    assert response.status_code == 500
    assert server.ENV_FILE.read_text(encoding="utf-8") == "CUSTOM=original\n"
    assert server.os.environ == environment
    assert list(server.ENV_FILE.parent.glob("*.tmp")) == []


def test_unchanged_generated_web_token_does_not_request_restart(monkeypatch):
    monkeypatch.setattr(server, "DOTENV_KEYS", set())
    server.os.environ["PIVOCUT_WEB_TOKEN"] = "generated-token"
    monkeypatch.setattr(server, "_STABLE_SETTINGS", {"STATE_DIR": "", "PIVOCUT_WEB_TOKEN": "generated-token", "IG_SESSION_FILE": ""})
    response = client.post("/api/env", json={"values": {"CUSTOM": "new"}})
    assert response.status_code == 200
    assert response.json()["restart_required"] == []
    changed = client.post("/api/env", json={"values": {"PIVOCUT_WEB_TOKEN": "new-token"}})
    assert changed.json()["restart_required"] == ["PIVOCUT_WEB_TOKEN"]


@pytest.mark.parametrize("key,value", [
    ("AUTO_CLIP_DENSITY_MINUTES", "nan"), ("AUTO_CLIP_DENSITY_MINUTES", "inf"),
    ("AUTO_CLIP_DENSITY_MINUTES", "0"), ("AUTO_CLIP_DENSITY_MINUTES", "-1"),
    ("AUTO_MAX_CLIPS", "broken"), ("AUTO_MAX_CLIPS", "0"),
    ("AUTO_CANDIDATES_PER_CHUNK", "-1"), ("AUTO_CANDIDATES_PER_CHUNK", "1.5"),
    ("PARTS_TARGET_SECONDS", "broken"), ("PARTS_TARGET_SECONDS", "nan"),
    ("PARTS_TARGET_SECONDS", "0.99"), ("PARTS_TARGET_SECONDS", "90.01"),
    ("PARTS_TARGET_SECONDS", ""), ("PARTS_MODE", "invalid"),
    ("PARTS_BACKGROUND", "invalid"), ("PARTS_BACKGROUND", ""),
    ("X264_PRESET", "invalid"), ("X264_PRESET", ""),
    ("SUB_FONT_SIZE", "broken"), ("SUB_FONT_SIZE", "-1"),
    ("SUB_MAX_WORDS", "-1"), ("SUB_MAX_WORDS", "2.5"),
])
@pytest.mark.parametrize("mode", ["raw", "form", "draft"])
def test_known_pipeline_settings_reject_before_any_write_or_job(key, value, mode, monkeypatch):
    server.ENV_FILE.write_bytes(b"# Keep original bytes\r\nCUSTOM_EXTENSION=original\r\n")
    before = server.ENV_FILE.read_bytes()
    launch = Mock(side_effect=AssertionError("Settings validation must not launch a worker"))
    monkeypatch.setattr(server.JobManager, "start", launch)
    values = {key: value}
    if mode == "raw":
        body = {"raw": server.dump_dotenv(values)}
    elif mode == "form":
        body = {"values": values}
    else:
        body = {"draft": [{"values": {"CUSTOM_EXTENSION": "first change"}},
                          {"raw": "CUSTOM_EXTENSION=second change\n"}, {"values": values}]}
    response = client.post("/api/env", json=body)
    assert response.status_code == 400
    assert key in response.json()["detail"]
    assert server.ENV_FILE.read_bytes() == before
    assert not server._JOBS
    launch.assert_not_called()


@pytest.mark.parametrize("mode", ["raw", "form", "draft"])
def test_supported_pipeline_settings_and_extensions_roundtrip(mode):
    values = {
        "AUTO_MAX_CLIPS": "", "AUTO_CANDIDATES_PER_CHUNK": "21", "AUTO_CLIP_DENSITY_MINUTES": "1.5",
        "PARTS_TARGET_SECONDS": "90", "PARTS_MODE": " NUMBER-ONLY ", "PARTS_BACKGROUND": " Plain ",
        "X264_PRESET": " VERYSLOW ", "SUB_FONT_SIZE": "0", "SUB_MAX_WORDS": "",
        "CHANNEL_BACKLOG_MAX": "0", "CHANNEL_SCAN_MAX": "0", "GEMINI_MIN_INTERVAL_SECONDS": "0",
        "SOURCE_MAX_HEIGHT": "", "QUALITY": " maximum ", "SUB_STYLE": " TITANIUM ",
        "GEMINI_MODEL": "custom future gemini model", "WHISPER_MODEL": "Systran/faster-whisper-large-v3",
        "CUSTOM_EXTENSION": "Keep # literal and spaces",
    }
    body = {"raw": server.dump_dotenv(values)} if mode == "raw" else {"values": values}
    if mode == "draft":
        body = {"draft": [{"raw": "CUSTOM_EXTENSION=first\n"}, {"values": values}]}
    response = client.post("/api/env", json=body)
    assert response.status_code == 200
    assert response.json()["values"] == values
    assert server.parse_dotenv(server.ENV_FILE.read_text(encoding="utf-8")) == values


def test_bom_settings_file_and_raw_api_input_work_with_shared_parser():
    server.ENV_FILE.write_bytes("\ufeffSUB_STYLE=gold\r\nCUSTOM_EXTENSION=original\r\n".encode("utf-8"))
    loaded = client.get("/api/env")
    assert loaded.status_code == 200
    assert loaded.json()["values"] == {"SUB_STYLE": "gold", "CUSTOM_EXTENSION": "original"}
    saved = client.post("/api/env", json={"raw": "\ufeffSUB_STYLE=clean\r\nCUSTOM_EXTENSION=changed\r\n"})
    assert saved.status_code == 200
    assert saved.json()["values"] == {"SUB_STYLE": "clean", "CUSTOM_EXTENSION": "changed"}
    assert not server.ENV_FILE.read_bytes().startswith(b"\xef\xbb\xbf")


@pytest.mark.parametrize("endpoint", ["/api/render", "/api/jobs/render_clip", "/api/make", "/api/jobs/make"])
@pytest.mark.parametrize("saved_style", ["", "   "])
def test_omitted_job_style_uses_default_after_saved_blank_normalization(endpoint, saved_style):
    saved = client.post("/api/env", json={"values": {"SUB_STYLE": saved_style}})
    assert saved.status_code == 200
    payload = {"url": "https://example.com/video", "start": 0, "end": 10}
    if endpoint.endswith("make"):
        payload = {"target": payload["url"]}
    started = client.post(endpoint, json=payload)
    assert started.status_code == 200
    job = server._JOBS[started.json()["job_id"]]
    assert job["request"]["style"] == "gold"


@pytest.fixture
def project_payload():
    return {"name": "Founder interview", "studio": {
        "url": "https://example.com/video", "topic": "founder advice", "video_title": "Our first company",
        "selected_hook": "hook_1", "framing": "fit", "subtitle": "clean", "hooks": [{
            "id": "hook_1", "title": "Ask customers", "start": 1.5, "end": 12.5,
            "cues": [{"start": 1, "end": 5, "text": "Original name"}],
            "caption_edits": [{"start": 1, "end": 5, "text": "Corrected name"}],
        }],
    }}


def test_creative_settings_and_real_words_survive_named_project(project_payload):
    hook = project_payload["studio"]["hooks"][0]
    hook["caption_edits"] = []
    hook["cues"][0]["words"] = [{"start": 1, "end": 2, "word": "Original"},
                                 {"start": 3, "end": 5, "word": "name"}]
    hook["subtitle_layout"] = {"animation": "pop", "highlight_words": True, "emphasis_words": "name"}
    hook["effects"] = {"segments": [{"start": 8, "end": 10}, {"start": 1, "end": 3}],
                       "overlays": [{"text": "Keep", "start": 1, "end": 3}],
                       "keyframes": [{"time": 1, "zoom": 1.3}]}
    created = client.post("/api/projects", json=project_payload)
    assert created.status_code == 200, created.text
    reopened = client.get("/api/projects/" + created.json()["id"]).json()["studio"]["hooks"][0]
    assert reopened["cues"] == hook["cues"]
    assert reopened["subtitle_layout"]["animation"] == "pop"
    assert reopened["effects"]["segments"] == hook["effects"]["segments"]
    assert reopened["duration"] == "4.0s"
    hook["effects"]["overlays"][0]["end"] = 5
    assert client.post("/api/projects", json=project_payload).status_code == 400


def test_caption_track_round_trips_projects_and_render_requests(project_payload):
    hook = project_payload["studio"]["hooks"][0]
    hook["caption_edits"] = []
    track = {"source": hook["cues"], "cues": [
        {"start": 1.25, "end": 2, "text": "Split café"},
        {"start": 2, "end": 4.5, "text": "你好"}]}
    hook["caption_track"] = track
    project_payload["studio"]["source_duration"] = 20
    created = client.post("/api/projects", json=project_payload)
    assert created.status_code == 200
    reopened = client.get("/api/projects/" + created.json()["id"]).json()
    assert reopened["studio"]["hooks"][0]["caption_track"] == track
    assert reopened["studio"]["source_duration"] == 20
    rendered = client.post("/api/jobs/render_clip", json={"url": "https://example.com/video",
        "start": 1.5, "end": 12.5, "caption_track": track})
    assert rendered.status_code == 200
    assert server._job_manager().jobs[rendered.json()["job_id"]]["request"]["caption_track"] == track
    hook["caption_track"] = {**track, "source": [{**hook["cues"][0], "text": "Stale"}]}
    assert client.post("/api/projects", json=project_payload).status_code == 400
    hook["caption_track"] = {**track, "cues": [{"start": 19, "end": 21, "text": "Outside"}]}
    assert client.post("/api/projects", json=project_payload).status_code == 400


def test_editor_overrides_round_trip_projects_and_render_requests(project_payload):
    from pivocut.core.editor import DEFAULT_EFFECTS, DEFAULT_SUBTITLE_LAYOUT

    settings = {"subtitle_layout": {**DEFAULT_SUBTITLE_LAYOUT, "font_size": 72, "margin_y": 0.3},
                "effects": {**DEFAULT_EFFECTS, "zoom": 1.5, "audio_volume": 0.5,
                            "text_overlay": "café 你好 🥳"}}
    project_payload["studio"]["hooks"][0].update(settings)
    created = client.post("/api/projects", json=project_payload)
    assert created.status_code == 200
    reopened = client.get("/api/projects/" + created.json()["id"]).json()
    rendered = client.post("/api/jobs/render_clip", json={
        "url": "https://example.com/video", "start": 1.5, "end": 12.5, **settings,
    })
    assert rendered.status_code == 200
    request = server._job_manager().jobs[rendered.json()["job_id"]]["request"]
    for key, value in settings.items():
        assert reopened["studio"]["hooks"][0][key] == value
        assert request[key] == value


@pytest.mark.parametrize("settings", [
    {"subtitle_layout": {"margin_y": 0.36}}, {"subtitle_layout": {"bold": 1}},
    {"effects": {"zoom": 4}}, {"effects": {"text_overlay": "x" * 121}},
])
def test_invalid_editor_settings_reject_project_and_render(project_payload, settings):
    project_payload["studio"]["hooks"][0].update(settings)
    assert client.post("/api/projects", json=project_payload).status_code == 400
    response = client.post("/api/jobs/render_clip", json={
        "url": "https://example.com/video", "start": 1.5, "end": 12.5, **settings,
    })
    assert response.status_code == 400


def test_projects_survive_history_cleanup_and_server_reopen(project_payload, monkeypatch):
    created = client.post("/api/projects", json=project_payload)
    assert created.status_code == 200
    project = created.json()
    assert project["version"] == project["revision"] == 1
    directory = server._job_manager().directory.parent / "web_projects"
    assert (directory / (project["id"] + ".json")).is_file()
    server._JOBS.clear()
    monkeypatch.setattr(server, "_MANAGER", None)
    reopened = client.get("/api/projects/" + project["id"])
    assert reopened.json() == project
    assert reopened.json()["studio"]["hooks"][0]["caption_edits"][0]["text"] == "Corrected name"
    assert reopened.json()["studio"]["hooks"][0]["cues"][0]["text"] == "Original name"
    assert client.get("/api/projects").json()["projects"][0]["id"] == project["id"]
    assert not server._JOBS


def test_project_rename_and_stale_save_preserve_newer_version(project_payload):
    first = client.post("/api/projects", json=project_payload).json()
    project_payload.update(name="Renamed interview", revision=1)
    updated = client.put("/api/projects/" + first["id"], json=project_payload)
    assert updated.status_code == 200 and updated.json()["revision"] == 2
    assert updated.json()["created_at"] == first["created_at"]
    project_payload["name"] = "Stale tab"
    conflict = client.put("/api/projects/" + first["id"], json=project_payload)
    assert conflict.status_code == 409
    assert client.get("/api/projects/" + first["id"]).json()["name"] == "Renamed interview"
    copy = client.post("/api/projects", json=project_payload).json()
    assert copy["id"] != first["id"] and copy["revision"] == 1


@pytest.mark.parametrize("damage", ["name", "url", "credentials", "selected", "range", "style", "edits", "cues", "duplicate"])
def test_invalid_project_snapshots_are_never_saved(project_payload, damage):
    studio = project_payload["studio"]
    if damage == "name": project_payload["name"] = " "
    elif damage == "url": studio["url"] = "file:///private"
    elif damage == "credentials": studio["url"] = "https://user:password@example.com/video"
    elif damage == "selected": studio["selected_hook"] = "missing"
    elif damage == "range": studio["hooks"][0]["end"] = float("inf")
    elif damage == "style": studio["subtitle"] = "unknown"
    elif damage == "edits": studio["hooks"][0]["caption_edits"][0]["start"] = 2
    elif damage == "cues": studio["hooks"][0]["cues"] *= 201
    elif damage == "duplicate": studio["hooks"] *= 2
    response = client.post("/api/projects", content=json.dumps(project_payload), headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert client.get("/api/projects").json()["projects"] == []


def test_failed_project_save_and_corrupt_read_keep_disk_data(project_payload, monkeypatch):
    project = client.post("/api/projects", json=project_payload).json()
    directory = server._job_manager().directory.parent / "web_projects"
    path = directory / (project["id"] + ".json")
    original = path.read_bytes()
    project_payload.update(revision=1, name="New name")
    monkeypatch.setattr(server.projects, "atomic_json", Mock(side_effect=OSError("Disk full")))
    assert client.put("/api/projects/" + project["id"], json=project_payload).status_code == 503
    assert path.read_bytes() == original
    path.write_text("broken", encoding="utf-8")
    result = client.get("/api/projects").json()
    assert result == {"projects": [], "unreadable_count": 1}
    assert client.get("/api/projects/" + project["id"]).status_code == 400
    assert path.read_text() == "broken"


def test_project_api_rejects_unauthenticated_access_and_path_traversal(project_payload):
    fresh = TestClient(app)
    assert fresh.get("/api/projects").status_code == 401
    assert fresh.post("/api/projects", json=project_payload).status_code == 401
    assert client.get("/api/projects/not-a-project-id").status_code == 400
    assert client.get("/api/projects/" + "a" * 32).status_code == 404


def test_concurrent_project_updates_allow_only_one_writer(project_payload):
    from concurrent.futures import ThreadPoolExecutor
    from pivocut.web import projects
    directory = server._job_manager().directory.parent / "web_projects"
    project = projects.save_project(directory, project_payload)
    project_payload["revision"] = 1
    def save():
        try:
            return projects.save_project(directory, project_payload, project["id"])["revision"]
        except projects.ProjectConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: save(), range(2)))
    assert sorted(map(str, results)) == ["2", "conflict"]


def test_cover_uses_only_finished_outputs_and_validates_options(monkeypatch):
    from pivocut.web import covers

    root = server.PROJECT_ROOT / "old-output"
    root.mkdir()
    for name in ("sample.mp4", "sample.tmp.mp4", "snippet_source.mp4"):
        (root / name).write_bytes(b"video" * 400)
    server._job_manager().jobs["old"] = {"id": "old", "output_root": str(root)}
    render = Mock(return_value=b"png bytes")
    monkeypatch.setattr(covers, "render_cover", render)
    params = {"path": "sample.mp4", "time": 1.5, "title": "A new angle", "style": "script", "x": 35}
    assert TestClient(app).get("/api/cover", params=params).status_code == 401
    assert client.get("/api/cover", params=params).status_code == 404
    params["job_id"] = "old"
    for field, value in [("style", "unknown"), ("x", 101), ("time", -1), ("time", "nan"), ("title", "a" * 39)]:
        assert client.get("/api/cover", params={**params, field: value}).status_code == 422
    for path in ("sample.tmp.mp4", "snippet_source.mp4", "../old-output/sample.mp4"):
        assert client.get("/api/cover", params={**params, "path": path}).status_code == 404
    render.assert_not_called()
    result = client.get("/api/cover", params=params)
    assert result.status_code == 200 and result.content == b"png bytes"
    assert result.headers["content-type"] == "image/png"
    assert result.headers["cache-control"] == "no-store"
    render.assert_called_once_with(root / "sample.mp4", 1.5, "A new angle", "script", 35)
    render.side_effect = RuntimeError("private tool error")
    result = client.get("/api/cover", params=params)
    assert result.status_code == 422 and "private" not in result.text
