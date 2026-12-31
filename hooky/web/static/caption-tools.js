function captionWordsMatch(cue) {
  const words = cue?.words, tokens = cue?.text?.trim().split(/\s+/u) || [];
  return Array.isArray(words) && words.length > 0 && words.length <= 200 && words.length === tokens.length && words.every((word, index) =>
    word?.word === tokens[index] && Number.isFinite(word.start) && Number.isFinite(word.end) &&
    word.start >= cue.start && word.end > word.start && word.end <= cue.end && (!index || word.start >= words[index - 1].end));
}

function validCaptionCue(cue, duration = Infinity) {
  return Number.isFinite(cue?.start) && Number.isFinite(cue.end) &&
    cue.start >= 0 && cue.end > cue.start && cue.end <= duration &&
    typeof cue.text === "string" && cue.text.trim().length > 0 &&
    cue.text.length <= 1000 && !cue.text.includes("\0");
}

function splitCaptionCue(cue, offset) {
  if (!validCaptionCue(cue) || !Number.isInteger(offset) || offset <= 0 || offset >= cue.text.length) return null;
  const first = cue.text.slice(0, offset).trim(), second = cue.text.slice(offset).trim();
  const start = Math.round(cue.start * 1000), span = Math.round(cue.end * 1000) - start;
  if (!first || !second || span < 2 ||
      ![...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(cue.text)].some(part => part.index === offset)) return null;
  const before = [...cue.text.slice(0, offset)].length, total = [...cue.text].length;
  const time = (start + Math.max(1, Math.min(span - 1, Math.floor(span * before / total)))) / 1000;
  const left = { ...cue, end: time, text: first }, right = { ...cue, start: time, text: second };
  delete left.words; delete right.words;
  const wordCount = first.split(/\s+/u).length;
  if (captionWordsMatch(cue) && first.split(/\s+/u).join(" ") === cue.words.slice(0, wordCount).map(word => word.word).join(" ") &&
      second.split(/\s+/u).join(" ") === cue.words.slice(wordCount).map(word => word.word).join(" ")) {
    left.end = right.start = cue.words[wordCount].start;
    left.words = cue.words.slice(0, wordCount).map(word => ({ ...word }));
    right.words = cue.words.slice(wordCount).map(word => ({ ...word }));
  }
  return [left, right];
}

function mergeCaptionCues(first, second) {
  if (!validCaptionCue(first) || !validCaptionCue(second)) return null;
  const merged = { start: Math.min(first.start, second.start), end: Math.max(first.end, second.end),
    text: first.text + "\n" + second.text };
  if (captionWordsMatch(first) && captionWordsMatch(second) && first.words.at(-1).end <= second.words[0].start)
    merged.words = [...first.words, ...second.words].map(word => ({ ...word }));
  return validCaptionCue(merged) ? merged : null;
}

function shiftCaptionCues(cues, delta, duration = Infinity) {
  if (!cues.length || !Number.isFinite(delta) || cues.some(cue => !validCaptionCue(cue, duration))) return null;
  const shifted = cues.map(cue => ({ ...cue, start: Math.round((cue.start + delta) * 1000) / 1000,
    end: Math.round((cue.end + delta) * 1000) / 1000,
    ...(cue.words ? { words: cue.words.map(word => ({ ...word, start: Math.round((word.start + delta) * 1000) / 1000,
      end: Math.round((word.end + delta) * 1000) / 1000 })) } : {}) }));
  return shifted.every(cue => validCaptionCue(cue, duration)) ? shifted : null;
}

function restoreCaptionTrack(value, source) {
  if (!Array.isArray(value?.source) || !value.source.length || value.source.length > 200 ||
      !Array.isArray(value.cues) || !value.cues.length || value.cues.length > 200 || !Array.isArray(source)) return;
  const originals = new Set(source.map(cue => JSON.stringify([cue.start, cue.end, cue.text.trim()])));
  if (value.source.some(cue => !validCaptionCue(cue) ||
      !originals.has(JSON.stringify([cue.start, cue.end, cue.text.trim()])))) return;
  if (value.cues.some(cue => !cue || typeof cue.text !== "string" || cue.text.length > 1000 || cue.text.includes("\0") ||
      ![cue.start, cue.end].every(time => time === null || Number.isFinite(time)))) return;
  const copy = cue => ({ start: cue.start, end: cue.end, text: cue.text,
    ...(Array.isArray(cue.words) && cue.words.length <= 200 ? { words: cue.words.map(word => ({
      start: Number.isFinite(word?.start) ? word.start : null, end: Number.isFinite(word?.end) ? word.end : null,
      word: typeof word?.word === "string" ? word.word.slice(0, 1000) : "",
    })) } : {}) });
  return { source: value.source.map(copy), cues: value.cues.map(copy) };
}
