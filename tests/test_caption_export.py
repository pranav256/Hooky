import copy

import pytest
from fastapi.testclient import TestClient

from pivocut.core.source_text import apply_caption_edits, caption_srt
from pivocut.web.server import app, get_web_token


def test_srt_matches_android_clip_relative_fixture():
    cues = [
        {"start": 10, "end": 13, "text": "Corrected café 😊"},
        {"start": 15.125, "end": 22, "text": "Keep the gap.\n你好"},
        {"start": 22, "end": 23, "text": "Outside the clip"},
    ]
    original = copy.deepcopy(cues)
    assert caption_srt(cues, 12.5, 20.125) == (
        "1\r\n00:00:00,000 --> 00:00:00,500\r\nCorrected café 😊\r\n\r\n"
        "2\r\n00:00:02,625 --> 00:00:07,625\r\nKeep the gap.\r\n你好\r\n\r\n"
    )
    assert cues == original


def test_srt_applies_edits_and_carries_rounded_milliseconds():
    cues = [{"start": 3599.9996, "end": 3601, "text": "Original"}]
    edits = [{**cues[0], "text": "Corrected"}]
    assert caption_srt(cues, 0, 3601, edits) == (
        "1\r\n01:00:00,000 --> 01:00:01,000\r\nCorrected\r\n\r\n"
    )
    assert cues[0]["text"] == "Original"


def test_srt_keeps_multiline_text_without_blank_block_injection():
    assert caption_srt([{"start": 0, "end": 1, "text": " First\r\n\r\nSecond "}], 0, 1).endswith(
        "First\r\nSecond\r\n\r\n"
    )


def test_srt_uses_retimed_caption_track_without_mutating_originals():
    cues = [{"start": 0.5, "end": 2, "text": "Original café"},
            {"start": 2.5, "end": 4, "text": "Second line"}]
    track = {"source": copy.deepcopy(cues), "cues": [
        {"start": 0.9, "end": 1.5, "text": "Café 😊"},
        {"start": 1.5, "end": 3.5, "text": "你好\nSecond line"}]}
    before = copy.deepcopy((cues, track))
    assert apply_caption_edits(cues, [], track) == track["cues"]
    assert caption_srt(cues, 1, 3, [], track) == (
        "1\r\n00:00:00,000 --> 00:00:00,500\r\nCafé 😊\r\n\r\n"
        "2\r\n00:00:00,500 --> 00:00:02,000\r\n你好\r\nSecond line\r\n\r\n")
    assert (cues, track) == before


def test_srt_api_uses_caption_track_and_rejects_stale_source_text():
    client = TestClient(app, headers={"X-Pivocut-Token": get_web_token()})
    cue = {"start": 0, "end": 2, "text": "Before"}
    payload = {"start": 0, "end": 2, "cues": [cue], "caption_track": {
        "source": [cue], "cues": [{"start": 0.5, "end": 1, "text": "After"}]}}
    response = client.post("/api/captions/export", json=payload)
    assert response.status_code == 200
    assert b"00:00:00,500 --> 00:00:01,000" in response.content
    assert b"After" in response.content and b"Before" not in response.content
    payload["caption_track"]["source"] = [{**cue, "text": "Stale source"}]
    assert client.post("/api/captions/export", json=payload).status_code == 400


@pytest.mark.parametrize("track", [False, {}, {"source": [], "cues": []},
    {"source": [{"start": 0, "end": 2, "text": "Before"}], "cues": [
        {"start": 0, "end": 1, "text": "A"}, {"start": 0, "end": 1, "text": "B"}]},
    {"source": [{"start": 0, "end": 2, "text": "Before"}], "cues": [
        {"start": -1, "end": 1, "text": "Invalid"}]}])
def test_caption_track_validation_rejects_invalid_requests(track):
    client = TestClient(app, headers={"X-Pivocut-Token": get_web_token()})
    response = client.post("/api/captions/export", json={"start": 0, "end": 2,
        "cues": [{"start": 0, "end": 2, "text": "Before"}], "caption_track": track})
    assert response.status_code == 400


@pytest.mark.parametrize("start,end", [(True, 2), (0, False), (-1, 2), (2, 2), (3, 2), (0, float("inf")), (float("nan"), 1), ("0", 1)])
def test_srt_rejects_invalid_clip_timing(start, end):
    with pytest.raises(ValueError):
        caption_srt([{"start": 0, "end": 2, "text": "Caption"}], start, end)


@pytest.mark.parametrize("cues", [[], [{"start": 2, "end": 3, "text": "Outside"}],
    [{"start": 0, "end": 0.0001, "text": "Too short"}],
    [{"start": 0, "end": 1, "text": " "}], [{"start": 0, "end": 1, "text": "x\0"}]])
def test_srt_rejects_empty_or_invalid_captions(cues):
    with pytest.raises(ValueError):
        caption_srt(cues, 0, 1)


def test_srt_api_returns_utf8_attachment_without_starting_a_job(monkeypatch):
    from pivocut.web import server

    monkeypatch.setattr(server, "_job_manager", lambda: pytest.fail("Subtitle export started a video job"))
    client = TestClient(app, headers={"X-Pivocut-Token": get_web_token()})
    response = client.post("/api/captions/export", json={"start": 1, "end": 2,
        "cues": [{"start": 0, "end": 3, "text": "Original"}],
        "caption_edits": [{"start": 0, "end": 3, "text": "Café 😊"}]})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="pivocut-captions.srt"'
    assert response.headers["cache-control"] == "no-store"
    assert response.content == "1\r\n00:00:00,000 --> 00:00:01,000\r\nCafé 😊\r\n\r\n".encode("utf-8")


def test_srt_api_rejects_stale_edits_and_requires_auth():
    payload = {"start": 0, "end": 2, "cues": [{"start": 0, "end": 1, "text": "Caption"}],
        "caption_edits": [{"start": 1, "end": 2, "text": "Stale"}]}
    assert TestClient(app).post("/api/captions/export", json=payload).status_code == 401
    client = TestClient(app, headers={"X-Pivocut-Token": get_web_token()})
    assert client.post("/api/captions/export", json=payload).status_code == 400
    assert client.post("/api/captions/export", json={}).status_code == 400
