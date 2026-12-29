# Changelog

## v1.3.0 — Production-Driven Pacing, Hackathon Proof, Vocal-Pocket Audio & Every-Frame QA

Evolved from a multi-iteration, hard-capped technical hackathon film production (including full creative overhaul, narration-first production gate, and competitive engineering architecture passes) while preserving all prior v1.0–v1.2 capabilities and backward compatibility.

### Verification & Script Capabilities (`scripts/`)
- **`scripts/verify_render.py`**:
  - Added single-pass, O(1)-memory, stripped-FFmpeg-safe **`--check-flashes`** (`--white-thresh`, `--black-thresh`, `--spike-thresh`, `--fail-on-flashes`, bounded 50-item sample lists with exact totals) to diagnose 1-frame white/dark flashes and abrupt luminance spikes missed by sparse still sampling, with explicit diagnostic disclaimers (not certified WCAG 2.3.1 / PSE compliance).
  - Added **`--check-pacing`** (`--pacing-fps`, `--pacing-shift-thresh`, `--static-hold-thresh`, `--static-hold-s`) reporting diagnostic visual-activity `MAD`, major shift frequency per minute, average shift interval, and long static-hold ratio (with explicit non-creative-metric disclaimers).
  - Added optional **`--expected-color-space`** (e.g., `bt709`) enforcement plus separate `video_duration_s` / `audio_duration_s` reporting with AAC priming overrun warnings and strict numeric argument validation.
- **`scripts/normalize_vo.py`**:
  - Added pure-Python, low-memory (`array.array("h")`), breath-safe internal pause capping (**`--max-internal-pause`**, `30 ms` speech-edge safety pads + `14 ms` equal-power crossfades across capped silence seams, zero extra dependencies).
  - Added strictly bounded formant-preserving pacing (**`--tempo`** in `[0.85, 1.25]` via `librubberband`, checking exact filter availability upfront and failing cleanly with `MISSING_FILTER` on stripped FFmpeg builds).
- **`scripts/align_captions.py`**:
  - Added **`--asr-prompt`** domain vocabulary/proper-noun hinting for offline `faster-whisper` and `whisper-cpp`.
  - Added FFmpeg `16 kHz` mono `f32le` PCM pre-decoding (and empty-file validation) for `faster-whisper` to avoid Windows Python 3.13 PyAV container `metadata_errors` crashes.

### Reusable Remotion Primitives & Examples (`assets/remotion-primitives/`, `examples/`)
- **`StagePipeline.tsx`**: Added optional deterministic `showDataPulse` animated optical packets across connectors and `activeStageIndex` highlighting so architecture diagrams read as active execution flows rather than static cards.
- **`WordCaptionBar.tsx`**: Added optional `variant="floating"` translucent cinema pill styling and `hideAfterFrame` automatic cutoff to clear closing attribution credits.
- **`ViewportFrame.tsx`**: Added optional `chrome="minimal"` and `chrome="none"` modes alongside the default `"terminal"` chrome for clean light-mode and editorial UI staging.
- **`designTokens.ts`**: Added optional neutral `LIGHT_EDITORIAL_PRESET` alongside `DEFAULT_STUDIO_THEME` and `WARM_EDITORIAL_PRESET`.
- **`examples/MultiFormatDemo.tsx`**: Updated to showcase `StagePipeline` data pulses, `LIGHT_EDITORIAL_PRESET`, and adaptive floating captions across `16:9`, `9:16`, and `1:1`.

### Filmmaking Workflow, Reference Playbooks & Templates (`SKILL.md`, `references/`, `assets/templates/`)
- **Creative Direction & Competitive Hackathon Balance (`SKILL.md`, `references/creative-direction.md`):** Documented the Dual-Channel Split Principle, contextual anti-slideshow visual density guidance (`~1.5–3.0 s` starting range for energetic acts), competitive technical hackathon architecture balance (contextual `~15–25%` starting range distributed directly alongside live UI flows + sanitized deployment proof + honest refusal/infeasibility boundaries), and the Creative Overhaul Protocol.
- **Audio, Narration & Captions (`references/audio-and-captions.md`):** Added the decoupled Narration-First Gate (standalone voice-only masters + combined preview + phonetic `tts_text` vs canonical display spelling), replaced blanket time-stretch prohibition with a 3-tier pacing hierarchy (script edit -> pause cap -> bounded `librubberband` with mandatory ASR + listening check), added multi-movement licensed studio music + illustrative frequency-aware vocal-pocket ducking (`900–3600 Hz`, tuned by ear), and documented exact-sample-count mastering against AAC priming overruns.
- **Motion, UI Capture & CPU/Windows Rendering (`references/motion-techniques.md`, `references/annotation-tracking.md`, `references/cpu-windows-optimization.md`):** Added Playwright DPR 2 HiDPI capture + DOM bounding-box JSON extraction, recording scrollbar/toast hygiene, dedicated `<Sequence>` blocks per trimmed `<Video>` sub-clip, flash-free polarity transitions, deterministic 3D SVG projection, offline 3D pre-renders + camera track JSON, Fixed Map Plates, `@remotion/gsap` `{ dependencies }` typing, batch `@remotion/renderer` QA still rendering, and portable project-local full FFmpeg RGB `gbrp` cinema finishing.
- **Truthfulness & Security (`references/product-verification.md`):** Added structured Claim-Evidence & Forbidden-Claims Registry, real vs synthetic vs conceptual plate transparency, sanitized live deployment proof rules, and third-party skill installer / transitive non-commercial model-weight license vetting.
- **Templates, Evals & Regression Tests:** Extended pre-production/QA templates (`qa-checklist`, `asset-manifest`, `voiceover-script`, `audio-design`, `creative-direction`, `recording-guide`, `final-report`), expanded `evals/` to `10` task scenarios and `26` trigger queries with automatic version-sync verification, and added regression tests for white-flash detection, static-hold pacing analysis, BT.709 color validation, internal pause capping, tempo bounds, and cross-project portability guards.

## v1.2.1 — SHA-256 Repository CI Checkout Fix
- Updated `.github/workflows/validate.yml` to initialize Git with `--object-format=sha256` when checking out commits from this SHA-256 GitHub repository across both `ubuntu-latest` and `windows-latest`.

## v1.2.0 — Public Agent Skills Ecosystem Release

### Packaging, Distribution & Community Standards
- Moved canonical skill location to `skills/cinematic-product-filmmaking/` (`git mv`) to match standard `vercel-labs/skills` and `agentskills.io` container discovery.
- Published under the **MIT License** (`LICENSE` at both repository root and installed skill root; `license: MIT` added to `SKILL.md` frontmatter).
- Added public repository onboarding (`README.md`, `CONTRIBUTING.md`, `SECURITY.md`, GitHub issue/PR templates) and cross-platform GitHub Actions CI (`.github/workflows/validate.yml` running on `ubuntu-latest` and `windows-latest`).
- Updated `SKILL.md` with agent-agnostic tooling assumptions and first-use environment readiness discovery for greenfield vs. existing Remotion workspaces.

### Verification & Script Bugfixes
- **`scripts/align_captions.py`**:
  - Rejected negative global timeline frame offsets (`scene_start_frame - cumulative_overlap_frames < 0`).
  - Rejected words and intervals falling outside the trimmed clip range `[trim_before_s, trim_before_s + duration_s]`.
  - Rejected out-of-order clauses and multi-frame cross-clause overlaps explicitly instead of clamping backward intervals silently.
- **`tests/run_remotion_qa.py`**:
  - Upgraded `SourceMagnifier` sync verification from static solid-color footage to frame-varying `demo_clip.mp4` frames (`frames 2` and `6` at `playbackRate=1.5` and `trimBeforeSeconds=0.1`), proving pixel-accurate frame advancement (`max_delta <= 1`).

## v1.1.0 — Independent Audit Remediation & Production Hardening

### Security, Trust Boundaries & Reliability (P0 Fixes)
- **`scripts/inspect_media.py`**:
  - Added strict validation rejecting non-finite, negative, and out-of-range `--timestamps` (optional `--allow-end-clamp`), staging extracted frames via atomic temp files with non-empty + Pillow/signature decodability verification (zero stale-file false passes).
  - Replaced `-r` synthetic frame sampling and full-res temporary PNG dumps in `--scan-motion` with `ffprobe` packet PTS extraction (`CFR` & `VFR` aware) + `scale ... rawvideo gray8` pipe scanning, keeping motion timestamps strictly within `[0, duration]` and adding `--roi` / `--roi-normalized` UI control isolation plus explicit motion scope warnings.
  - Added display rotation extraction, aspect ratio summary, audio-free stream handling, and structured JSON errors (`exit 1`).
- **`scripts/normalize_vo.py`**:
  - Enforced non-destructive defaults (refuses `input_dir == output_dir` collisions and pre-existing output overwrites unless `--overwrite` is explicitly passed) and atomic temp-file writes.
  - Added FFmpeg pre-decoding supporting 16/24/32-bit WAV and common compressed audio inputs (`.mp3`, `.m4a`, `.flac`, `.ogg`), silent/corrupt/empty detection preventing infinite `loudnorm` exceptions, configurable `--channels` (`1|2|keep`), finite-metric checks, reporting of `normalization_mode` (`linear` vs `dynamic`), and achieved LUFS/true-peak verification.
- **`scripts/align_captions.py`**:
  - Rejected negative/non-finite/reversed ASR timestamps and source-duration overruns; normalized repeated whitespace (`re.split(r"\s+", ...)` eliminating empty caption tokens); guaranteed strictly non-overlapping word frame intervals even on short clauses.
  - Added lazy source waveform loading (skips FFmpeg/WAV reads completely for ASR-only runs), explicit timeline coordinate transform metadata (`trim_before_s`, `playback_rate`, `scene_start_frame`, `cumulative_overlap_frames`), optional local ASR CLI wrapper (`--transcribe-tool` without auto-downloading weights), `--phrase-fallback`, Unicode/non-Latin word weighting, and `--srt` / `--vtt` exporters.
- **`scripts/verify_render.py`**:
  - Upgraded from metadata dumper to specification-driven validator enforcing dimensions, fractional/integer FPS, frame count, duration tolerance, video/audio codecs, `pix_fmt`, sample rate, channel count, configurable `--allow-no-audio`, LUFS window, true-peak ceiling, PCM sample clipping scan, black-frame run detection (compatible with stripped Remotion FFmpeg via rawvideo pipe), unexpected long-silence detection, and SHA-256 checksums, cleanly separating `warnings` from hard `failures` and setting `"visual_quality_verified": false`.

### Generalized Remotion Primitives & Workflow Unification
- Added `assets/remotion-primitives/designTokens.ts` (`DEFAULT_STUDIO_THEME`, optional `WARM_EDITORIAL_PRESET`, `getSafeArea`, `secToFrames`, `responsivePx`).
- Generalized all 9 components to use neutral tokens, `useId()` unique SVG IDs (`ArchitecturalGrid`), seconds-based FPS-agnostic timing, text-overflow guards, responsive portrait/square stacking (`StagePipeline`, `WordCaptionBar`), RTL `dir="auto"` + `aria-live="polite"` accessibility (`WordCaptionBar`), edge-clamped placement (`TrackedAnnotation`, `SourceMagnifier`), and full `trimBeforeSeconds` + `playbackRate` + `parentTimelineOffsetFrames` sync inside `SourceMagnifier`.
- Resolved every contradictory LUFS/coordinate/FPS/media-tag instruction across `references/` and `assets/templates/`, expanded creative & film craft guidance (`references/creative-direction.md`), and added trust boundaries & licensing guidance (`references/product-verification.md`).

### Validation, Packaging & Evaluation Infrastructure
- Added reproducible unit & synthetic-media integration tests + multi-aspect Remotion smoke render runner (`tests/`), Agent Skills activation & task evaluation suites (`evals/`), minimal runnable component example (`examples/MultiFormatDemo.tsx`), `README.md`, and upgrade/rollback protocol.

## v1.0.0 — Initial Release
- Initial extraction from a real product film production (`SKILL.md`, 7 references, 5 scripts, 9 Remotion primitives, 8 templates).
