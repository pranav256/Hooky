import asyncio
from copy import deepcopy
from unittest.mock import Mock

import pytest

from pivocut.web import analyzer, rendering


def timed_cue():
    return {"start": 10.0, "end": 12.0, "text": "Keep this", "words": [
        {"start": 10.1, "end": 10.6, "word": "Keep"},
        {"start": 11.0, "end": 11.8, "word": "this"},
    ]}


def test_selected_cues_retain_real_word_timings_without_mutating_source():
    original = timed_cue()
    selected = analyzer._caption_cues([original], 10.3, 11.5)
    assert selected == [original]
    selected[0]["words"][0]["word"] = "Changed"
    assert original["words"][0]["word"] == "Keep"


def test_web_render_offsets_real_word_times_and_keeps_gaps(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"source" * 300)
    monkeypatch.setattr(rendering, "local_source", lambda _: source)
    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "output")
    phrase = Mock(return_value="[Script Info]")
    monkeypatch.setattr(rendering, "build_phrase_ass", phrase)
    monkeypatch.setattr(rendering, "cut_clip", lambda **kwargs: kwargs["out_path"].write_bytes(b"encoded" * 300))
    cue = timed_cue()
    before = deepcopy(cue)
    asyncio.run(rendering.render_clip({"url": "local:" + "a" * 32, "start": 10.3, "end": 12.0,
                                      "title": "Words", "style": "gold", "framing": "center"},
                                     {"id": "word_fixture"}, tmp_path / "cache", [cue]))
    relative = phrase.call_args.args[0][0]
    assert relative["start"] == 0
    assert relative["words"][0]["start"] == 0
    assert abs(relative["words"][0]["end"] - .3) < .001
    assert abs(relative["words"][1]["start"] - .7) < .001
    assert cue == before


def test_composition_resolves_only_local_handles_and_remaps_reordered_captions(tmp_path, monkeypatch):
    source, extra = tmp_path / "source.mp4", tmp_path / "extra.mp4"
    source.write_bytes(b"source" * 300)
    extra.write_bytes(b"extra" * 300)
    reference = "local:" + "b" * 32
    monkeypatch.setattr(rendering, "local_source", lambda ref: extra if ref == reference else source)
    monkeypatch.setattr(rendering, "OUTPUT_DIR", tmp_path / "output")
    phrase = Mock(return_value="[Script Info]")
    monkeypatch.setattr(rendering, "build_phrase_ass", phrase)
    encode = Mock(side_effect=lambda **kwargs: kwargs["out_path"].write_bytes(b"encoded" * 300))
    monkeypatch.setattr(rendering, "cut_clip", encode)
    effects = {"segments": [{"start": 20, "end": 22}, {"start": 10, "end": 12}],
               "tracks": [{"kind": "video", "source": reference, "start": 1, "end": 3}]}
    asyncio.run(rendering.render_clip({"url": "local:" + "a" * 32, "start": 10, "end": 22,
                                      "style": "gold", "framing": "center", "effects": effects},
                                     {"id": "composition_fixture"}, tmp_path / "cache", [timed_cue()]))
    assert phrase.call_args.args[2] == 4
    assert phrase.call_args.args[0][0]["start"] == 2
    assert encode.call_args.kwargs["source_paths"][reference] == extra


def test_layer_outside_composition_fails_before_encoding(tmp_path, monkeypatch):
    encode = Mock()
    monkeypatch.setattr(rendering, "cut_clip", encode)
    with pytest.raises(ValueError, match="beyond"):
        asyncio.run(rendering.render_clip({"url": "local:" + "a" * 32, "start": 0, "end": 2,
                                          "style": "gold", "framing": "center",
                                          "effects": {"overlays": [{"kind": "text", "text": "Late", "start": 1, "end": 3}]}},
                                         {"id": "invalid_fixture"}, tmp_path / "cache", []))
    encode.assert_not_called()
