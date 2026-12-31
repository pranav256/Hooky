# Pivocut product milestones

## Direction

The working audience is an independent creator turning interviews, lessons and podcasts into short clips. This is a provisional product assumption based on the existing workflow. Keep media and edits local where supported, make failures recoverable and keep Android independent of a desktop. The owner requested engine and Android capability parity, with the website explaining what actually ships.

OpusClip's official captions, editor and reframing pages are research references. Their advertised accuracy, speed and audience metrics have not been tested here. No comparative quality result exists. Do not claim that Pivocut outperforms it.

## Milestone 1

Save corrected captions as portable SRT in Studio and Android. Keep the current MP4 export and saved drafts intact. No AI call, video download or video render should be needed for this action.

- [x] Add a pure, validated clip-relative SRT formatter on each platform.
- [x] Use the same trim, gap, multiline and Unicode acceptance example in both test suites.
- [x] Connect Studio's caption action to an authenticated download endpoint.
- [x] Connect Android's caption action to a document picker with a stable cached snapshot.
- [x] Explain the action and timing behavior in the website and application guides.
- [x] Pass affected tests, debug build gates and the paired browser workflow.
- [x] Verify native save and cancellation on the disposable emulator, including picker recreation.
- [x] Create signed commits and linked review PRs, then merge the verified delivery under the owner's authorization.

The acceptance example selects source time 12.500 to 20.125 seconds. A corrected cue from 10 to 13 seconds becomes 0 to 0.500 seconds. A cue from 15.125 to 22 seconds becomes 2.625 to 7.625 seconds. A cue starting at 22 seconds is excluded. Preserve café, an emoji, Chinese characters, line breaks and the gap. Number cues from one, emit UTF-8 SRT and do not mutate the source cues.

Reject invalid clip times, invalid or empty text, duplicate source intervals and stale corrections. Export only captions intersecting the selected clip. Return a clear empty result when no usable caption remains. Download feedback must distinguish preparing, download started, cancellation and failure. Android confirms a save after closing the output stream and keeps pending content outside saved-instance state.

Verification on December 29, 2026 passed 697 Python tests with 16 skips, 13 synthetic FFmpeg tests, 88 Android JVM tests, Android debug and instrumentation builds, debug lint, website lint/typecheck/tooling/build and all five paired browser groups. A fresh caption feature run covered 390, 768, 1440 and 1728px. The emulator saved the expected 117-byte UTF-8 fixture, cancelled without a file and returned identical bytes after a font-scale change recreated MainActivity. Two further instrumentation tests checked reopened edits and decoded crop/caption timing in a real MP4.

These checks used isolated synthetic data. Live AI, the reported YouTube download, full-storage behavior, process death while saving and cloud document providers remain unverified. Debug lint reports 22 warnings and one informational item. No signed Android release or product-quality comparison has been delivered.

## Milestone 2

Studio now supports caption split at the cursor, merge with the next phrase, per-caption source timing, 0.1-second shifts and one-step undo. Android already has these tools and remains unchanged in this milestone. Split timing is estimated from the text. A later text or timing edit clears the undo step.

- [x] Keep original captions unchanged and validate edited tracks against their source.
- [x] Preserve text and timing through browser recovery and named projects, including incomplete timing drafts.
- [x] Apply the same caption track to SRT, draft renders, individual clips, batch clips and retries.
- [x] Pass the caption workflows at 390, 768, 1440 and 1728px and verify a retimed caption in decoded MP4 frames.

Local verification on December 29, 2026 passed 706 Python tests with 17 skips, all 14 synthetic FFmpeg tests, six Studio JavaScript tests, Python compilation and offline distributions. Website lint, typecheck, 13 tooling tests and the production build passed. All five paired browser groups passed. A focused caption rerun at all four widths also passed after reproducing and fixing two restoration failures. Timing now saves before a field loses focus, and restored invalid values keep their accessibility error marker. The wheel and source archive contain the exact current caption helper, Studio runtime and markup bytes.

The browser suites use isolated fixtures. The media test verifies caption timing in a synthetic export. These checks do not establish live provider quality, physical-phone behavior or performance against a competing product. Hosted verification for the new revisions is recorded in the review PRs and shared handoff.

## Remaining milestones

| Order | Shared outcome | Acceptance |
| --- | --- | --- |
| 3 | Better moment selection over long sources | Run the existing ten-source quality trial. Include a late story, repeated exchanges and a genuine no-match topic. Report keeper counts, missed moments, latency and provider usage. Preserve local fallback. |
| 4 | Subject-aware reframing | Compare moving subjects, speaker changes, screen recordings and no-face inputs. Preserve manual crop and fit. Reject unexplained jumps and measure the added encode time. |
| 5 | Predictable import and batch recovery | Reproduce link failure, interrupted download, process death and low-storage cases on isolated data. Keep finished clips playable, retry only unfinished work and report output counts truthfully. |
| 6 | Reviewable release across surfaces | Verify a signed Android upgrade, engine distributions and paired website/browser checks at recorded commits. Update public claims to match evidence. |

Milestones 3 through 6 remain proposed implementation work under the owner's product brief. Take them in order unless a verified failure blocks the current workflow. Scheduling, team accounts, dubbing and B-roll need separate validated use cases and provider budgets before implementation.

## Studio batch recovery

Explicit recovery now checks the original output location and each required media stream. It keeps verified exports, requires confirmation before regenerating missing or damaged recorded clips and preserves saved timing, title, crop and caption edits. Lost publication checkpoints and nested retries are reconciled before another export starts. Unavailable storage and ambiguous old audio records stay blocked for review.

Overall progress no longer resets between clips or section retries. History distinguishes recorded counts from verified counts, and batch feedback separates processed clips, saved clips and the current clip.

Earlier local verification passed 724 Python tests with 17 skips and all 14 synthetic FFmpeg tests. A later nested-history race fix and path/probe cases passed 25 focused recovery checks. The final full Python run passed 723 cases and skipped 17, with nine unchanged Windows worker-supervision tests failing their startup waits. A focused direct-Python rerun reproduced the Windows gate timeout. A separate cold FastAPI import took 20.621 seconds on this loaded host, exceeding the tests' 5- and 15-second waits. A subsequent focused run passed all 15 worker-supervision tests in 24.43 seconds without a code change. The earlier full-run failures remain recorded, and hosted Windows verification is still required before merging. No timeout was weakened.

The real-worker media fixture covers restart, missing required audio, confirmation, regeneration and preservation of the previous file. Website lint, typecheck, 13 tooling tests and production build passed. All five browser groups passed across the full runner and focused reruns, including recovery and project flows at four widths. The current wheel and source archive contain the exact recovery sources. Hosted results belong in the paired PRs.

## Delivery

The milestone review PRs are [engine and Studio #2](https://github.com/pranav256/Pivocut/pull/2), [Android #1](https://github.com/pranav256/pivocut-android/pull/1) and [website #2](https://github.com/pranav256/pivocut-website/pull/2). All three merged on December 29, 2026 after their exact revisions passed required checks and had no unresolved review threads. Milestones 1 and 2 passed the recorded local and hosted checks, including explicit paired browser and media runs. The owner authorized merging verified work and continuing through the shared TODO list. New revision outcomes belong in their PRs and the shared handoff. Optional paired jobs may be skipped until compatible revision inputs are supplied.

These PRs include earlier approved immersive UI, cover and recovery changes carried in the working trees. Android includes the existing offline speech dependency and version-5 storage migration. The SRT addition itself adds no dependency or schema change. Any signed public release remains a separate action.

Keep commits scoped to each independent repository. Use the required agent signing key and verify every new commit before pushing. Include prior approved work only when its files and checks have been reviewed. Record compatible engine and website revisions in the PRs. Paired browser jobs may be skipped without explicit revision inputs, so report that gap.

The full workspace keeps historical failure cases and the ten-source quality trial in its shared FUTURE_VERSIONS.md and TODO.md. The canonical session log is D:/blogs/hooky-raw.md. This repository file keeps the product direction available in a standalone clone.
