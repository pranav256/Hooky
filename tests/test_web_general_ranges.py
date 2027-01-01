"""General Studio AI suggestions retain their advertised duration limits."""
import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest

from pivocut.web import analyzer


def test_general_ai_rejects_short_and_overlength_suggestions(tmp_path, monkeypatch):
    cues = [{"start": i, "end": i + 2, "text": "A complete sentence."}
            for i in range(0, 300, 2)]
    monkeypatch.setattr(analyzer, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(analyzer, "prepare_source", AsyncMock(return_value=(
        {"id": "fixture0001", "title": "Recording", "duration": 300}, cues)))
    monkeypatch.setattr(analyzer, "generate", lambda *args, **kwargs: json.dumps([
        {"start": 0, "end": 13, "title": "Too short"},
        {"start": 100, "end": 165.97, "title": "Too long"},
        {"start": 200, "end": 230, "title": "Complete idea"}]))
    result = asyncio.run(analyzer.run_analysis_pipeline("https://example.com/video", {}))
    assert [(clip["start"], clip["end"]) for clip in result["hooks"]] == [(200, 230)]


@pytest.mark.parametrize("start,end", [(8.01, 68.01), (2.06, 16.06)])
def test_general_accepts_exact_duration_bounds(tmp_path, monkeypatch, start, end):
    monkeypatch.setattr(analyzer, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(analyzer, "prepare_source", AsyncMock(return_value=(
        {"id": "fixture0001", "title": "Recording", "duration": 120},
        [{"start": start, "end": end, "text": "A complete explanation."}])))
    monkeypatch.setattr(analyzer, "generate", lambda *args, **kwargs: json.dumps([
        {"start": start, "end": end, "title": "Complete idea"}]))
    result = asyncio.run(analyzer.run_analysis_pipeline("https://example.com/video", {}))
    assert [(clip["start"], clip["end"]) for clip in result["hooks"]] == [(start, end)]


@pytest.fixture(params=[10, 2], ids=["long-local-windows", "valid-local-windows"])
def general_source(request, tmp_path, monkeypatch):
    cues = [{"start": i, "end": i + request.param, "text": "A complete sentence."}
            for i in range(0, 120, request.param)]
    monkeypatch.setattr(analyzer, "OUTPUT_DIR", tmp_path)
    monkeypatch.setenv("PIVOCUT_WEB_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(analyzer, "prepare_source", AsyncMock(return_value=(
        {"id": "fixture0001", "title": "Recording", "duration": 120}, cues)))
    return request.param


def test_general_all_invalid_ai_keeps_only_valid_local_fallback(general_source, monkeypatch):
    monkeypatch.setattr(analyzer, "generate", lambda *args, **kwargs: json.dumps([
        {"start": 0, "end": 70, "title": "Too long"}]))
    result = asyncio.run(analyzer.run_analysis_pipeline("https://example.com/video", {}))
    assert bool(result["hooks"]) == (general_source == 2)
    assert result["status"] == ("success" if general_source == 2 else "failed")
    assert all(14 <= clip["end"] - clip["start"] <= 60 for clip in result["hooks"])


def test_general_near_source_end_rejects_short_bounded_ai(general_source, monkeypatch):
    monkeypatch.setattr(analyzer, "generate", lambda *args, **kwargs: json.dumps([
        {"start": 110, "end": 145, "title": "Past the source end"}]))
    result = asyncio.run(analyzer.run_analysis_pipeline("https://example.com/video", {}))
    assert bool(result["hooks"]) == (general_source == 2)
    assert result["status"] == ("success" if general_source == 2 else "failed")
    assert all(14 <= clip["end"] - clip["start"] <= 60 for clip in result["hooks"])
    assert all(clip["selection_method"] == "Speech and keyword suggestion" for clip in result["hooks"])


def test_general_exception_fallback_obeys_duration_limits(general_source, monkeypatch):
    monkeypatch.setattr(analyzer, "generate", lambda *args, **kwargs: json.dumps([
        {"start": 0, "end": 30, "title": "Valid duration"}]))
    monkeypatch.setattr(analyzer, "_caption_cues", Mock(side_effect=RuntimeError("Caption selection failed")))
    result = asyncio.run(analyzer.run_analysis_pipeline("https://example.com/video", {}))
    assert result["error"] == "Caption selection failed"
    assert bool(result["hooks"]) == (general_source == 2)
    assert result["status"] == ("partial" if general_source == 2 else "failed")
    assert all(14 <= clip["end"] - clip["start"] <= 60 for clip in result["hooks"])
