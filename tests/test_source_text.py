"""Timestamped caption parsing tests; no network needed."""
from pathlib import Path

from pivocut.core.highlights import _build_prompt
from pivocut.core.source_text import caption_words, parse_caption_file, sidecar_caption_file
from pivocut.core.source_text import apply_caption_edits, validate_caption_edits
import pytest


@pytest.mark.parametrize("suffix", [
    ".vtt", ".srt", ".en.vtt", ".en.srt", ".en-orig.vtt", ".en-orig.srt",
])
def test_sidecar_captions_are_found_without_renaming(tmp_path: Path, suffix: str) -> None:
    video = tmp_path / "interview.video.mp4"
    captions = video.with_suffix(suffix)
    captions.write_text("captions", encoding="utf-8")

    assert sidecar_caption_file(video) == captions


@pytest.mark.parametrize("suffix", [".vtt", ".srt", ".en.vtt", ".en.srt"])
def test_existing_sidecar_priority_is_preserved(tmp_path: Path, suffix: str) -> None:
    video = tmp_path / "interview.mp4"
    video.with_suffix(".en-orig.vtt").write_text("automatic captions", encoding="utf-8")
    preferred = video.with_suffix(suffix)
    preferred.write_text("corrected captions", encoding="utf-8")

    assert sidecar_caption_file(video) == preferred


def test_sidecar_lookup_ignores_other_videos_and_languages(tmp_path: Path) -> None:
    (tmp_path / "other.en-orig.vtt").write_text("captions", encoding="utf-8")
    (tmp_path / "interview.fr.vtt").write_text("captions", encoding="utf-8")

    assert sidecar_caption_file(tmp_path / "interview.mp4") is None


def test_parse_vtt_to_timestamped_text(tmp_path: Path) -> None:
    path = tmp_path / "source.vtt"
    path.write_text(
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.000\n"
        "<c>First</c> thought\n\n"
        "00:00:03.500 --> 00:00:05.000\n"
        "Second &amp; better thought\n",
        encoding="utf-8",
    )

    assert parse_caption_file(path) == [
        {"start": 1.0, "end": 3.0, "text": "First thought"},
        {"start": 3.5, "end": 5.0, "text": "Second & better thought"},
    ]


def test_highlight_prompt_uses_timestamped_transcript() -> None:
    prompt = _build_prompt(
        duration=60, n_clips=1, clip_min=15, clip_max=30, energies=[],
        transcript=[{"start": 12.0, "end": 15.0,
                     "text": "The surprising answer is hidden here."}],
    )
    assert "Timestamped source captions" in prompt
    assert "[12.000-15.000]" in prompt
    assert "surprising answer" in prompt


def test_highlight_prompt_explicitly_falls_back_without_captions() -> None:
    prompt = _build_prompt(
        duration=60, n_clips=1, clip_min=15, clip_max=30, energies=[],
        transcript=None,
    )
    assert "No source captions were available" in prompt


def test_caption_words_derive_usable_word_timing_from_phrase_cues() -> None:
    words = caption_words([{"start": 10.0, "end": 12.0,
                            "text": "A longer thought."}])
    assert [word["word"] for word in words] == ["A", "longer", "thought."]
    assert words[0]["start"] == 10.0
    assert words[-1]["end"] == 12.0
    assert all(word["end"] > word["start"] for word in words)


def test_caption_edits_do_not_mutate_source_and_preserve_other_phrases():
    source = [{"start": 1, "end": 3, "text": "Original name"}, {"start": 3, "end": 5, "text": "Keep this"}]
    edited = apply_caption_edits(source, [{"start": 1, "end": 3, "text": "Correct name"}])
    assert source[0]["text"] == "Original name"
    assert edited[0]["text"] == "Correct name" and edited[1] == source[1]
    assert caption_words(edited)[0]["word"] == "Correct"
    with pytest.raises(ValueError, match="no longer matches"):
        apply_caption_edits(source, [{"start": 2, "end": 3, "text": "Unknown phrase"}])


@pytest.mark.parametrize("edits", [None, {}, [None], [{"start": True, "end": 3, "text": "x"}],
    [{"start": 1, "end": float("inf"), "text": "x"}], [{"start": 3, "end": 1, "text": "x"}],
    [{"start": 1, "end": 3, "text": " "}], [{"start": 1, "end": 3, "text": "x" * 1001}],
    [{"start": 1, "end": 3, "text": "x\0"}], [{"start": 1, "end": 3, "text": "x"}] * 2,
    [{"start": 1, "end": 3, "text": "x"}] * 201])
def test_caption_editor_rejects_invalid_input(edits):
    with pytest.raises(ValueError):
        validate_caption_edits(edits)


def test_cue_index_excludes_touching_edges_and_preserves_nested_cues():
    from pivocut.core.source_text import CueIndex

    cues = [{"start": 0, "end": 2}, {"start": 2, "end": 4}, {"start": 4, "end": 6}]
    assert CueIndex(cues).overlapping(2, 4) == [cues[1]]
    nested = [{"start": 0, "end": 9}, *cues]
    assert CueIndex(nested).overlapping(4, 5) == [nested[0], cues[2]]
