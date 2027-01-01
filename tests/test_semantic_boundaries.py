"""Semantic windows retain the supplied caption timing and complete edge cues."""
import pytest

from pivocut.core import highlights


def test_transcript_prompt_preserves_fractional_cue_times():
    excerpt = highlights._transcript_excerpt([
        {"start": 118.08, "end": 120.27, "text": "How did it become a thing?"}])
    assert "[118.080-120.270]" in excerpt


@pytest.mark.parametrize("content_auto", [False, True])
@pytest.mark.parametrize("end", [156.9, 156.936])
def test_semantic_selection_keeps_complete_edge_cues(monkeypatch, tmp_path, content_auto, end):
    cues = [{"start": 118.08, "end": 120.27, "text": "How did it become a thing?"},
            {"start": 120.27, "end": 156.936, "text": "A complete explanation."},
            {"start": 156.936, "end": 170, "text": "A different question."}]
    responses = iter([[{"start": 120, "end": end}], [0],
                      [{"index": 0, "usable": True, "framing": "fit"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 200, 1, 15, 60,
                                            None, None, content_auto)
    assert result == [{"start": 118.08, "end": 156.936, "reason": "", "framing": "fit"}]


@pytest.mark.parametrize("content_auto", [False, True])
def test_semantic_selection_rejects_overlength_complete_thought(monkeypatch, tmp_path, content_auto):
    cues = [{"start": 156.952, "end": 224.452, "text": "A complete 67.5-second explanation."}]
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: [
        {"start": 156.952, "end": 224.452}])
    with pytest.raises(ValueError, match="No complete moments"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 300, 3, 15, 60,
                                       None, None, content_auto)


def test_semantic_selection_rejects_overlap_after_cue_alignment(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 20, "text": "First idea."},
            {"start": 20, "end": 21, "text": "Shared edge cue."},
            {"start": 21, "end": 41, "text": "Second idea."}]
    responses = iter([[{"start": 0, "end": 20.4}, {"start": 20.5, "end": 40.9}], [0, 1],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 60, 2, 15, 60,
                                            None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(0, 21)]


def test_semantic_selection_does_not_invent_timing_inside_a_long_cue(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 100, "text": "A coarse untimed paragraph."}]
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: [{"start": 10, "end": 30}])
    with pytest.raises(ValueError, match="No complete moments"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 100, 1, 15, 60,
                                       None, None)


@pytest.mark.parametrize("content_auto", [False, True])
@pytest.mark.parametrize("duration", [35.5, 12.6])
def test_semantic_selection_preserves_fractional_source_end(monkeypatch, tmp_path, content_auto, duration):
    cues = [{"start": 0, "end": duration, "text": "A complete short explanation."}]
    responses = iter([[{"start": 0, "end": duration}], [0],
                      [{"index": 0, "usable": True, "framing": "fit"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", duration,
                                            1, 15, 60, None, None, content_auto)
    assert [(clip["start"], clip["end"]) for clip in result] == [(0, duration)]


@pytest.mark.parametrize("start,end", [(0, 18), (22, 40)])
def test_semantic_selection_completes_overlapping_source_cues(monkeypatch, tmp_path, start, end):
    cues = [{"start": 0, "end": 20, "text": "The first speaker."},
            {"start": 19, "end": 40, "text": "An overlapping speaker."}]
    responses = iter([[{"start": start, "end": end}], [0],
                      [{"index": 0, "usable": True, "framing": "fit"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 60,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(0, 40)]


def test_semantic_selection_rejects_overlength_overlapping_cues(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 40, "text": "First speaker."},
            {"start": 39, "end": 100, "text": "Overlapping long explanation."}]
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: [{"start": 0, "end": 20}])
    with pytest.raises(ValueError, match="No complete moments"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 100,
                                       1, 15, 60, None, None)


def test_ranking_evidence_exposes_missing_question_and_payoff():
    cues = [{"start": 0, "end": 1, "text": "How"},
            {"start": 1, "end": 20, "text": "do microwaves work? Here is the setup."},
            {"start": 20, "end": 23, "text": "And here is the actual answer."}]
    evidence, = highlights._candidate_evidence([{"start": 1, "end": 20}], cues, 1800)
    assert evidence["before"] == "How"
    assert evidence["after"] == "And here is the actual answer."
    assert "actual answer" not in evidence["spoken"]


def test_final_review_can_reject_a_missing_question_or_payoff(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 1, "text": "How"},
            {"start": 1, "end": 20, "text": "do microwaves work? Here is the setup."},
            {"start": 20, "end": 23, "text": "And here is the actual answer."}]
    calls = []

    def ask(prompt, *args, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            return [{"start": 1, "end": 20}]
        if len(calls) == 2:
            return [0]
        assert "spoken" in prompt and "before" in prompt and "after" in prompt
        assert "How" in prompt and "actual answer" in prompt
        assert "payoff" in prompt and "missing question" in prompt
        return [{"index": 0, "usable": False, "framing": "fit"}]

    monkeypatch.setattr(highlights, "_ask_json", ask)
    with pytest.raises(ValueError, match="rejected all"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 60,
                                       1, 15, 60, None, None)
