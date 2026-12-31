import pytest

from pivocut.core.creative import plan_edit
from pivocut.core.composition import validate_effect_timing
from pivocut.core.source_text import caption_words, validate_caption_edits
from pivocut.options import PipelineOptions
from pivocut.pipeline_cli import build_parser
from pivocut.core.subtitles import build_phrase_ass


def timed(text, start=10, step=0.4):
    return [{"word": word, "start": start + i * step,
             "end": start + (i + 1) * step}
            for i, word in enumerate(text.split())]


def test_automatic_callouts_need_verified_empty_space():
    words = timed("It is 20 dollars.")
    for framing in ("center", "fit"):
        edit = plan_edit({"start": 10, "end": 20, "framing": framing}, words)
        assert not edit["effects"].get("overlays")


def test_small_corner_quote_clears_landscape_picture_and_preserves_text():
    edit = plan_edit({"start": 10, "end": 20, "framing": "fit"},
                     timed("It is 20 dollars."), source_size=(1920, 1080))
    overlay, = edit["effects"]["overlays"]
    assert " ".join(overlay["text"].split()) == "It is 20 dollars."
    assert overlay["size"] >= 48
    assert overlay["x"] < 0.3
    assert overlay["y"] * 1920 + 3 * overlay["size"] * 0.75 < 656 - 48
    assert overlay["animation"] == "none"


@pytest.mark.parametrize("size", [(1080, 1920), (1440, 1080), (0, 720), (float("nan"), 720)])
def test_callout_is_omitted_when_the_source_fills_its_reserved_space(size):
    edit = plan_edit({"start": 10, "end": 20, "framing": "fit"},
                     timed("It is 20 dollars."), source_size=size)
    assert not edit["effects"].get("overlays")


def test_corner_callout_does_not_shrink_a_dense_statement():
    edit = plan_edit({"start": 10, "end": 20, "framing": "fit"},
                     timed("The annual rent was 213,000 dollars."), source_size=(1920, 1080))
    assert edit["beats"]
    assert not edit["effects"].get("overlays")


def test_split_compound_words_stay_together_in_automatic_captions():
    edit = plan_edit({"start": 10, "end": 20},
                     timed("This is a clear practical tax -advantaged investment."))
    text = " ".join(cue["text"] for cue in edit["cues"])
    assert "tax-advantaged" in text
    assert "tax -advantaged" not in text
    combined = [word for cue in edit["cues"] for word in cue["words"]
                if word["word"] == "tax-advantaged"]
    assert len(combined) == 1 and combined[0]["end"] > combined[0]["start"]


def test_plan_keeps_source_numbers_units_and_narration_order():
    words = timed("It sold for 12.6 million dollars. The annual rent was 213,000 dollars.")
    clip = {"start": 10, "end": 25, "framing": "center"}
    edit = plan_edit(clip, words)
    text = " ".join(beat["text"] for beat in edit["beats"])
    assert "12.6 million dollars." in text
    assert "213,000 dollars." in text
    assert all(0 <= b["start"] < b["end"] <= 15 for b in edit["beats"])
    assert len(edit["effects"].get("overlays", [])) <= 4
    assert edit["subtitle_layout"]["highlight_words"]
    validate_effect_timing(edit["effects"], 15)


def test_phrase_timing_stays_phrase_timing_and_disables_word_highlights():
    phrase = {"start": 10, "end": 16, "text": "The annual rent was 213,000 dollars."}
    edit = plan_edit({"start": 10, "end": 20, "framing": "fit"},
                     timed(phrase["text"]), phrase_cues=[phrase])
    assert edit["cues"] == [phrase]
    assert edit["timing_source"] == "phrase"
    assert not edit["subtitle_layout"].get("highlight_words", False)
    assert "keyframes" not in edit["effects"]


def test_plan_is_bounded_deterministic_and_keeps_caption_words():
    words = timed("A clear opening. It cost 20 dollars. It was 30 dollars. It is 40 dollars.")
    clip = {"start": 10, "end": 17, "framing": "center"}
    edit = plan_edit(clip, words)
    assert edit == plan_edit(clip, words)
    assert " ".join(c["text"] for c in edit["cues"]) == " ".join(
        w["word"] for w in words if w["start"] < 17)
    assert all(a["end"] <= b["start"] for a, b in zip(edit["beats"], edit["beats"][1:]))
    assert all(1 <= k["zoom"] <= 1.06 for k in edit["effects"].get("keyframes", []))
    validate_effect_timing(edit["effects"], 7)


def test_wordless_source_does_not_invent_caption_text_or_callouts():
    edit = plan_edit({"start": 1, "end": 4}, [])
    assert edit["cues"] == []
    assert edit["beats"] == []
    assert not edit["effects"].get("overlays")


def test_long_or_qualified_facts_are_not_cut_into_misleading_fragments():
    text = "This figure does not mean the price fell by 62 percent across all of those markets."
    edit = plan_edit({"start": 0, "end": 20}, timed(text, start=0))
    assert not edit["beats"]


def test_source_phrase_is_clipped_without_showing_words_outside_the_cut():
    phrases = [{"start": 0, "end": 7, "text": "Earlier words. Keep these words. Later words."}]
    words = caption_words(phrases)
    a, b = words[2]["start"], words[4]["end"]
    edit = plan_edit({"start": a, "end": b}, words, phrase_cues=phrases)
    assert edit["cues"] == [{"start": a, "end": b, "text": "Keep these words."}]
    assert not edit["subtitle_layout"].get("highlight_words", False)


def test_dynamic_plan_keeps_selected_typography_and_color():
    edit = plan_edit({"start": 0, "end": 5}, timed("It costs 20 dollars.", start=0),
                     sub_style="emerald")
    assert edit["subtitle_layout"]["font_size"] == 58
    assert edit["subtitle_layout"]["text_color"] == "#F0E8E2"
    assert edit["subtitle_layout"]["highlight_color"] == "#34D399"


def test_cli_selects_dynamic_or_basic_editing():
    assert PipelineOptions.from_args(build_parser().parse_args([])).edit_style == "dynamic"
    assert PipelineOptions.from_args(build_parser().parse_args(["--edit-style", "basic"])).edit_style == "basic"


def test_make_help_explains_editing_without_credentials_or_preflight(monkeypatch, capsys):
    from pivocut import cli

    monkeypatch.setattr(cli, "_preflight", lambda **kwargs: pytest.fail("help must stay offline"))
    with pytest.raises(SystemExit) as result:
        cli.main(["make", "--help"])
    assert result.value.code == 0
    assert "--edit-style" in capsys.readouterr().out


def test_overlapping_source_phrases_do_not_create_duplicate_caption_windows():
    edit = plan_edit({"start": 2, "end": 6}, timed("Keep these words.", start=2), phrase_cues=[
        {"start": 0, "end": 10, "text": "Earlier. Keep these words. Later."},
        {"start": 1, "end": 9, "text": "Earlier. Keep these words. Later."},
    ])
    assert len(validate_caption_edits(edit["cues"])) == 1


def test_a_cut_cannot_remove_negation_from_an_automatic_numeric_callout():
    edit = plan_edit({"start": 3, "end": 7},
                     timed("It was not 10 dollars.", start=0, step=1))
    assert edit["beats"] == []


def test_callout_rounding_stays_within_fractional_source_duration():
    duration = 1.9998
    edit = plan_edit({"start": 0, "end": duration},
                     timed("It is 20 dollars.", start=0.3, step=0.4))
    assert edit["beats"] and edit["beats"][0]["end"] <= duration
    validate_effect_timing(edit["effects"], duration)


def test_clipped_source_phrases_keep_their_own_words_when_they_overlap():
    phrases = [{"start": 0, "end": 10, "text": "Alpha original phrase."},
               {"start": 4, "end": 12, "text": "Entirely unrelated second."}]
    edit = plan_edit({"start": 2, "end": 8}, caption_words(phrases), phrase_cues=phrases)
    assert all(w in phrases[0]["text"].split() for w in edit["cues"][0]["text"].split())
    assert all(w in phrases[1]["text"].split() for w in edit["cues"][1]["text"].split())


@pytest.mark.parametrize("size", [20, 120])
def test_font_overrides_outside_editor_range_keep_rendering_at_requested_size(monkeypatch, size):
    monkeypatch.setenv("SUB_FONT_SIZE", str(size))
    edit = plan_edit({"start": 0, "end": 5}, timed("It costs 20 dollars.", start=0))
    ass = build_phrase_ass(edit["cues"], 0, 5, "hormozi", edit["subtitle_layout"])
    style = next(line for line in ass.splitlines() if line.startswith("Style: Sub,"))
    assert float(style.split(",")[2]) == size
