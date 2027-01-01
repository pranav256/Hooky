"""Fast regression tests for subtitle timing and style rendering."""
from pivocut.core.subtitles import build_ass, build_phrase_ass


def dialogue(ass: str) -> list[str]:
    return [line for line in ass.splitlines() if line.startswith("Dialogue:")]


def test_ass_has_word_timing_and_no_overlay_style() -> None:
    ass = build_ass([
        {"start": 0.2, "end": 0.6, "word": "hello"},
        {"start": 0.7, "end": 1.1, "word": "world"},
    ], 0.0, 2.0, "hormozi")

    assert len(dialogue(ass)) == 1
    assert r"{\k50}HELLO" in ass
    assert r"{\k40}WORLD" in ass
    assert "Style: Hook" not in ass


def test_dynamic_auto_scaling_for_extra_wide_text() -> None:
    ass = build_ass([
        {"start": 0.0, "end": 1.0, "word": "PNEUMONOULTRAMICROSCOPICSILICOVOLCANOCONIOSIS"},
    ], 0.0, 1.0, "hormozi")
    assert r"{\fs" in ass


def test_sub_font_size_and_max_words_env_overrides(monkeypatch) -> None:
    monkeypatch.setenv("SUB_FONT_SIZE", "50")
    monkeypatch.setenv("SUB_MAX_WORDS", "2")
    ass = build_ass([
        {"start": 0.0, "end": 0.5, "word": "one"},
        {"start": 0.5, "end": 1.0, "word": "two"},
        {"start": 1.0, "end": 1.5, "word": "three"},
    ], 0.0, 2.0, "hormozi")
    assert ",50," in ass
    assert len(dialogue(ass)) == 2


def test_stale_long_word_is_not_resurrected_in_later_clip() -> None:
    words = [
        {"start": 0.0, "end": 19.0, "word": "stale"},
        {"start": 10.2, "end": 10.7, "word": "later"},
    ]
    ass = build_ass(words, 10.0, 12.0, "clean")
    assert "STALE" not in ass
    assert "later" in ass


def test_words_with_tied_onsets_are_kept_in_one_caption_group() -> None:
    words = [{"start": 0.5, "end": 0.6, "word": str(i)} for i in range(4)]
    lines = dialogue(build_ass(words, 0.0, 2.0, "hormozi"))
    assert len(lines) == 1
    assert all(f"{i}" in lines[0] for i in range(4))


def test_karaoke_uses_next_word_onset_without_accumulated_rounding_drift() -> None:
    words = [
        {"start": 1.00, "end": 1.4, "word": "one"},
        {"start": 1.50, "end": 1.9, "word": "two"},
        {"start": 2.10, "end": 2.5, "word": "three"},
    ]
    lines = dialogue(build_ass(words, 0.0, 4.0, "hormozi"))
    assert len(lines) == 1
    assert r"{\k50}ONE" in lines[0]
    assert r"{\k60}TWO" in lines[0]
    assert r"{\k40}THREE" in lines[0]


def test_all_subtitle_styles_build_valid_ass() -> None:
    from pivocut.core.subtitles import STYLES
    words = [{"start": 1.0, "end": 1.5, "word": "Hello"}, {"start": 1.5, "end": 2.0, "word": "World"}]
    for style_name in STYLES:
        ass = build_ass(words, 0.0, 3.0, style_name)
        assert "Style: Sub" in ass
        assert "Dialogue:" in ass


def test_phrase_captions_clip_times_and_keep_line_breaks() -> None:
    ass = build_phrase_ass([
        {"start": 2.5, "end": 3.5, "text": "First\r\nSecond\rThird"},
        {"start": 4.5, "end": 6, "text": "Last"},
        {"start": 5, "end": 6, "text": "Outside"},
    ], 3, 5, "clean")
    lines = dialogue(ass)
    assert len(lines) == 2
    assert "0:00:00.00,0:00:00.50" in lines[0]
    assert r"First\NSecond\NThird" in lines[0]
    assert "0:00:01.50,0:00:02.00" in lines[1]
    assert r"\k" not in ass


def test_phrase_layout_scales_background_with_the_output() -> None:
    ass = build_phrase_ass([{"start": 0, "end": 1, "text": "café"}],
                           0, 1, "clean", {"font_size": 90, "background_opacity": 0.5,
                           "position": "top", "margin_y": 0.3}, width=360, height=640)
    assert "PlayResX: 360" in ass and "PlayResY: 640" in ass
    assert ",30," in next(line for line in ass.splitlines() if line.startswith("Style: Sub,"))
    assert ",8,29,29,192,1" in ass
    assert len(dialogue(ass)) == 2
    assert ",Box," in dialogue(ass)[0] and ",Sub," in dialogue(ass)[1]


def test_phrase_captions_keep_literal_backslashes_and_real_line_breaks() -> None:
    ass = build_phrase_ass([{"start": 0, "end": 1,
                             "text": r"one\Ntwo three\nfour five\hsix" + "\nlast"}],
                           0, 1, "clean", {"font_size": 24})
    content = dialogue(ass)[0].split(",", 9)[9]
    assert content == "one＼Ntwo three＼nfour five＼hsix" + r"\Nlast"


def test_phrase_captions_keep_compounds_at_natural_wrap_points() -> None:
    for emphasis in ("", "tax-advantaged"):
        ass = build_phrase_ass(
            [{"start": 0, "end": 1, "text": "tax-advantaged investments"}],
            0, 1, "clean", {"font_size": 58, "emphasis_words": emphasis})
        assert "tax-advantaged" in dialogue(ass)[0]


def test_overlay_text_keeps_compounds_at_natural_wrap_points() -> None:
    from pivocut.core.subtitles import build_overlay_ass

    ass = build_overlay_ass([{"kind": "text", "text": "tax-advantaged",
                              "start": 0, "end": 1, "size": 72}], 1)
    assert "tax-advantaged" in dialogue(ass)[0]


def test_phrase_captions_wrap_unbroken_tokens_without_losing_text() -> None:
    ass = build_phrase_ass([{"start": 0, "end": 1, "text": "W" * 120}],
                           0, 1, "clean", {"font_size": 60})
    content = dialogue(ass)[0].split(",", 9)[9]
    assert r"\N" in content
    assert content.replace(r"\N", "") == "W" * 120


def test_phrase_captions_wrap_oversized_compound_parts_without_losing_text() -> None:
    text = "W" * 60 + "-" + "W" * 60
    ass = build_phrase_ass([{"start": 0, "end": 1, "text": text}],
                           0, 1, "clean", {"font_size": 60})
    content = dialogue(ass)[0].split(",", 9)[9]
    assert r"\N" in content
    assert content.replace(r"\N", "") == text


def test_phrase_captions_fit_explicit_lines_without_losing_text() -> None:
    ass = build_phrase_ass([{"start": 0, "end": 1, "text": "W\n" * 59 + "W"}],
                           0, 1, "clean", {"font_size": 60})
    content = dialogue(ass)[0].split(",", 9)[9]
    assert content.startswith(r"{\fs")
    assert content.split("}", 1)[1].replace(r"\N", "") == "W" * 60

