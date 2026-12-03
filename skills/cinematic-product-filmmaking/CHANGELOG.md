# Changelog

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
