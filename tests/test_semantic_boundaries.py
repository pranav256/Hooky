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


@pytest.mark.parametrize("cues,start,end,expected", [
    ([{"start": 2705.04, "end": 2706.71, "text": "The earlier thought is complete."},
      {"start": 2706.72, "end": 2708.39, "text": "A complete thought. Then a sentence about"},
      {"start": 2708.4, "end": 2709.75, "text": "the next topic, yes? Its explanation contains"},
      {"start": 2709.76, "end": 2712.39, "text": "a complete clause. Why"},
      {"start": 2712.4, "end": 2768.87, "text": "does that happen? The explanation is complete. [pause]"}],
     2712.4, 2768.87, None),
    ([{"start": 459.755, "end": 462.025, "text": "The preceding explanation finishes here."},
      {"start": 462.035, "end": 465.345, "text": "That is settled. The remaining question concerns"},
      {"start": 465.355, "end": 517.327, "text": "a different example. The explanation finishes here."}],
     465.355, 517.327, (462.035, 517.327)),
    ([{"start": 916.399, "end": 917.91, "text": "An earlier example. That explanation is complete."},
      {"start": 917.92, "end": 918.949, "text": "Then the team [pause] assembled a useful"},
      {"start": 918.959, "end": 922.389, "text": "demonstration. Inside it, the presenter explains the"},
      {"start": 922.399, "end": 925.59, "text": "observations showing how the"},
      {"start": 925.6, "end": 983.67, "text": "system operates over time. A further"},
      {"start": 983.68, "end": 986.15, "text": "conclusion finishes the explanation."}],
     925.6, 983.67, None),
    ([{"start": 3965.599, "end": 3967.75, "text": "The previous topic ends with a complete thought."},
      {"start": 3967.76, "end": 3970.47, "text": "The next example begins with an unfinished"},
      {"start": 3970.48, "end": 3972.47, "text": "clause about design or engineering. It continues through"},
      {"start": 3972.48, "end": 3974.15, "text": "another example. The explanation then turns toward"},
      {"start": 3974.16, "end": 3977.19, "text": "a later topic. Several reviewers then"},
      {"start": 3977.2, "end": 4026.23, "text": "respond. The remaining explanation concludes here."}],
     3977.2, 4026.23, (3967.76, 4026.23)),
], ids=["microwave-opening", "combined-episodes-opening", "galileo-both-edges", "spacetime-subject"])
def test_approved_source_boundary_regressions(monkeypatch, tmp_path, cues, start, end, expected):
    """Saved timestamps and punctuation patterns with invented dialogue."""
    responses = iter([[{"start": start, "end": end}], [0],
                      [{"index": 0, "usable": True, "framing": "fit"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    if expected is None:
        with pytest.raises(ValueError, match="No complete moments"):
            highlights._semantic_highlights(cues, tmp_path / "video.mp4", 7581,
                                            1, 15, 60, None, None)
    else:
        result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 7581,
                                                1, 15, 60, None, None)
        assert [(clip["start"], clip["end"]) for clip in result] == [expected]


@pytest.mark.parametrize("text", [
    "Dr. Smith's explanation.", "Here's the reason…", "“A full explanation.”",
    "これは理由です。", "هذا هو السبب؟", "यह कारण है।",
    "A full explanation. [music] [applause]",
])
def test_complete_sentence_boundaries_remain_unchanged(monkeypatch, tmp_path, text):
    cues = [{"start": 0, "end": 1, "text": "Before."},
            {"start": 1, "end": 21, "text": text},
            {"start": 21, "end": 25, "text": "After."}]
    responses = iter([[{"start": 1, "end": 21}], [0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(1, 21)]


@pytest.mark.parametrize("ending", [".", "。", "؟", "।"])
def test_sentence_shared_with_next_cue_is_completed(monkeypatch, tmp_path, ending):
    cues = [{"start": 0, "end": 2, "text": "Before" + ending},
            {"start": 2, "end": 20, "text": "An explanation" + ending + " The next sentence"},
            {"start": 20, "end": 25, "text": "finishes here" + ending},
            {"start": 25, "end": 30, "text": "After" + ending}]
    responses = iter([[{"start": 2, "end": 20}], [0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(2, 25)]


def test_unpunctuated_captions_retain_cue_level_selection(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 1, "text": "earlier speech"},
            {"start": 1, "end": 21, "text": "an unpunctuated thought"},
            {"start": 21, "end": 25, "text": "later speech"}]
    responses = iter([[{"start": 1, "end": 21}], [0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(1, 21)]


@pytest.mark.parametrize("after", [[], [{"start": 20, "end": 31, "text": "the ending."}]])
def test_unfinished_sentence_is_not_completed_beyond_source(monkeypatch, tmp_path, after):
    cues = [{"start": 0, "end": 1, "text": "Before."},
            {"start": 1, "end": 20, "text": "An explanation missing"}, *after]
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: [
        {"start": 1, "end": 20}])
    with pytest.raises(ValueError, match="No complete moments"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 25,
                                        1, 15, 60, None, None)


def test_failed_section_does_not_return_a_partial_selection(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 20, "text": "First complete thought."},
            {"start": 20, "end": 40, "text": "Second complete thought."}]
    monkeypatch.setattr(highlights, "_transcript_chunks", lambda transcript: [[cues[0]], [cues[1]]])
    calls = []

    def ask(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            return [{"start": 0, "end": 20}]
        raise RuntimeError("section unavailable")

    monkeypatch.setattr(highlights, "_ask_json", ask)
    with pytest.raises(RuntimeError, match="section unavailable"):
        highlights._semantic_highlights(cues, tmp_path / "video.mp4", 40,
                                        1, 15, 60, None, None)
    assert len(calls) == 2


@pytest.mark.parametrize("transcript", [None, []])
def test_silent_visual_selection_keeps_its_existing_path(monkeypatch, tmp_path, transcript):
    from pivocut.core import gemini

    monkeypatch.setattr(highlights, "get_duration", lambda path: 30)
    monkeypatch.setattr(highlights, "_extract_frames", lambda *args: [])
    monkeypatch.setattr(highlights, "_extract_audio_energy", lambda *args: [0.0])
    monkeypatch.setattr(gemini, "generate", lambda *args, **kwargs: '[{"start": 5, "end": 25}]')
    result = highlights.find_highlights(tmp_path / "silent.mp4", n_clips=1, transcript=transcript)
    assert [(clip["start"], clip["end"]) for clip in result] == [(5, 25)]


def test_overlapping_cues_with_shared_end_must_all_finish(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 1, "text": "Before."},
            {"start": 1, "end": 20, "text": "An unfinished"},
            {"start": 2, "end": 20, "text": "A completed aside."},
            {"start": 20, "end": 25, "text": "thought."}]
    responses = iter([[{"start": 1, "end": 20}], [0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(1, 25)]


def test_sentence_completion_crosses_transcript_chunks(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 1, "text": "Before."},
            {"start": 1, "end": 20, "text": "An unfinished"},
            {"start": 20, "end": 25, "text": "thought."}]
    monkeypatch.setattr(highlights, "_transcript_chunks", lambda transcript: [cues[:2], cues[2:]])
    responses = iter([[{"start": 1, "end": 20}], [], [0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(1, 25)]


def test_chunk_fragments_keep_the_original_cue_sentence_end(monkeypatch, tmp_path):
    cues = [{"start": 0, "end": 1, "text": "Before."},
            {"start": 1, "end": 21, "text": "A long explanation " * 250 + "ends here."}]
    chunks = highlights._transcript_chunks(cues, max_chars=4000)
    assert len(chunks) > 1
    monkeypatch.setattr(highlights, "_transcript_chunks", lambda transcript: chunks)
    responses = iter([[{"start": 1, "end": 21}] for _ in chunks] + [[0],
                      [{"index": 0, "usable": True, "framing": "center"}]])
    monkeypatch.setattr(highlights, "_ask_json", lambda *args, **kwargs: next(responses))
    result = highlights._semantic_highlights(cues, tmp_path / "video.mp4", 30,
                                            1, 15, 60, None, None)
    assert [(clip["start"], clip["end"]) for clip in result] == [(1, 21)]


@pytest.mark.parametrize("ending", ["。", "؟", "।"])
def test_multilingual_punctuation_guides_fallback_boundaries(ending):
    words = [{"start": 0, "end": 1, "word": "before" + ending},
             {"start": 1, "end": 2, "word": "first"},
             {"start": 2, "end": 3, "word": "thought" + ending},
             {"start": 3, "end": 4, "word": "next"}]
    speech = highlights._Speech(words)
    assert speech.start(1.8, 0.5, 2.5) == 1
    assert speech.end(2.2, 1.5, 3.5) == 3
