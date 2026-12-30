"""Configurable audio mastering profiles, stem overlap/masking diagnostics, and timeline mixer (WP05).

Design rules:
  - Distinguishes formal standards (EBU R128 v5.0 / ITU-R BS.1770-5) from platform playback
    recommendations (YouTube/Spotify/Apple Podcasts) and creative preferences.
  - Never claims formal broadcast compliance or perceived listening quality from meters alone.
  - Uses streaming low-memory PCM reads for stem overlap/masking analysis (preserves WP00.5 bounds).
  - Never attempts fake dialogue isolation from an already-mixed soundtrack without a real
    source-separation model; requires separate stems for stem diagnostics & sidechain ducking.
"""

from __future__ import annotations

import array
from dataclasses import dataclass
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import wave

from . import ValidationError
from .media_utils import _iter_wav_pcm_chunks
from .schema import FilmProject, GlobalAudioTrack
from .security import PermissionPolicy, ensure_within_root, open_streaming_subprocess, run_subprocess_safe


@dataclass(frozen=True)
class MasteringProfile:
    profile_id: str
    label: str
    target_lufs: float
    target_tp_dbtp: float
    target_lra: float
    tolerance_lu: float
    source_authority: str
    applicability: str
    formal_standard: bool
    compliance_note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "label": self.label,
            "target_lufs": self.target_lufs,
            "target_tp_dbtp": self.target_tp_dbtp,
            "target_lra": self.target_lra,
            "tolerance_lu": self.tolerance_lu,
            "source_authority": self.source_authority,
            "applicability": self.applicability,
            "formal_standard": self.formal_standard,
            "compliance_note": self.compliance_note,
        }


MASTERING_PROFILES: dict[str, MasteringProfile] = {
    "general_web_video": MasteringProfile(
        profile_id="general_web_video",
        label="General Web Video",
        target_lufs=-14.0,
        target_tp_dbtp=-1.0,
        target_lra=11.0,
        tolerance_lu=1.5,
        source_authority="Platform playback normalization guidance (e.g., YouTube/Spotify ~-14 LUFS ceiling)",
        applicability="Mixed web/launch videos uploaded to streaming video platforms that attenuate above target.",
        formal_standard=False,
        compliance_note="Platform guideline target only; not a formal broadcast standard.",
    ),
    "dialogue_explainer": MasteringProfile(
        profile_id="dialogue_explainer",
        label="Dialogue-Focused Explainer / Podcast",
        target_lufs=-16.0,
        target_tp_dbtp=-1.7,
        target_lra=14.0,
        tolerance_lu=1.0,
        source_authority="Apple Podcasts / spoken-word delivery convention (-16 LUFS +/- 1 LU; -1.7 dBTP WAV headroom & LRA 14 for post-AAC <= -1.0 dBTP linear preservation)",
        applicability="Narration-led explainers, tutorials, demos, and spoken educational films.",
        formal_standard=False,
        compliance_note="Measured loudness does NOT prove speech intelligibility; inspect voice clarity and isolated-stem DMR directly.",
    ),
    "social_media": MasteringProfile(
        profile_id="social_media",
        label="Mobile / Social Media Feed",
        target_lufs=-14.0,
        target_tp_dbtp=-1.0,
        target_lra=8.0,
        tolerance_lu=1.5,
        source_authority="Industry mobile-feed playback convention (reduced dynamic range for noisy environments)",
        applicability="Short-form portrait/square feeds viewed on phone speakers.",
        formal_standard=False,
        compliance_note="Advisory target; aggressive limiting can cause listener fatigue and distortion.",
    ),
    "broadcast_ebu_r128": MasteringProfile(
        profile_id="broadcast_ebu_r128",
        label="Broadcast-Oriented (EBU R128 Target)",
        target_lufs=-23.0,
        target_tp_dbtp=-1.0,
        target_lra=11.0,
        tolerance_lu=0.5,
        source_authority="EBU R128 v5.0 (Nov 2023) / ITU-R BS.1770-5 (Nov 2023)",
        applicability="Long-form broadcast-oriented deliverables requesting -23.0 LUFS target alignment.",
        formal_standard=True,
        compliance_note=(
            "Aligns to EBU R128 integrated loudness and true-peak targets ONLY; formal broadcast compliance "
            "requires full EBU Tech 3341/3342/3344 verification and authorized broadcast QC."
        ),
    ),
    "music_led": MasteringProfile(
        profile_id="music_led",
        label="Music-Led Motion / Film",
        target_lufs=-14.5,
        target_tp_dbtp=-1.0,
        target_lra=14.0,
        tolerance_lu=1.5,
        source_authority="Streaming playback guidance preserving wider musical dynamic range",
        applicability="Music-driven motion design, brand teasers, and visual essays where dynamic contrast matters.",
        formal_standard=False,
        compliance_note="Wider LRA target preserves musical builds and quiet breaks; tune creatively to brief.",
    ),
}


def resolve_mastering_profile(
    profile_id: str | None,
    *,
    custom_lufs: float | None = None,
    custom_tp: float | None = None,
    custom_lra: float | None = None,
    custom_tolerance: float | None = None,
) -> MasteringProfile:
    if profile_id is None or profile_id == "custom":
        return MasteringProfile(
            profile_id="custom",
            label="Custom User-Defined Profile",
            target_lufs=-16.0 if custom_lufs is None else float(custom_lufs),
            target_tp_dbtp=-1.5 if custom_tp is None else float(custom_tp),
            target_lra=11.0 if custom_lra is None else float(custom_lra),
            tolerance_lu=1.5 if custom_tolerance is None else float(custom_tolerance),
            source_authority="User-supplied custom parameters",
            applicability="Project-specific delivery target",
            formal_standard=False,
            compliance_note="Custom user parameters; not certified against external broadcast specs.",
        )
    if profile_id not in MASTERING_PROFILES:
        raise ValidationError(
            "UNKNOWN_AUDIO_PROFILE",
            f"Unknown mastering profile '{profile_id}'; available: {sorted(MASTERING_PROFILES)} or 'custom'.",
        )
    base = MASTERING_PROFILES[profile_id]
    return MasteringProfile(
        profile_id=base.profile_id,
        label=base.label,
        target_lufs=base.target_lufs if custom_lufs is None else float(custom_lufs),
        target_tp_dbtp=base.target_tp_dbtp if custom_tp is None else float(custom_tp),
        target_lra=base.target_lra if custom_lra is None else float(custom_lra),
        tolerance_lu=base.tolerance_lu if custom_tolerance is None else float(custom_tolerance),
        source_authority=base.source_authority,
        applicability=base.applicability,
        formal_standard=base.formal_standard and all(x is None for x in (custom_lufs, custom_tp, custom_lra)),
        compliance_note=base.compliance_note,
    )


def _validate_finite_float(val: Any, name: str, *, lo: float | None = None, hi: float | None = None, allow_zero: bool = True) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValidationError("INVALID_AUDIO_PARAM", f"{name} must be a finite number, got {val!r}")
    f = float(val)
    if not allow_zero and f == 0.0:
        raise ValidationError("INVALID_AUDIO_PARAM", f"{name} must be non-zero, got {val!r}")
    if lo is not None and f < lo:
        raise ValidationError("INVALID_AUDIO_PARAM", f"{name} must be >= {lo}, got {f}")
    if hi is not None and f > hi:
        raise ValidationError("INVALID_AUDIO_PARAM", f"{name} must be <= {hi}, got {f}")
    return f


def _decode_stem_to_energy_windows(
    ffmpeg: str,
    stem_path: Path,
    *,
    hop_s: float = 0.05,
    inspect_sr: int = 16000,
    timeout_s: float = 120.0,
    max_decoded_bytes: int = 256 * 1024 * 1024,
) -> dict[str, Any]:
    """Stream-decode an audio stem directly via FFmpeg WAV pipe (zero temp disk files, bounded bytes).

    Decodes to 2-channel 16-bit PCM so stereo phase-inverted stems NEVER cancel out during energy measurement:
      - Primary window energy uses mean stereo channel power: 0.5 * (L^2 + R^2) / 32768^2.
      - Secondary mono-sum power ((L + R)/2)^2 / 32768^2 tracks stereo phase-cancellation risk.
    """
    hop_s = _validate_finite_float(hop_s, "hop_s", lo=0.005, hi=5.0, allow_zero=False)
    if isinstance(inspect_sr, bool) or not isinstance(inspect_sr, int) or inspect_sr < 8000 or inspect_sr > 96000:
        raise ValidationError("INVALID_AUDIO_PARAM", f"inspect_sr must be int in [8000, 96000], got {inspect_sr!r}")
    hop_frames = max(1, int(round(inspect_sr * hop_s)))
    hop_bytes = hop_frames * 4  # 2 channels * 2 bytes (s16le)
    norm_div = 32768.0 * 32768.0

    rms_windows: list[float] = []
    mean_sq_windows: list[float] = []
    tot_stereo_sq = 0.0
    tot_mono_sq = 0.0
    tot_frames = 0
    max_abs = 0
    pcm_buf = bytearray()

    def _consume_frames(raw_bytes: bytes) -> None:
        nonlocal tot_stereo_sq, tot_mono_sq, tot_frames, max_abs
        arr = array.array("h")
        arr.frombytes(raw_bytes)
        if sys.byteorder != "little":
            arr.byteswap()
        n_f = len(arr) // 2
        if n_f <= 0:
            return
        left = arr[0::2]
        right = arr[1::2]
        w_st_sq = 0.0
        w_mo_sq = 0.0
        for l_v, r_v in zip(left, right):
            al = -l_v if l_v < 0 else l_v
            ar = -r_v if r_v < 0 else r_v
            if al > max_abs:
                max_abs = al
            if ar > max_abs:
                max_abs = ar
            w_st_sq += 0.5 * (l_v * l_v + r_v * r_v)
            m_v = 0.5 * (l_v + r_v)
            w_mo_sq += m_v * m_v
        tot_stereo_sq += w_st_sq
        tot_mono_sq += w_mo_sq
        tot_frames += n_f
        msq = (w_st_sq / n_f) / norm_div
        mean_sq_windows.append(msq)
        rms_windows.append(round(20.0 * math.log10(max(math.sqrt(msq), 1e-9)), 2))

    cmd = [
        ffmpeg, "-hide_banner", "-v", "error", "-i", str(stem_path),
        "-vn", "-ar", str(inspect_sr), "-ac", "2", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
    ]
    with open_streaming_subprocess(
        cmd,
        timeout_s=timeout_s,
        max_stdout_bytes=max_decoded_bytes,
        chunk_size=65536,
    ) as stream:
        for chunk in _iter_wav_pcm_chunks(stream.iter_chunks()):
            pcm_buf.extend(chunk)
            while len(pcm_buf) >= hop_bytes:
                _consume_frames(bytes(pcm_buf[:hop_bytes]))
                del pcm_buf[:hop_bytes]
    res = stream.result
    if res is None or res.status != "completed" or res.returncode != 0:
        detail = "" if res is None else f"status={res.status} rc={res.returncode} reason={res.incomplete_reason} stderr={res.stderr_excerpt[:240]}"
        raise RuntimeError(f"Failed decoding stem {stem_path}: {detail}")

    # Flush trailing partial window (aligned to 4-byte stereo frame)
    usable_rem = (len(pcm_buf) // 4) * 4
    if usable_rem > 0:
        _consume_frames(bytes(pcm_buf[:usable_rem]))

    dur_s = tot_frames / float(inspect_sr)
    if tot_frames == 0:
        ov_rms_db = -180.0
        ov_peak_db = -180.0
        stereo_vs_mono_db = 0.0
    else:
        ov_rms = math.sqrt((tot_stereo_sq / tot_frames) / norm_div)
        ov_peak = max_abs / 32768.0
        ov_rms_db = round(20.0 * math.log10(max(ov_rms, 1e-9)), 2)
        ov_peak_db = round(20.0 * math.log10(max(ov_peak, 1e-9)), 2)
        if tot_stereo_sq > 1e-6:
            stereo_vs_mono_db = round(10.0 * math.log10(tot_stereo_sq / max(tot_mono_sq, 1e-12)), 2)
        else:
            stereo_vs_mono_db = 0.0

    return {
        "rms_windows": rms_windows,
        "mean_sq_windows": mean_sq_windows,
        "overall_rms_dbfs": ov_rms_db,
        "peak_dbfs": ov_peak_db,
        "total_frames": tot_frames,
        "duration_s": round(dur_s, 6),
        "sample_rate": inspect_sr,
        "stereo_vs_mono_delta_db": stereo_vs_mono_db,
        "stereo_cancellation_detected": stereo_vs_mono_db >= 6.0,
    }


def _decode_stem_to_mono_energy_windows(
    ffmpeg: str,
    stem_path: Path,
    *,
    hop_s: float = 0.05,
    inspect_sr: int = 16000,
    timeout_s: float = 120.0,
) -> tuple[list[float], list[float], float, float]:
    """Backward-compatible wrapper returning (window_rms_dbfs, window_mean_sq_norm, overall_rms_dbfs, peak_dbfs)."""
    d = _decode_stem_to_energy_windows(ffmpeg, stem_path, hop_s=hop_s, inspect_sr=inspect_sr, timeout_s=timeout_s)
    return d["rms_windows"], d["mean_sq_windows"], d["overall_rms_dbfs"], d["peak_dbfs"]


def _decode_stem_to_mono_rms_windows(
    ffmpeg: str,
    stem_path: Path,
    *,
    hop_s: float = 0.05,
    inspect_sr: int = 16000,
    timeout_s: float = 120.0,
) -> tuple[list[float], float, float]:
    """Stream-decode any audio stem and return (window_rms_dbfs, overall_rms_dbfs, peak_dbfs)."""
    d = _decode_stem_to_energy_windows(ffmpeg, stem_path, hop_s=hop_s, inspect_sr=inspect_sr, timeout_s=timeout_s)
    return d["rms_windows"], d["overall_rms_dbfs"], d["peak_dbfs"]


def _extract_speech_phrase_spans(
    rms_windows: list[float],
    *,
    hop_s: float = 0.05,
    activity_thresh_db: float = -42.0,
    merge_gap_s: float = 0.55,
    min_phrase_s: float = 0.10,
) -> list[tuple[float, float]]:
    """Group active speech RMS windows into contiguous phrase spans, merging short inter-word pauses."""
    raw_spans: list[tuple[float, float]] = []
    start_i: int | None = None
    for i, db in enumerate(rms_windows):
        if db > activity_thresh_db:
            if start_i is None:
                start_i = i
        elif start_i is not None:
            raw_spans.append((start_i * hop_s, i * hop_s))
            start_i = None
    if start_i is not None:
        raw_spans.append((start_i * hop_s, len(rms_windows) * hop_s))
    if not raw_spans:
        return []
    merged: list[tuple[float, float]] = [raw_spans[0]]
    for s, e in raw_spans[1:]:
        ps, pe = merged[-1]
        if s - pe <= merge_gap_s:
            merged[-1] = (ps, e)
        else:
            merged.append((s, e))
    return [(round(s, 4), round(e, 4)) for s, e in merged if (e - s) >= min_phrase_s]


def _build_phrase_ducking_points(
    phrase_spans: list[tuple[float, float]],
    *,
    duck_db: float = -7.5,
    pre_ramp_s: float = 0.12,
    recover_s: float = 0.55,
    total_dur_s: float = 0.0,
) -> tuple[dict[str, float], ...]:
    """Compile phrase spans into non-pumping piecewise-linear gain automation points."""
    if not phrase_spans:
        return ()
    # Merge spans whose pre/recover ramps would overlap so automation stays monotonic and click-free
    clean_spans: list[tuple[float, float]] = []
    for s, e in sorted(phrase_spans):
        if e <= s:
            continue
        if clean_spans and (s - pre_ramp_s) <= (clean_spans[-1][1] + recover_s):
            clean_spans[-1] = (clean_spans[-1][0], max(clean_spans[-1][1], e))
        else:
            clean_spans.append((s, e))
    pts: list[dict[str, float]] = [{"time_s": 0.0, "gain_db": 0.0}]
    for s, e in clean_spans:
        s_clamped = max(0.0, s)
        e_clamped = min(total_dur_s, e) if total_dur_s > 0 else e
        if e_clamped <= s_clamped:
            continue
        t_pre = max(0.0, s_clamped - pre_ramp_s)
        t_rec = e_clamped + recover_s if total_dur_s <= 0 else min(total_dur_s, e_clamped + recover_s)
        if t_pre > pts[-1]["time_s"] + 1e-4:
            pts.append({"time_s": round(t_pre, 4), "gain_db": 0.0})
        else:
            # Speech starts right at 0.0s: start already ducked
            pts[-1] = {"time_s": pts[-1]["time_s"], "gain_db": round(duck_db, 3)}
        if s_clamped > pts[-1]["time_s"] + 1e-4:
            pts.append({"time_s": round(s_clamped, 4), "gain_db": round(duck_db, 3)})
        if e_clamped > pts[-1]["time_s"] + 1e-4:
            pts.append({"time_s": round(e_clamped, 4), "gain_db": round(duck_db, 3)})
        if t_rec > pts[-1]["time_s"] + 1e-4:
            pts.append({"time_s": round(t_rec, 4), "gain_db": 0.0})
    return tuple(pts)


VALID_NARRATION_INTENTS = frozenset({"narrated", "music_led", "unknown", "auto"})


def analyze_stem_overlap_and_masking(
    dialogue_stem: Path,
    music_stem: Path,
    *,
    ffmpeg: str,
    activity_thresh_db: float = -42.0,
    hop_s: float = 0.05,
    min_safe_dmr_db: float = 8.0,
    phrase_merge_gap_s: float = 0.55,
    min_masking_interval_s: float = 0.25,
    expected_duration_s: float | None = None,
    duration_tolerance_s: float = 0.15,
    allow_silence_padding: bool = False,
    narration_intent: str = "auto",
    brief_allows_music_dominant: bool = False,
    timeout_s: float = 120.0,
    max_decoded_bytes: int = 256 * 1024 * 1024,
) -> dict[str, Any]:
    """Compare separate timeline-aligned dialogue and music stems for coverage, energy-domain active RMS, per-phrase DMR, and masking risks.

    Design guarantees:
      - Never silently truncates analysis to the shorter stem when durations mismatch beyond duration_tolerance_s.
      - Separates declared narration_intent ('narrated' | 'music_led' | 'unknown') from detected speech activity.
      - Uses stereo channel power (0.5*(L^2+R^2)) so phase-inverted stereo stems cannot cancel to false +inf DMR.
      - Streams directly from FFmpeg WAV pipe with zero temporary disk WAV files and bounded decoded bytes.
      - Explicitly notes that broadband RMS is NOT certified speech intelligibility and that SFX/ambience beds
        and waveform correspondence to the final delivered MP4 are unverified unless supplied separately.
    """
    if not dialogue_stem.is_file() or not music_stem.is_file():
        raise ValidationError("MISSING_STEM_FILE", "Both separate dialogue_stem and music_stem files are required.")

    hop_s = _validate_finite_float(hop_s, "hop_s", lo=0.005, hi=5.0, allow_zero=False)
    activity_thresh_db = _validate_finite_float(activity_thresh_db, "activity_thresh_db", lo=-120.0, hi=0.0)
    min_safe_dmr_db = _validate_finite_float(min_safe_dmr_db, "min_safe_dmr_db", lo=-40.0, hi=60.0)
    phrase_merge_gap_s = _validate_finite_float(phrase_merge_gap_s, "phrase_merge_gap_s", lo=0.0, hi=30.0)
    min_masking_interval_s = _validate_finite_float(min_masking_interval_s, "min_masking_interval_s", lo=0.0, hi=30.0)
    duration_tolerance_s = _validate_finite_float(duration_tolerance_s, "duration_tolerance_s", lo=0.0, hi=5.0)
    timeout_s = _validate_finite_float(timeout_s, "timeout_s", lo=0.1, hi=7200.0, allow_zero=False)
    if expected_duration_s is not None:
        expected_duration_s = _validate_finite_float(expected_duration_s, "expected_duration_s", lo=0.01, hi=86400.0, allow_zero=False)
    if narration_intent not in VALID_NARRATION_INTENTS:
        raise ValidationError(
            "INVALID_AUDIO_PARAM",
            f"narration_intent must be one of {sorted(VALID_NARRATION_INTENTS)}, got {narration_intent!r}",
        )
    resolved_intent = "unknown" if narration_intent == "auto" else narration_intent

    d_info = _decode_stem_to_energy_windows(ffmpeg, dialogue_stem, hop_s=hop_s, timeout_s=timeout_s, max_decoded_bytes=max_decoded_bytes)
    m_info = _decode_stem_to_energy_windows(ffmpeg, music_stem, hop_s=hop_s, timeout_s=timeout_s, max_decoded_bytes=max_decoded_bytes)

    d_win: list[float] = list(d_info["rms_windows"])
    d_msq: list[float] = list(d_info["mean_sq_windows"])
    d_rms: float = d_info["overall_rms_dbfs"]
    d_peak: float = d_info["peak_dbfs"]
    d_dur_s: float = d_info["duration_s"]

    m_win: list[float] = list(m_info["rms_windows"])
    m_msq: list[float] = list(m_info["mean_sq_windows"])
    m_rms: float = m_info["overall_rms_dbfs"]
    m_peak: float = m_info["peak_dbfs"]
    m_dur_s: float = m_info["duration_s"]

    diff_s = abs(d_dur_s - m_dur_s)
    max_stem_dur_s = max(d_dur_s, m_dur_s)
    min_stem_dur_s = min(d_dur_s, m_dur_s)
    ref_dur_s = expected_duration_s if expected_duration_s is not None else max_stem_dur_s
    coverage_ratio = round(min_stem_dur_s / ref_dur_s, 4) if ref_dur_s > 0 else 0.0

    alignment_status = "aligned"
    alignment_reason: str | None = None
    silence_padding_applied = "none"
    findings: list[dict[str, Any]] = []

    # 1. Empty stem guard (never silently pad or pass empty stems!)
    if d_info["total_frames"] == 0 or m_info["total_frames"] == 0:
        alignment_status = "empty_stem"
        empty_which = [
            nm for nm, cnt in (("dialogue_stem", d_info["total_frames"]), ("music_stem", m_info["total_frames"])) if cnt == 0
        ]
        alignment_reason = f"Zero audio frames decoded from {', '.join(empty_which)}."
        findings.append({
            "finding_code": "AUDIO_STEM_EMPTY_OR_UNDECODABLE",
            "severity": "error",
            "target": {"kind": "isolated_stems", "empty_stems": empty_which},
            "evidence": {"dialogue_duration_s": d_dur_s, "music_duration_s": m_dur_s},
            "measurement_method": "streaming_wav_stem_decode",
            "profile_threshold": {"min_frames": 1},
            "confidence_limitations": "Cannot establish dialogue-to-music balance when a supplied stem is empty.",
            "suggested_correction": "Verify isolated stem export paths and re-export non-empty timeline-aligned WAV stems.",
            "requires_human_approval": False,
        })
    # 2. Stem-to-stem duration alignment check
    elif diff_s > duration_tolerance_s and not allow_silence_padding:
        alignment_status = "duration_mismatch"
        shorter = "dialogue_stem" if d_dur_s < m_dur_s else "music_stem"
        alignment_reason = (
            f"Stem durations differ by {diff_s:.3f}s (dialogue={d_dur_s:.3f}s, music={m_dur_s:.3f}s; "
            f"tolerance={duration_tolerance_s:.3f}s; {shorter} covers only {coverage_ratio * 100:.1f}%). "
            "Refusing to silently truncate analysis to the shorter stem."
        )
        findings.append({
            "finding_code": "AUDIO_STEM_DURATION_MISMATCH",
            "severity": "error",
            "target": {"kind": "isolated_stems", "shorter_stem": shorter},
            "evidence": {
                "dialogue_duration_s": round(d_dur_s, 4),
                "music_duration_s": round(m_dur_s, 4),
                "duration_diff_s": round(diff_s, 4),
                "coverage_ratio": coverage_ratio,
            },
            "measurement_method": "stem_duration_alignment_check",
            "profile_threshold": {"duration_tolerance_s": duration_tolerance_s},
            "confidence_limitations": "Without confirmed t=0 alignment, truncating to min(len) hides masking in uncovered sections.",
            "suggested_correction": (
                "Export both stems to the full timeline length, or pass allow_silence_padding=True (--allow-silence-padding) "
                "ONLY when both stems are confirmed aligned at timeline t=0 and tail silence is intentional."
            ),
            "requires_human_approval": False,
        })
    # 3. Expected project / delivered-artifact duration check (when provided)
    elif expected_duration_s is not None:
        d_over = d_dur_s - expected_duration_s > duration_tolerance_s
        m_over = m_dur_s - expected_duration_s > duration_tolerance_s
        d_short = expected_duration_s - d_dur_s > duration_tolerance_s
        m_short = expected_duration_s - m_dur_s > duration_tolerance_s
        if d_over or m_over or ((d_short or m_short) and not allow_silence_padding):
            alignment_status = "expected_duration_mismatch"
            alignment_reason = (
                f"Supplied stems (dialogue={d_dur_s:.3f}s, music={m_dur_s:.3f}s) do not match expected timeline/artifact "
                f"duration {expected_duration_s:.3f}s within +/-{duration_tolerance_s:.3f}s."
            )
            findings.append({
                "finding_code": "AUDIO_STEM_EXPECTED_DURATION_MISMATCH",
                "severity": "error",
                "target": {"kind": "isolated_stems"},
                "evidence": {
                    "dialogue_duration_s": round(d_dur_s, 4),
                    "music_duration_s": round(m_dur_s, 4),
                    "expected_duration_s": round(expected_duration_s, 4),
                    "duration_tolerance_s": duration_tolerance_s,
                },
                "measurement_method": "stem_vs_expected_duration_check",
                "profile_threshold": {"duration_tolerance_s": duration_tolerance_s},
                "confidence_limitations": "Stems whose duration disagrees with the delivered video/project may belong to a different cut.",
                "suggested_correction": "Supply isolated stems exported from the exact delivered timeline (or enable --allow-silence-padding for shorter t=0-aligned stems).",
                "requires_human_approval": False,
            })

    # If alignment failed, return INCONCLUSIVE immediately (never report a misleading PASS on truncated evidence!)
    if alignment_status != "aligned":
        inconclusive_status = "inconclusive_empty_stem" if alignment_status == "empty_stem" else "inconclusive_stem_duration_mismatch"
        stem_coverage = {
            "dialogue_duration_s": round(d_dur_s, 4),
            "music_duration_s": round(m_dur_s, 4),
            "expected_duration_s": round(expected_duration_s, 4) if expected_duration_s is not None else None,
            "duration_diff_s": round(diff_s, 4),
            "duration_tolerance_s": duration_tolerance_s,
            "analyzed_duration_s": 0.0,
            "coverage_ratio": coverage_ratio,
            "silence_padding_applied": "none",
            "alignment_status": alignment_status,
            "correspondence_to_delivered_mix": "unverified_isolated_stems_only",
            "additional_beds_evaluated": False,
            "sfx_and_ambience_note": "Only the supplied dialogue and music stems were inspected; separate SFX/Foley and ambience stems are not evaluated.",
        }
        return {
            "requires_separate_stems": True,
            "source_separation_used": False,
            "hop_s": hop_s,
            "activity_thresh_db": activity_thresh_db,
            "narration_intent": resolved_intent,
            "speech_activity_detected": None,
            "stem_coverage": stem_coverage,
            "stereo_diagnostics": {
                "dialogue_stereo_vs_mono_delta_db": d_info["stereo_vs_mono_delta_db"],
                "music_stereo_vs_mono_delta_db": m_info["stereo_vs_mono_delta_db"],
                "stereo_cancellation_detected": bool(d_info["stereo_cancellation_detected"] or m_info["stereo_cancellation_detected"]),
            },
            "dialogue_overall_rms_dbfs": d_rms,
            "dialogue_peak_dbfs": d_peak,
            "dialogue_active_mean_rms_dbfs": None,
            "dialogue_active_s": 0.0,
            "music_overall_rms_dbfs": m_rms,
            "music_peak_dbfs": m_peak,
            "music_only_mean_rms_dbfs": None,
            "music_only_s": 0.0,
            "music_overlap_mean_rms_dbfs": None,
            "overlap_s": 0.0,
            "dialogue_to_music_ratio_mean_db": None,
            "dialogue_to_music_ratio_min_db": None,
            "per_phrase_dmr": [],
            "worst_phrase_dmr_db": None,
            "short_masking_windows_count": 0,
            "short_masking_total_s": 0.0,
            "dialogue_foreground_evaluation": {
                "applicable": resolved_intent != "music_led",
                "status": inconclusive_status,
                "narration_intent": resolved_intent,
                "speech_activity_detected": None,
                "active_dmr_db": None,
                "worst_phrase_dmr_db": None,
                "speech_free_music_recovery_db": None,
                "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
                "guidance": alignment_reason,
                "note": "Inconclusive stem alignment; NEVER treat as PASS.",
            },
            "worst_case_summed_headroom_db": None,
            "masking_intervals": [],
            "structured_findings": findings,
            "perceptual_note": (
                "Broadband stereo-power stem RMS telemetry only (NOT ITU-R BS.1770 LUFS and NOT certified speech intelligibility); "
                "alignment failed so evaluation is INCONCLUSIVE."
            ),
        }

    # Establish full non-truncated analysis length (zero-padding minor rounding delta or explicitly authorized tail silence)
    target_windows = max(len(d_win), len(m_win))
    if expected_duration_s is not None and allow_silence_padding:
        exp_windows = max(1, int(math.ceil(expected_duration_s / hop_s)))
        target_windows = max(target_windows, exp_windows)

    d_padded = len(d_win) < target_windows
    m_padded = len(m_win) < target_windows
    if d_padded and m_padded:
        silence_padding_applied = "both_to_expected"
    elif d_padded:
        silence_padding_applied = "dialogue_tail"
    elif m_padded:
        silence_padding_applied = "music_tail"
    if allow_silence_padding and (diff_s > duration_tolerance_s or (expected_duration_s is not None and (expected_duration_s - min_stem_dur_s) > duration_tolerance_s)):
        alignment_status = "aligned_with_intentional_padding"

    if d_padded:
        pad_n = target_windows - len(d_win)
        d_win.extend([-180.0] * pad_n)
        d_msq.extend([0.0] * pad_n)
    if m_padded:
        pad_n = target_windows - len(m_win)
        m_win.extend([-180.0] * pad_n)
        m_msq.extend([0.0] * pad_n)

    n = target_windows
    d_active_idx: list[int] = []
    m_only_idx: list[int] = []
    overlap_idx: list[int] = []
    dmr_values: list[float] = []
    masking_intervals: list[dict[str, Any]] = []
    short_masking_windows = 0
    mask_start: int | None = None

    def _close_mask_run(end_idx: int) -> None:
        nonlocal mask_start, short_masking_windows
        if mask_start is None:
            return
        run_len = end_idx - mask_start
        dur = run_len * hop_s
        if dur >= min_masking_interval_s:
            masking_intervals.append({
                "start_s": round(mask_start * hop_s, 3),
                "end_s": round(end_idx * hop_s, 3),
                "duration_s": round(dur, 3),
            })
        else:
            short_masking_windows += run_len
        mask_start = None

    for i in range(n):
        d_on = d_win[i] > activity_thresh_db
        m_on = m_win[i] > activity_thresh_db
        if d_on:
            d_active_idx.append(i)
        if m_on and not d_on:
            m_only_idx.append(i)
        if d_on and m_on:
            overlap_idx.append(i)
            dmr = d_win[i] - m_win[i]
            dmr_values.append(dmr)
            if dmr < min_safe_dmr_db:
                if mask_start is None:
                    mask_start = i
            else:
                _close_mask_run(i)
        else:
            _close_mask_run(i)
    _close_mask_run(n)

    def _energy_rms_db(indices: list[int], msq_arr: list[float]) -> float | None:
        if not indices:
            return None
        avg_sq = sum(msq_arr[i] for i in indices) / len(indices)
        return round(10.0 * math.log10(max(avg_sq, 1e-18)), 2)

    speech_detected = bool(d_active_idx)
    d_active_mean = _energy_rms_db(d_active_idx, d_msq)
    m_overlap_mean = _energy_rms_db(overlap_idx, m_msq)
    m_during_speech_mean = _energy_rms_db(d_active_idx, m_msq)
    m_only_mean = _energy_rms_db(m_only_idx, m_msq)
    min_dmr = round(min(dmr_values), 2) if dmr_values else None
    avg_dmr = (
        round(d_active_mean - m_during_speech_mean, 2)
        if (d_active_mean is not None and m_during_speech_mean is not None)
        else (round(sum(dmr_values) / len(dmr_values), 2) if dmr_values else None)
    )

    # Per-phrase energy-domain DMR diagnostics (catches a single buried phrase hidden by global average)
    phrase_spans = _extract_speech_phrase_spans(
        d_win[:n], hop_s=hop_s, activity_thresh_db=activity_thresh_db, merge_gap_s=phrase_merge_gap_s
    )
    per_phrase_dmr: list[dict[str, Any]] = []
    for p_idx, (ps, pe) in enumerate(phrase_spans, start=1):
        i0 = max(0, int(round(ps / hop_s)))
        i1 = min(n, max(i0 + 1, int(round(pe / hop_s))))
        p_idx_list = [k for k in range(i0, i1) if d_win[k] > activity_thresh_db]
        if not p_idx_list:
            continue
        p_v = _energy_rms_db(p_idx_list, d_msq)
        p_m = _energy_rms_db(p_idx_list, m_msq)
        if p_v is not None and p_m is not None:
            per_phrase_dmr.append({
                "phrase_index": p_idx,
                "start_s": round(ps, 3),
                "end_s": round(pe, 3),
                "voice_rms_dbfs": p_v,
                "music_rms_dbfs": p_m,
                "dmr_db": round(p_v - p_m, 2),
            })
    worst_phrase_dmr = round(min(p["dmr_db"] for p in per_phrase_dmr), 2) if per_phrase_dmr else None

    df_eval = evaluate_dialogue_foreground_balance(
        is_narrated=(resolved_intent != "music_led"),
        narration_intent=resolved_intent,
        speech_activity_detected=speech_detected,
        voice_active_dbfs=d_active_mean,
        bgm_active_dbfs=m_during_speech_mean,
        bgm_speech_free_dbfs=m_only_mean,
        min_target_dmr_db=min_safe_dmr_db,
        worst_phrase_dmr_db=worst_phrase_dmr,
        brief_allows_music_dominant=brief_allows_music_dominant,
    )

    # Approximate summed peak ceiling headroom (worst-case conservative bound)
    summed_peak_bound_lin = (10 ** (d_peak / 20.0)) + (10 ** (m_peak / 20.0))
    worst_case_headroom_db = round(-20.0 * math.log10(max(summed_peak_bound_lin, 1e-9)), 2)

    if d_info["stereo_cancellation_detected"] or m_info["stereo_cancellation_detected"]:
        findings.append({
            "finding_code": "AUDIO_STEM_STEREO_PHASE_CANCELLATION",
            "severity": "warning",
            "target": {"kind": "isolated_stems"},
            "evidence": {
                "dialogue_stereo_vs_mono_delta_db": d_info["stereo_vs_mono_delta_db"],
                "music_stereo_vs_mono_delta_db": m_info["stereo_vs_mono_delta_db"],
            },
            "measurement_method": "stereo_channel_power_vs_mono_sum_power",
            "profile_threshold": {"warn_delta_db": 6.0},
            "confidence_limitations": "DMR used stereo channel power (immune to mono cancellation), but mono playback on phones may lose energy.",
            "suggested_correction": "Inspect stereo phase polarity on stems and verify with verify_render.py --check-stereo.",
            "requires_human_approval": False,
        })

    if df_eval["status"] == "fail_no_detected_narration":
        findings.append({
            "finding_code": "AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT",
            "severity": "error",
            "target": {"kind": "dialogue_stem", "name": dialogue_stem.name},
            "evidence": {
                "narration_intent": resolved_intent,
                "dialogue_overall_rms_dbfs": d_rms,
                "dialogue_peak_dbfs": d_peak,
                "activity_thresh_db": activity_thresh_db,
            },
            "measurement_method": f"streaming_stereo_rms_window_{int(hop_s * 1000)}ms",
            "profile_threshold": {"activity_thresh_db": activity_thresh_db},
            "confidence_limitations": "Signal activity threshold only; extremely quiet speech below threshold appears inactive.",
            "suggested_correction": "Verify narration stem export/gain (target ~ -16 LUFS) or explicitly set narration_intent='music_led' if intentionally instrumental.",
            "requires_human_approval": False,
        })

    for iv in masking_intervals:
        findings.append({
            "finding_code": "AUDIO_POTENTIAL_MUSIC_MASKING",
            "severity": "warning",
            "target": {"kind": "interval_s", "start_s": iv["start_s"], "end_s": iv["end_s"]},
            "evidence": {
                "overlap_dialogue_mean_rms_dbfs": d_active_mean,
                "overlap_music_mean_rms_dbfs": m_overlap_mean,
                "mean_dmr_db": avg_dmr,
                "worst_phrase_dmr_db": worst_phrase_dmr,
            },
            "measurement_method": f"streaming_stereo_energy_rms_window_{int(hop_s * 1000)}ms_separate_stems",
            "profile_threshold": {"min_safe_dmr_db": min_safe_dmr_db, "min_masking_interval_s": min_masking_interval_s},
            "confidence_limitations": "Broadband stereo-power RMS ratio only; does NOT certify speech intelligibility or model 900-3600 Hz spectral masking.",
            "suggested_correction": "Use phrase-aware ducking (ducking_profile='phrase_vocal_pocket') with -6 to -10 dB dip + 2-4 dB 900-3600 Hz vocal-pocket carve, then verify by listening.",
            "requires_human_approval": False,
        })

    stem_coverage = {
        "dialogue_duration_s": round(d_dur_s, 4),
        "music_duration_s": round(m_dur_s, 4),
        "expected_duration_s": round(expected_duration_s, 4) if expected_duration_s is not None else None,
        "duration_diff_s": round(diff_s, 4),
        "duration_tolerance_s": duration_tolerance_s,
        "analyzed_duration_s": round(n * hop_s, 4),
        "coverage_ratio": coverage_ratio,
        "silence_padding_applied": silence_padding_applied,
        "alignment_status": alignment_status,
        "correspondence_to_delivered_mix": "unverified_isolated_stems_only",
        "additional_beds_evaluated": False,
        "sfx_and_ambience_note": "Only the supplied dialogue and music stems were inspected; separate SFX/Foley and ambience stems are not evaluated.",
    }

    return {
        "requires_separate_stems": True,
        "source_separation_used": False,
        "hop_s": hop_s,
        "activity_thresh_db": activity_thresh_db,
        "narration_intent": resolved_intent,
        "speech_activity_detected": speech_detected,
        "stem_coverage": stem_coverage,
        "stereo_diagnostics": {
            "dialogue_stereo_vs_mono_delta_db": d_info["stereo_vs_mono_delta_db"],
            "music_stereo_vs_mono_delta_db": m_info["stereo_vs_mono_delta_db"],
            "stereo_cancellation_detected": bool(d_info["stereo_cancellation_detected"] or m_info["stereo_cancellation_detected"]),
        },
        "dialogue_overall_rms_dbfs": d_rms,
        "dialogue_peak_dbfs": d_peak,
        "dialogue_active_mean_rms_dbfs": d_active_mean,
        "dialogue_active_s": round(len(d_active_idx) * hop_s, 3),
        "music_overall_rms_dbfs": m_rms,
        "music_peak_dbfs": m_peak,
        "music_only_mean_rms_dbfs": m_only_mean,
        "music_only_s": round(len(m_only_idx) * hop_s, 3),
        "music_overlap_mean_rms_dbfs": m_overlap_mean,
        "overlap_s": round(len(overlap_idx) * hop_s, 3),
        "dialogue_to_music_ratio_mean_db": avg_dmr,
        "dialogue_to_music_ratio_min_db": min_dmr,
        "per_phrase_dmr": per_phrase_dmr,
        "worst_phrase_dmr_db": worst_phrase_dmr,
        "short_masking_windows_count": short_masking_windows,
        "short_masking_total_s": round(short_masking_windows * hop_s, 3),
        "dialogue_foreground_evaluation": df_eval,
        "worst_case_summed_headroom_db": worst_case_headroom_db,
        "masking_intervals": masking_intervals,
        "structured_findings": findings,
        "perceptual_note": (
            "Broadband stereo-power stem RMS telemetry only (NOT ITU-R BS.1770 LUFS and NOT certified speech intelligibility); "
            "does not account for separate SFX/ambience stems or prove waveform equality with the delivered MP4 mix—listen directly to evaluate."
        ),
    }


def _build_piecewise_linear_expr(pts: list[tuple[float, float]]) -> str | None:
    """Build a balanced O(log N) FFmpeg piecewise-linear expression from sorted (time_s, linear_value) pairs.

    Using a balanced binary search tree keeps av_expr_parse recursion depth O(log N) even for
    hundreds of spoken phrases, preventing FFmpeg filtergraph expression-depth overflows.
    """
    if not pts:
        return None
    # Deduplicate non-increasing timestamps cleanly (keep latest value at identical timestamps)
    dedup: list[tuple[float, float]] = []
    for t, v in sorted(pts, key=lambda x: x[0]):
        if dedup and abs(t - dedup[-1][0]) < 1e-6:
            dedup[-1] = (t, v)
        else:
            dedup.append((t, v))
    if len(dedup) == 1:
        return f"{dedup[0][1]:.6f}"

    # Build interval expressions for segments [i, i+1) where i in 0..len-2
    segs: list[tuple[float, str]] = []
    for i in range(len(dedup) - 1):
        t0, g0 = dedup[i]
        t1, g1 = dedup[i + 1]
        if abs(g1 - g0) < 1e-7:
            seg_expr = f"{g0:.6f}"
        else:
            slope = (g1 - g0) / (t1 - t0)
            seg_expr = f"({g0:.6f}+{slope:.6f}*(t-{t0:.4f}))"
        segs.append((t1, seg_expr))
    tail_val = f"{dedup[-1][1]:.6f}"
    head_val = f"{dedup[0][1]:.6f}"

    def _tree(lo: int, hi: int) -> str:
        # Returns expression for t >= dedup[lo][0] across segs[lo..hi] (and tail_val past hi)
        if lo > hi:
            return tail_val
        if lo == hi:
            t_end, expr = segs[lo]
            return f"if(lt(t,{t_end:.4f}),{expr},{tail_val})"
        mid = (lo + hi) // 2
        t_split = segs[mid][0]
        left_e = _tree(lo, mid)
        right_e = _tree(mid + 1, hi)
        return f"if(lt(t,{t_split:.4f}),{left_e},{right_e})"

    body = _tree(0, len(segs) - 1)
    return f"if(lt(t,{dedup[0][0]:.4f}),{head_val},{body})"


def _build_gain_automation_expr(points: tuple[dict[str, Any], ...]) -> str | None:
    """Build a balanced O(log N) FFmpeg volume filter expression for piecewise-linear dB automation points."""
    if not points:
        return None
    pts = [
        (float(p["time_s"]), 10.0 ** (float(p["gain_db"]) / 20.0))
        for p in points
        if "time_s" in p and "gain_db" in p
    ]
    return _build_piecewise_linear_expr(pts)


def parse_loudnorm_report(stderr_text: str) -> dict[str, Any] | None:
    matches = re.findall(r"\{[\s\S]*?\}", stderr_text)
    if not matches:
        return None
    try:
        raw = json.loads(matches[-1])
        return raw if isinstance(raw, dict) else None
    except json.JSONDecodeError:
        return None


def render_audio_timeline_mix(
    project: FilmProject,
    workspace_root: Path,
    out_wav: Path,
    *,
    ffmpeg: str,
    total_dur_s: float,
    profile: MasteringProfile | None = None,
    apply_mastering: bool = False,
    policy: PermissionPolicy | None = None,
    timeout_s: float = 300.0,
) -> dict[str, Any]:
    """Render sample-accurate continuous stereo PCM master from FilmProject GlobalAudioTracks.

    Supports mixed source sample rates (44.1 kHz / 48 kHz -> target delivery rate), mono/stereo,
    source trims, exact timeline offsets, gain_db, fade_in/fade_out, piecewise gain_automation,
    configurable sidechaincompress ducking (preserving music dynamics when dialogue is absent),
    exact sample-count lock (round(total_dur_s * sr)), and optional two-pass loudnorm mastering.
    """
    sr = project.delivery.audio_sample_rate
    exact_samples = max(1, int(round(total_dur_s * sr)))
    asset_by_id = {a.asset_id: a for a in project.assets}

    # Gather tracks from global_audio_tracks (or fallback to unique scene-local audio assets)
    tracks: list[GlobalAudioTrack] = list(project.global_audio_tracks)
    if not tracks:
        seen_a: set[str] = set()
        for s in project.scenes:
            for aid in s.audio_asset_ids:
                if aid not in seen_a:
                    seen_a.add(aid)
                    tracks.append(GlobalAudioTrack(track_id=f"local_{aid}", kind="sfx", asset_id=aid, sample_rate=sr))

    if not tracks:
        raise ValidationError("NO_AUDIO_TRACKS", "Project has no global or scene-local audio tracks to mix.")

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    part_raw = out_wav.with_suffix(".mix_pre.part.wav")
    part_final = out_wav.with_suffix(".part.wav")

    cmd: list[str] = [ffmpeg, "-y", "-hide_banner"]
    track_idx_by_id: dict[str, int] = {}
    for idx, tr in enumerate(tracks):
        src_p = ensure_within_root(workspace_root, asset_by_id[tr.asset_id].path)
        if not src_p.is_file():
            raise ValidationError("MISSING_ASSET_FILE", f"Audio asset missing: {src_p}")
        cmd.extend(["-i", str(src_p)])
        track_idx_by_id[tr.track_id] = idx

    # Build per-track chain -> handle sidechain & phrase-aware vocal-pocket ducking cleanly
    fc_parts: list[str] = []
    duck_targets: dict[str, str] = {}  # ducked_track_id -> sidechain_track_id (sidechaincompress)
    phrase_duck_targets: dict[str, dict[str, Any]] = {}  # ducked_track_id -> phrase-aware vocal-pocket spec
    sidechain_consumers: dict[str, list[str]] = {}
    track_src_paths: dict[str, Path] = {}
    for idx, tr in enumerate(tracks):
        track_src_paths[tr.track_id] = ensure_within_root(workspace_root, asset_by_id[tr.asset_id].path)

    for tr in tracks:
        dc = tr.ducking_config or {}
        mode = str(dc.get("mode") or tr.ducking_profile or "none")
        sc_id = str(dc.get("sidechain_track_id") or "")
        explicit_spans = dc.get("phrase_spans")
        if mode == "phrase_vocal_pocket" or explicit_spans:
            spans: list[tuple[float, float]] = []
            if explicit_spans:
                spans = [(float(p[0]), float(p[1])) for p in explicit_spans if len(p) >= 2 and float(p[1]) > float(p[0])]
            elif sc_id and sc_id in track_idx_by_id:
                sc_tr = next(t for t in tracks if t.track_id == sc_id)
                v_rms, _, _ = _decode_stem_to_mono_rms_windows(
                    ffmpeg, track_src_paths[sc_id], hop_s=0.05, timeout_s=min(120.0, timeout_s)
                )
                sc_trim_s = float(sc_tr.source_trim_before.seconds)
                sc_dur_s = float(sc_tr.duration.seconds) if sc_tr.duration is not None else None
                sc_offset = float(sc_tr.start_time.seconds)
                raw_sp = _extract_speech_phrase_spans(
                    v_rms,
                    hop_s=0.05,
                    activity_thresh_db=float(dc.get("activity_thresh_db", -42.0)),
                    merge_gap_s=float(dc.get("merge_gap_s", 0.55)),
                )
                spans = []
                for s_raw, e_raw in raw_sp:
                    # Apply sidechain track source_trim_before and optional duration window before adding timeline start_time
                    s_rel = max(0.0, s_raw - sc_trim_s)
                    e_rel = e_raw - sc_trim_s
                    if sc_dur_s is not None:
                        e_rel = min(e_rel, sc_dur_s)
                    if e_rel > s_rel:
                        t0 = max(0.0, s_rel + sc_offset)
                        t1 = min(total_dur_s, e_rel + sc_offset) if total_dur_s > 0 else (e_rel + sc_offset)
                        if t1 > t0:
                            spans.append((round(t0, 4), round(t1, 4)))
            if spans:
                phrase_duck_targets[tr.track_id] = {
                    "sidechain_track_id": sc_id or None,
                    "phrase_spans": spans,
                    "duck_db": float(dc.get("duck_db", -7.5)),
                    "pre_ramp_s": max(0.02, min(0.5, float(dc.get("pre_ramp_s", 0.12)))),
                    "recover_s": max(0.05, min(2.0, float(dc.get("recover_s", 0.55)))),
                    "pocket_carve_db": float(dc.get("pocket_carve_db", -3.2)),
                    "pocket_center_hz": float(dc.get("pocket_center_hz", 2200.0)),
                }
        elif sc_id and sc_id in track_idx_by_id and sc_id != tr.track_id:
            duck_targets[tr.track_id] = sc_id
            sidechain_consumers.setdefault(sc_id, []).append(tr.track_id)

    for idx, tr in enumerate(tracks):
        chain: list[str] = [f"aformat=sample_fmts=fltp:sample_rates={sr}:channel_layouts=stereo"]
        trim_s = float(tr.source_trim_before.seconds)
        if trim_s > 0:
            chain.append(f"atrim=start={trim_s:.6f},asetpts=PTS-STARTPTS")
        if tr.duration is not None and tr.duration.seconds > 0:
            chain.append(f"atrim=duration={float(tr.duration.seconds):.6f},asetpts=PTS-STARTPTS")
        if abs(tr.gain_db) > 1e-4:
            chain.append(f"volume={tr.gain_db:.4f}dB")
        auto_expr = _build_gain_automation_expr(tr.gain_automation)
        if auto_expr is not None:
            chain.append(f"volume=volume='{auto_expr}':eval=frame")
        if tr.fade_in_s > 0:
            chain.append(f"afade=t=in:st=0:d={tr.fade_in_s:.4f}")
        if tr.fade_out_s > 0:
            fo_dur = tr.fade_out_s
            fo_start = max(0.0, (float(tr.duration.seconds) if tr.duration else total_dur_s) - fo_dur)
            chain.append(f"afade=t=out:st={fo_start:.4f}:d={fo_dur:.4f}")
        # IR-07: Sample-exact rational delay using FFmpeg `adelay=<N>S:all=1` (Python round() on Fraction = HALF_EVEN)
        delay_samples = int(round(tr.start_time.seconds * sr))
        if delay_samples > 0:
            chain.append(f"adelay={delay_samples}S:all=1")
        # Pad each track to full timeline length so sidechaincompress / amix stay aligned sample-for-sample
        chain.append(f"apad=whole_len={exact_samples},atrim=start_sample=0:end_sample={exact_samples},asetpts=PTS-STARTPTS")
        lbl = f"t{idx}"
        fc_parts.append(f"[{idx}:a]{','.join(chain)}[{lbl}]")

    # Split any sidechain driver tracks needed by both main mix AND sidechaincompress
    mix_labels: dict[str, str] = {}
    sc_feed_labels: dict[tuple[str, str], str] = {}
    for tr in tracks:
        idx = track_idx_by_id[tr.track_id]
        consumers = sidechain_consumers.get(tr.track_id) or []
        if consumers:
            n_out = 1 + len(consumers)
            split_outs = [f"m_{tr.track_id}"] + [f"sc_{tr.track_id}_to_{c}" for c in consumers]
            fc_parts.append(f"[t{idx}]asplit={n_out}" + "".join(f"[{o}]" for o in split_outs))
            mix_labels[tr.track_id] = f"m_{tr.track_id}"
            for c in consumers:
                sc_feed_labels[(c, tr.track_id)] = f"sc_{tr.track_id}_to_{c}"
        else:
            mix_labels[tr.track_id] = f"t{idx}"

    # Apply configurable sidechaincompress ducking on target tracks
    ducking_applied: list[dict[str, Any]] = []
    if duck_targets:
        flt_chk = run_subprocess_safe([ffmpeg, "-hide_banner", "-filters"], timeout_s=15.0)
        if flt_chk.returncode == 0 and not re.search(r"^\s*[TSC.]{2,4}\s+sidechaincompress\s", flt_chk.stdout, flags=re.M):
            raise ValidationError(
                "UNAVAILABLE_FILTER",
                "This FFmpeg build lacks the 'sidechaincompress' filter required for dialogue-driven ducking. "
                "Supply a full FFmpeg build via --ffmpeg-dir or remove ducking_config.",
            )
    for target_tid, sc_tid in duck_targets.items():
        tr = next(t for t in tracks if t.track_id == target_tid)
        dc = tr.ducking_config
        thr = max(0.001, min(0.95, float(dc.get("threshold", 0.05))))
        ratio = max(1.0, min(20.0, float(dc.get("ratio", 4.0))))
        attack_ms = max(1.0, min(2000.0, float(dc.get("attack_ms", 15.0))))
        release_ms = max(10.0, min(5000.0, float(dc.get("release_ms", 320.0))))
        in_lbl = mix_labels[target_tid]
        sc_lbl = sc_feed_labels[(target_tid, sc_tid)]
        out_lbl = f"ducked_{target_tid}"
        fc_parts.append(
            f"[{in_lbl}][{sc_lbl}]sidechaincompress=threshold={thr}:ratio={ratio}:attack={attack_ms}:release={release_ms}:makeup=1[{out_lbl}]"
        )
        mix_labels[target_tid] = out_lbl
        ducking_applied.append({
            "target_track_id": target_tid,
            "sidechain_track_id": sc_tid,
            "threshold": thr,
            "ratio": ratio,
            "attack_ms": attack_ms,
            "release_ms": release_ms,
        })

    # Apply phrase-aware vocal-pocket ducking (pre-speech ramp, held phrase dip, smooth recovery + dynamic 900-3600 Hz EQ carve)
    if phrase_duck_targets:
        flt_chk_p = run_subprocess_safe([ffmpeg, "-hide_banner", "-filters"], timeout_s=15.0)
        has_eq_flt = flt_chk_p.returncode == 0 and bool(re.search(r"^\s*[TSC.]{2,4}\s+equalizer\s", flt_chk_p.stdout, flags=re.M))
        for target_tid, pspec in phrase_duck_targets.items():
            in_lbl = mix_labels[target_tid]
            out_lbl = f"pduck_{target_tid}"
            gain_pts = _build_phrase_ducking_points(
                pspec["phrase_spans"],
                duck_db=pspec["duck_db"],
                pre_ramp_s=pspec["pre_ramp_s"],
                recover_s=pspec["recover_s"],
                total_dur_s=total_dur_s,
            )
            gain_expr = _build_gain_automation_expr(gain_pts)
            carve_db = pspec["pocket_carve_db"]
            eq_applied = False
            if has_eq_flt and carve_db < -0.1:
                # Dynamic vocal-pocket blend: smooth piecewise-linear crossfade between dry and EQ-carved music during speech
                carved_lbl = f"eqc_{target_tid}"
                dry_lbl = f"eqd_{target_tid}"
                wet_lbl = f"eqw_{target_tid}"
                fc_parts.append(f"[{in_lbl}]volume=volume='{gain_expr}':eval=frame,asplit=2[{dry_lbl}][{carved_lbl}]")
                # Derive smooth [0, 1] wet alpha & [1, 0] dry alpha directly from gain_pts (balanced O(log N) expression)
                duck_amp = 10.0 ** (pspec["duck_db"] / 20.0)
                denom_amp = max(1e-6, 1.0 - duck_amp)
                wet_alpha_pts: list[tuple[float, float]] = []
                dry_alpha_pts: list[tuple[float, float]] = []
                for gp in gain_pts:
                    amp = 10.0 ** (gp["gain_db"] / 20.0)
                    a_wet = max(0.0, min(1.0, (1.0 - amp) / denom_amp))
                    wet_alpha_pts.append((gp["time_s"], a_wet))
                    dry_alpha_pts.append((gp["time_s"], 1.0 - a_wet))
                wet_expr = _build_piecewise_linear_expr(wet_alpha_pts) or "0"
                dry_expr = _build_piecewise_linear_expr(dry_alpha_pts) or "1"
                fc_parts.append(
                    f"[{carved_lbl}]equalizer=f={pspec['pocket_center_hz']:.1f}:t=q:w=0.8:g={carve_db:.2f},"
                    f"volume=volume='{wet_expr}':eval=frame[{wet_lbl}]"
                )
                fc_parts.append(f"[{dry_lbl}]volume=volume='{dry_expr}':eval=frame[{dry_lbl}_g]")
                fc_parts.append(f"[{dry_lbl}_g][{wet_lbl}]amix=inputs=2:duration=longest:normalize=0[{out_lbl}]")
                eq_applied = True
            else:
                fc_parts.append(f"[{in_lbl}]volume=volume='{gain_expr}':eval=frame[{out_lbl}]")
            mix_labels[target_tid] = out_lbl
            ducking_applied.append({
                "mode": "phrase_vocal_pocket",
                "target_track_id": target_tid,
                "sidechain_track_id": pspec["sidechain_track_id"],
                "phrase_count": len(pspec["phrase_spans"]),
                "duck_db": pspec["duck_db"],
                "pre_ramp_s": pspec["pre_ramp_s"],
                "recover_s": pspec["recover_s"],
                "vocal_pocket_eq_applied": eq_applied,
                "pocket_carve_db": carve_db if eq_applied else 0.0,
            })

    final_inputs = [mix_labels[tr.track_id] for tr in tracks]
    if len(final_inputs) == 1:
        fc_parts.append(f"[{final_inputs[0]}]atrim=start_sample=0:end_sample={exact_samples},asetpts=PTS-STARTPTS[aout]")
    else:
        amix_in = "".join(f"[{lb}]" for lb in final_inputs)
        fc_parts.append(
            f"{amix_in}amix=inputs={len(final_inputs)}:duration=longest:normalize=0,"
            f"atrim=start_sample=0:end_sample={exact_samples},apad=whole_len={exact_samples},asetpts=PTS-STARTPTS[aout]"
        )

    cmd.extend([
        "-filter_complex", ";".join(fc_parts),
        "-map", "[aout]", "-ar", str(sr), "-ac", "2", "-c:a", "pcm_s16le",
        str(part_raw),
    ])
    r_mix = run_subprocess_safe(cmd, timeout_s=timeout_s, policy=policy, cleanup_paths=[part_raw])
    if r_mix.returncode != 0:
        raise RuntimeError(f"Audio timeline mix failed (rc={r_mix.returncode}): {r_mix.stderr.strip()[-400:]}")

    normalization_mode = "unnormalized_passthrough"
    achieved_stats: dict[str, Any] | None = None
    if apply_mastering and profile is not None:
        null_sink = "NUL" if os.name == "nt" else "/dev/null"
        p1 = run_subprocess_safe(
            [
                ffmpeg, "-y", "-hide_banner", "-i", str(part_raw),
                "-af", f"loudnorm=I={profile.target_lufs}:TP={profile.target_tp_dbtp}:LRA={profile.target_lra}:print_format=json",
                "-f", "null", null_sink,
            ],
            timeout_s=timeout_s,
            policy=policy,
        )
        m1 = parse_loudnorm_report(p1.stderr) if p1.returncode == 0 else None
        if m1 and all(math.isfinite(float(m1[k])) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
            flt = (
                f"loudnorm=I={profile.target_lufs}:TP={profile.target_tp_dbtp}:LRA={profile.target_lra}:linear=true:"
                f"measured_I={m1['input_i']}:measured_TP={m1['input_tp']}:"
                f"measured_LRA={m1['input_lra']}:measured_thresh={m1['input_thresh']}:"
                f"offset={m1['target_offset']}:print_format=json,"
                f"aresample={sr},atrim=start_sample=0:end_sample={exact_samples},apad=whole_len={exact_samples},asetpts=PTS-STARTPTS"
            )
            p2 = run_subprocess_safe(
                [ffmpeg, "-y", "-hide_banner", "-i", str(part_raw), "-af", flt, "-ar", str(sr), "-ac", "2", "-c:a", "pcm_s16le", str(part_final)],
                timeout_s=timeout_s,
                policy=policy,
                cleanup_paths=[part_final],
            )
            if p2.returncode != 0:
                part_raw.unlink(missing_ok=True)
                raise RuntimeError(f"Audio mastering pass-2 failed: {p2.stderr.strip()[-400:]}")
            m2 = parse_loudnorm_report(p2.stderr)
            # Re-measure the actual written WAV (never rely solely on pass-2's reported output_i)
            p_ver = run_subprocess_safe(
                [ffmpeg, "-y", "-hide_banner", "-i", str(part_final), "-af", "loudnorm=I=-16:TP=-1.0:LRA=11:print_format=json", "-f", "null", null_sink],
                timeout_s=timeout_s,
                policy=policy,
            )
            m_ver = parse_loudnorm_report(p_ver.stderr) if p_ver.returncode == 0 else None
            normalization_mode = f"itu_r_bs1770_{m2.get('normalization_type', 'unknown')}" if m2 else "itu_r_bs1770_unknown"
            achieved_stats = {
                "profile": profile.to_dict(),
                "pass1_measured_i": float(m1["input_i"]),
                "pass1_measured_tp": float(m1["input_tp"]),
                "verified_wav_input_i": float(m_ver["input_i"]) if m_ver and "input_i" in m_ver else None,
                "verified_wav_input_tp": float(m_ver["input_tp"]) if m_ver and "input_tp" in m_ver else None,
                "pass2_output_i": float(m2["output_i"]) if m2 and "output_i" in m2 else None,
                "pass2_output_tp": float(m2["output_tp"]) if m2 and "output_tp" in m2 else None,
                "normalization_type": m2.get("normalization_type") if m2 else "unknown",
                "post_encode_warning": (
                    "Loudness measured on pre-encode WAV only; re-verify the final AAC-encoded MP4 via verify_render.py "
                    "(lossy encoding can increase true peak by ~0.2-0.5 dBTP)."
                ),
            }
            part_raw.unlink(missing_ok=True)
            os.replace(part_final, out_wav)
        else:
            normalization_mode = "fallback_unnormalized_non_finite_loudnorm"
            os.replace(part_raw, out_wav)
    else:
        os.replace(part_raw, out_wav)

    return {
        "ok": True,
        "output_wav": str(out_wav),
        "sample_rate": sr,
        "exact_samples_per_channel": exact_samples,
        "track_count": len(tracks),
        "ducking_applied": ducking_applied,
        "normalization_mode": normalization_mode,
        "mastering": achieved_stats,
    }


# ── Provider-Independent Audio Selection Registry (Optional Models & Assets) ──

@dataclass(frozen=True)
class AudioProviderSpec:
    provider_id: str
    role: str  # "voice" | "music" | "sfx_ambience"
    cost: str
    license_code: str
    license_weights_or_assets: str
    commercial_status: str  # "cleared_permissive" | "verify_per_asset" | "research_only_caution" | "user_authorized"
    requires_gpu: bool
    min_vram_gb: float
    controls_supported: tuple[str, ...]
    unsupported_controls: tuple[str, ...]
    offline_capable: bool
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "role": self.role,
            "cost": self.cost,
            "license_code": self.license_code,
            "license_weights_or_assets": self.license_weights_or_assets,
            "commercial_status": self.commercial_status,
            "requires_gpu": self.requires_gpu,
            "min_vram_gb": self.min_vram_gb,
            "controls_supported": list(self.controls_supported),
            "unsupported_controls": list(self.unsupported_controls),
            "offline_capable": self.offline_capable,
            "notes": self.notes,
        }


AUDIO_PROVIDERS: dict[str, AudioProviderSpec] = {
    "human_recorded_voice": AudioProviderSpec(
        provider_id="human_recorded_voice",
        role="voice",
        cost="user_provided",
        license_code="N/A",
        license_weights_or_assets="user_or_talent_rights",
        commercial_status="verify_per_asset",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("full_acting_direction", "breath", "emphasis", "pacing", "emotion"),
        unsupported_controls=(),
        offline_capable=True,
        notes="First-class preferred voice input whenever authentic human delivery is available.",
    ),
    "kokoro_onnx": AudioProviderSpec(
        provider_id="kokoro_onnx",
        role="voice",
        cost="free_local",
        license_code="MIT (kokoro-onnx wrapper); transitive GPL-3.0-or-later runtime deps (espeakng-loader / eSpeak NG & phonemizer-fork)",
        license_weights_or_assets="Apache-2.0 (Kokoro-82M weights)",
        commercial_status="cleared_output_verify_runtime_redistribution",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("voice_casting", "voice_blending", "speed", "pronunciation_text_mapping", "phrase_regeneration"),
        unsupported_controls=("explicit_emotion_tags", "ssml_prosody_tags", "whispering_mode", "singing"),
        offline_capable=True,
        notes=(
            "CPU-fast (~0.45-0.65x RTF on modern laptop CPUs, ~350 MB ONNX + voices; outputs 24 kHz—resample to 48 kHz). "
            "Local generation of audio output uses Apache-2.0 weights, but redistributing a bundled Python/eSpeak NG runtime triggers GPL-3.0-or-later obligations. "
            "Shape emotion through script writing, voice casting/blending, and pauses rather than unsupported emotion tags."
        ),
    ),
    "vibevoice": AudioProviderSpec(
        provider_id="vibevoice",
        role="voice",
        cost="free_local",
        license_code="MIT",
        license_weights_or_assets="Microsoft research-oriented release (out-of-scope commercial & impersonation restrictions)",
        commercial_status="research_only_caution",
        requires_gpu=True,
        min_vram_gb=6.0,
        controls_supported=("multi_speaker_dialogue",),
        unsupported_controls=("commercial_deployment_clearance", "unauthorized_voice_cloning"),
        offline_capable=True,
        notes="Respect Microsoft's research-use guidance; do not recover withdrawn models or assume commercial suitability.",
    ),
    "user_provided_audio": AudioProviderSpec(
        provider_id="user_provided_audio",
        role="music",
        cost="user_provided",
        license_code="N/A",
        license_weights_or_assets="user_verified_license",
        commercial_status="verify_per_asset",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("phrase_aware_editing", "ducking", "eq_shaping", "stems"),
        unsupported_controls=("score_regeneration",),
        offline_capable=True,
        notes="Preserve original user-supplied music or stems non-destructively; edit on musical phrase boundaries.",
    ),
    "licensed_production_music": AudioProviderSpec(
        provider_id="licensed_production_music",
        role="music",
        cost="free_or_licensed",
        license_code="N/A",
        license_weights_or_assets="CC0 / CC-BY-4.0 / cleared commercial sync (verify per track)",
        commercial_status="verify_per_asset",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("multi_movement_arrangement", "phrase_aware_editing", "vocal_pocket_ducking"),
        unsupported_controls=("note_level_recomposition",),
        offline_capable=True,
        notes="Verify sync, modification, and commercial rights separately per track; never assume 'royalty-free' means unrestricted.",
    ),
    "ace_step_1_5": AudioProviderSpec(
        provider_id="ace_step_1_5",
        role="music",
        cost="free_local",
        license_code="MIT",
        license_weights_or_assets="MIT (ACE-Step 1.5 weights)",
        commercial_status="cleared_permissive",
        requires_gpu=True,
        min_vram_gb=4.0,
        controls_supported=("instrumental_prompting", "duration", "style_tags", "repainting"),
        unsupported_controls=("fast_cpu_only_laptop_iteration",),
        offline_capable=True,
        notes="48 kHz stereo music generation (~7.5-8 GB download). Practical with >=4-8 GB VRAM GPU; impractical on CPU-only laptops.",
    ),
    "fluidsynth_soundfont": AudioProviderSpec(
        provider_id="fluidsynth_soundfont",
        role="music",
        cost="free_local",
        license_code="LGPL-2.1 (FluidSynth binary)",
        license_weights_or_assets="MIT (MuseScore_General.sf2 / FluidR3_GM.sf2) or CC-BY-3.0 (Salamander Grand Piano)",
        commercial_status="cleared_permissive",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("exact_tempo_meter", "harmonic_progression", "instrumentation", "velocity_phrasing", "sustain_pedal", "cc11_expression", "frame_exact_cues"),
        unsupported_controls=("vocals", "live_acoustic_room_recording"),
        offline_capable=True,
        notes="Fast CPU-friendly bespoke scoring using real multi-sampled SoundFonts paired with studio convolution reverb.",
    ),
    "procedural_synth": AudioProviderSpec(
        provider_id="procedural_synth",
        role="music",
        cost="free_local",
        license_code="MIT (project script)",
        license_weights_or_assets="original_generated",
        commercial_status="cleared_permissive",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("exact_bpm_sync", "analog_percussion", "sub_bass", "filter_sweeps", "foley_synthesis"),
        unsupported_controls=("realistic_acoustic_orchestration", "human_vocals"),
        offline_capable=True,
        notes="Appropriate for deliberate electronic/kinetic scores and tactile Foley; never use repetitive raw sine-wave beds as default music.",
    ),
    "external_configured_provider": AudioProviderSpec(
        provider_id="external_configured_provider",
        role="voice",
        cost="user_authorized",
        license_code="provider_terms",
        license_weights_or_assets="provider_terms",
        commercial_status="user_authorized",
        requires_gpu=False,
        min_vram_gb=0.0,
        controls_supported=("provider_specific",),
        unsupported_controls=("unverified_offline_reproducibility",),
        offline_capable=False,
        notes="Only invoke when explicitly configured and authorized by the user; verify output rights and costs upfront.",
    ),
}


def select_audio_provider(
    role: str,
    *,
    require_narration: bool = True,
    user_provided_path: str | Path | None = None,
    available_local_providers: set[str] | list[str] | tuple[str, ...] = (),
    has_gpu: bool = False,
    vram_gb: float = 0.0,
    commercial_use: bool = True,
    requested_controls: tuple[str, ...] | list[str] = (),
) -> dict[str, Any]:
    """Deterministic, license- and hardware-aware audio provider selector.

    Handles non-narrated films, user-supplied assets, missing local models, research-only
    restrictions (e.g. VibeVoice), GPU gates (e.g. ACE-Step 1.5), and unsupported controls honestly.
    """
    avail = set(available_local_providers)
    req_ctrl = tuple(requested_controls)

    if role == "voice" and not require_narration:
        return {
            "selected_provider": "none_by_creative_direction",
            "role": "voice",
            "reason": "Film creative brief specifies a non-narrated / music-led / visual-first audio strategy.",
            "unsupported_requested_controls": [],
            "fallback_label": None,
        }

    if user_provided_path:
        pid = "human_recorded_voice" if role == "voice" else "user_provided_audio"
        spec = AUDIO_PROVIDERS[pid]
        return {
            "selected_provider": pid,
            "role": role,
            "spec": spec.to_dict(),
            "reason": "User-provided audio asset takes first-class priority.",
            "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
            "fallback_label": None,
        }

    if role == "voice":
        if "kokoro_onnx" in avail:
            spec = AUDIO_PROVIDERS["kokoro_onnx"]
            missing_ctrl = [c for c in req_ctrl if c in spec.unsupported_controls]
            return {
                "selected_provider": "kokoro_onnx",
                "role": "voice",
                "spec": spec.to_dict(),
                "reason": "Kokoro-82M ONNX (Apache-2.0 weights) selected for natural CPU-fast local narration.",
                "unsupported_requested_controls": missing_ctrl,
                "control_guidance": (
                    "Provider does not support explicit emotion/SSML tags; achieve tone through script phrasing, voice casting/blending, and pauses."
                    if missing_ctrl else None
                ),
                "fallback_label": None,
            }
        # Never silently route commercial projects to research-only VibeVoice
        if "vibevoice" in avail and not commercial_use and has_gpu and vram_gb >= 6.0:
            spec = AUDIO_PROVIDERS["vibevoice"]
            return {
                "selected_provider": "vibevoice",
                "role": "voice",
                "spec": spec.to_dict(),
                "reason": "Non-commercial research-only context with GPU allows VibeVoice evaluation; respect Microsoft safety restrictions.",
                "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
                "fallback_label": "research_only_voice",
            }
        return {
            "selected_provider": "scratch_or_human_required",
            "role": "voice",
            "spec": None,
            "reason": (
                "No cleared local neural TTS provider (e.g. kokoro_onnx) is available. "
                "Do not label basic OS/robotic TTS as premium narration; either record human voiceover, "
                "install optional kokoro-onnx, or label basic TTS explicitly as scratch narration."
            ),
            "unsupported_requested_controls": list(req_ctrl),
            "fallback_label": "scratch_narration_only",
        }

    if role == "music":
        if "ace_step_1_5" in avail and has_gpu and vram_gb >= 4.0:
            spec = AUDIO_PROVIDERS["ace_step_1_5"]
            return {
                "selected_provider": "ace_step_1_5",
                "role": "music",
                "spec": spec.to_dict(),
                "reason": "Local GPU (>=4 GB VRAM) available for MIT-licensed ACE-Step 1.5 stereo music generation.",
                "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
                "fallback_label": None,
            }
        if "fluidsynth_soundfont" in avail:
            spec = AUDIO_PROVIDERS["fluidsynth_soundfont"]
            return {
                "selected_provider": "fluidsynth_soundfont",
                "role": "music",
                "spec": spec.to_dict(),
                "reason": "FluidSynth + open-licensed SoundFont selected for CPU-friendly bespoke multi-instrument film scoring.",
                "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
                "fallback_label": None,
            }
        if "licensed_production_music" in avail:
            spec = AUDIO_PROVIDERS["licensed_production_music"]
            return {
                "selected_provider": "licensed_production_music",
                "role": "music",
                "spec": spec.to_dict(),
                "reason": "Verified CC0/CC-BY/cleared production music selected with phrase-aware editing.",
                "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
                "fallback_label": None,
            }
        spec = AUDIO_PROVIDERS["procedural_synth"]
        return {
            "selected_provider": "procedural_synth",
            "role": "music",
            "spec": spec.to_dict(),
            "reason": "No GPU music model, SoundFont renderer, or licensed track available; use deliberate rhythmic/electronic synthesis only (never repetitive sine-wave filler).",
            "unsupported_requested_controls": [c for c in req_ctrl if c in spec.unsupported_controls],
            "fallback_label": "procedural_music_only",
        }

    raise ValidationError("UNSUPPORTED_AUDIO_ROLE", f"Unsupported audio role '{role}'; expected 'voice' or 'music'.")


def evaluate_dialogue_foreground_balance(
    *,
    is_narrated: bool = True,
    narration_intent: str | None = None,
    speech_activity_detected: bool | None = None,
    voice_active_dbfs: float | None = None,
    bgm_active_dbfs: float | None = None,
    bgm_speech_free_dbfs: float | None = None,
    min_target_dmr_db: float = 8.0,
    ideal_max_dmr_db: float = 14.0,
    worst_phrase_dmr_db: float | None = None,
    brief_allows_music_dominant: bool = False,
) -> dict[str, Any]:
    """Evaluate the adaptive DIALOGUE FOREGROUND LAW from isolated-stem measurements (stereo RMS dBFS, NOT LUFS).

    Explicitly separates creative intent (`narration_intent`: 'narrated' | 'music_led' | 'unknown') from
    detected signal activity (`speech_activity_detected`):
      - Explicit 'music_led' intent (or legacy `is_narrated=False` when `narration_intent is None`) returns
        `not_applicable_music_led` (never forces narration or ducking into intentionally instrumental films).
      - Explicit 'narrated' intent with no detected speech activity returns `fail_no_detected_narration`
        (NEVER receives the music-led exemption).
      - 'unknown' intent with no detected speech activity returns `inconclusive_no_detected_speech_unknown_intent`
        (NEVER receives the music-led exemption and NEVER passes silently).
      - Broadband RMS telemetry does NOT certify speech intelligibility; listen directly to confirm clarity.
    """
    min_target_dmr_db = _validate_finite_float(min_target_dmr_db, "min_target_dmr_db", lo=-40.0, hi=60.0)
    ideal_max_dmr_db = _validate_finite_float(ideal_max_dmr_db, "ideal_max_dmr_db", lo=-40.0, hi=60.0)
    if narration_intent is not None:
        if narration_intent not in ("narrated", "music_led", "unknown"):
            raise ValidationError(
                "INVALID_AUDIO_PARAM",
                f"narration_intent must be 'narrated', 'music_led', or 'unknown', got {narration_intent!r}",
            )
        intent = narration_intent
    else:
        intent = "narrated" if is_narrated else "music_led"

    if intent == "music_led":
        return {
            "applicable": False,
            "status": "not_applicable_music_led",
            "narration_intent": "music_led",
            "speech_activity_detected": speech_activity_detected,
            "active_dmr_db": None,
            "worst_phrase_dmr_db": None,
            "speech_free_music_recovery_db": None,
            "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
            "note": "Film creative intent is explicitly music-led/non-narrated; Dialogue Foreground Law does not apply.",
        }

    if speech_activity_detected is False:
        if intent == "narrated":
            return {
                "applicable": True,
                "status": "fail_no_detected_narration",
                "narration_intent": "narrated",
                "speech_activity_detected": False,
                "active_dmr_db": None,
                "worst_phrase_dmr_db": None,
                "speech_free_music_recovery_db": None,
                "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
                "guidance": (
                    "Narration is expected (narration_intent='narrated'), but no speech activity was detected above threshold "
                    "on the supplied dialogue stem. Check voice stem routing/gain rather than exempting as music-led."
                ),
            }
        return {
            "applicable": True,
            "status": "inconclusive_no_detected_speech_unknown_intent",
            "narration_intent": "unknown",
            "speech_activity_detected": False,
            "active_dmr_db": None,
            "worst_phrase_dmr_db": None,
            "speech_free_music_recovery_db": None,
            "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
            "guidance": (
                "No speech activity was detected above threshold and narration_intent is unknown. "
                "Do NOT assume this film is intentionally music-led: either set narration_intent='music_led' "
                "for instrumental deliverables or fix the silent/under-level narration stem."
            ),
        }

    if voice_active_dbfs is None or bgm_active_dbfs is None:
        return {
            "applicable": True,
            "status": "inconclusive_missing_stems",
            "narration_intent": intent,
            "speech_activity_detected": speech_activity_detected,
            "active_dmr_db": None,
            "worst_phrase_dmr_db": None,
            "speech_free_music_recovery_db": None,
            "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
            "note": "Isolated active-speech voice and BGM measurements are required; overall LUFS cannot verify dialogue balance.",
        }

    for nm, val in (
        ("voice_active_dbfs", voice_active_dbfs),
        ("bgm_active_dbfs", bgm_active_dbfs),
        ("bgm_speech_free_dbfs", bgm_speech_free_dbfs),
        ("worst_phrase_dmr_db", worst_phrase_dmr_db),
    ):
        if val is not None:
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                raise ValidationError("INVALID_AUDIO_METRIC", f"{nm} must be a finite number, got {val!r}")

    dmr = round(float(voice_active_dbfs) - float(bgm_active_dbfs), 2)
    wp_dmr = round(float(worst_phrase_dmr_db), 2) if worst_phrase_dmr_db is not None else None
    effective_dmr = min(dmr, wp_dmr) if wp_dmr is not None else dmr
    recovery = (
        round(float(bgm_speech_free_dbfs) - float(bgm_active_dbfs), 2)
        if bgm_speech_free_dbfs is not None
        else None
    )

    if brief_allows_music_dominant:
        status = "pass_brief_override"
        guidance = "Creative brief explicitly authorized music-dominant hierarchy."
    elif effective_dmr < 3.0:
        status = "fail_buried_dialogue"
        guidance = (
            f"Dialogue is masked/buried (mean DMR {dmr:+.2f} dB"
            + (f", worst phrase {wp_dmr:+.2f} dB" if wp_dmr is not None else "")
            + f" < 3.0 dB). Boost narration and apply phrase-aware music attenuation (-6 to -10 dB + 2-4 dB 900-3600 Hz vocal-pocket carve) "
            f"to reach +{min_target_dmr_db:.0f} to +12 dB."
        )
    elif effective_dmr < min_target_dmr_db:
        status = "warning_weak_dialogue_separation"
        guidance = (
            f"Dialogue separation (mean {dmr:+.2f} dB"
            + (f", worst phrase {wp_dmr:+.2f} dB" if wp_dmr is not None else "")
            + f") is below the +{min_target_dmr_db:.0f} dB Dialogue Foreground target; increase phrase-aware BGM attenuation or vocal-pocket carve."
        )
    else:
        status = "pass_dialogue_foreground"
        guidance = (
            f"Voice clearly dominates active speech ({dmr:+.2f} dB mean DMR"
            + (f", worst phrase {wp_dmr:+.2f} dB" if wp_dmr is not None else "")
            + ")"
            + (
                f" and music recovers by {recovery:+.2f} dB in speech-free windows."
                if recovery is not None and recovery >= 3.0
                else "."
            )
        )

    return {
        "applicable": True,
        "status": status,
        "narration_intent": intent,
        "speech_activity_detected": True if speech_activity_detected is None else bool(speech_activity_detected),
        "active_dmr_db": dmr,
        "worst_phrase_dmr_db": wp_dmr,
        "speech_free_music_recovery_db": recovery,
        "target_dmr_range_db": [min_target_dmr_db, ideal_max_dmr_db],
        "music_recovers_in_gaps": (recovery >= 3.0) if recovery is not None else None,
        "measurement_unit": "isolated_stem_stereo_rms_dbfs_not_lufs",
        "measurement_limitation": "Broadband stereo-power RMS ratio only; does NOT certify speech intelligibility—listen directly to verify clarity.",
        "guidance": guidance,
    }
