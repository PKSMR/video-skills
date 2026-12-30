"""WP06/WP06.5 Layer 2 Temporal QA: Reference-Screen Flash & Saturated-Red Pre-Screen (F-019) + Loop-Seam Detector.

SCOPE & STANDARDS HONESTY (Diagnostic Pre-Screen ONLY — NOT Certification):
  - Informed by W3C WCAG 2.2 SC 2.3.1 (Three Flashes or Below Threshold) and ITU-R BT.1702-3:
      * General flash: pair of opposing changes in relative luminance >= 0.10 where the darker state < 0.80.
      * Red flash: pair of opposing transitions involving saturated red where R / (R + G + B) >= 0.80
        and delta of (R - G - B) * 320 >= 20 (captures red-to-red and dark-red flashes even when delta-Y < 0.10).
      * Area criterion: > 25% of ANY 10-degree visual field (0.006 sr, approximated by WCAG as a 341x256 px
        patch on a 1024x768 reference screen = 1/3 x 1/3 = 11.1% of the frame). This module evaluates a
        sliding 1/3 x 1/3 spatial patch across a downsampled grid (default 36x27 -> 12x9 = 108-cell patch;
        > 27 cells = ~2.78% of full frame when concentrated inside one patch).
      * Temporal window: > 3 opposing pairs (> 6 opposing transitions) within ANY rolling 1.0 s window
        evaluated using decoded frame timestamps (`frame=best_effort_timestamp_time`).
  - LIMITATIONS:
      * Reference-screen pixel approximation ONLY; real viewing distance, display size, peak nits, and
        solid angle in steradians cannot be determined from encoded video pixels.
      * Downsampling averages sub-cell checkerboards/fine stripes and can miss high-spatial-frequency patterns.
      * SDR sRGB-transfer assumption ONLY: HDR / PQ / HLG / BT.2020 inputs return INCONCLUSIVE.
      * Missing/non-monotonic/mismatched decoded PTS or incomplete decode return INCONCLUSIVE (never PASS).
      * A PASS result from this heuristic pre-screen does NOT certify WCAG 2.2 compliance or guarantee
        photosensitivity safety.
  - Streaming memory bound: `analyze_flash_stream()` processes one decoded RGB24 frame at a time with
    per-cell rolling deques trimmed strictly to 1.0 s.
"""

from __future__ import annotations

from collections import deque
import json
import math
from pathlib import Path
import struct
import subprocess
from typing import Any, Iterable, Iterator

from .media_utils import _iter_wav_pcm_chunks
from .quality import QualityFinding
from .security import open_streaming_subprocess, run_subprocess_safe

NON_CERTIFICATION_DISCLAIMER = (
    "Reference-screen heuristic pre-screen informed by W3C WCAG 2.2 SC 2.3.1 & ITU-R BT.1702-3. "
    "Does NOT certify compliance or guarantee photosensitivity safety; actual viewing distance, screen "
    "brightness, solid angle (0.006 sr), and fine sub-grid patterns cannot be verified from downsampled pixels."
)


def _srgb_to_linear(v_u8: int) -> float:
    c = v_u8 / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


_SRGB_LUT: tuple[float, ...] = tuple(_srgb_to_linear(i) for i in range(256))


def rgb_to_rel_luminance(r: int, g: int, b: int) -> float:
    return 0.2126 * _SRGB_LUT[r] + 0.7152 * _SRGB_LUT[g] + 0.0722 * _SRGB_LUT[b]


def saturated_red_metrics(r: int, g: int, b: int) -> tuple[bool, float]:
    """Return `(is_saturated_red, red_value)` per W3C WCAG 2.2 linear-channel formula."""
    rl, gl, bl = _SRGB_LUT[r], _SRGB_LUT[g], _SRGB_LUT[b]
    total = rl + gl + bl
    if total <= 1e-6:
        return False, 0.0
    is_sat = (rl / total) >= 0.80
    r_val = max(0.0, (rl - gl - bl) * 320.0)
    return is_sat, r_val


def _max_patch_active_cells(
    active_mask: list[bool],
    width: int,
    height: int,
    win_w: int,
    win_h: int,
) -> tuple[int, tuple[int, int]]:
    """Find max count of active cells inside any sliding `win_w x win_h` 10-deg visual-field patch."""
    # 2D prefix sum for O(width * height) exact sliding-window evaluation
    stride = width + 1
    ps = [0] * ((height + 1) * stride)
    for y in range(height):
        row_acc = 0
        row_off = (y + 1) * stride
        prev_off = y * stride
        base = y * width
        for x in range(width):
            if active_mask[base + x]:
                row_acc += 1
            ps[row_off + x + 1] = ps[prev_off + x + 1] + row_acc

    best = 0
    best_xy = (0, 0)
    for y in range(0, height - win_h + 1):
        y2 = y + win_h
        for x in range(0, width - win_w + 1):
            x2 = x + win_w
            cnt = ps[y2 * stride + x2] - ps[y * stride + x2] - ps[y2 * stride + x] + ps[y * stride + x]
            if cnt > best:
                best = cnt
                best_xy = (x, y)
    return best, best_xy


def analyze_flash_stream(
    rgb_frames: Iterable[tuple[float, bytes]],
    *,
    width: int,
    height: int,
    patch_area_ratio_threshold: float = 0.25,
    general_luma_delta: float = 0.10,
    dark_luma_ceiling: float = 0.80,
    red_delta_threshold: float = 20.0,
    max_flashes_per_sec: int = 3,
    artifact_label: str = "video",
) -> dict[str, Any]:
    """Streaming per-cell sliding 1.0 s general-flash & saturated-red pre-screen across 10-deg reference patches."""
    n_cells = width * height
    if n_cells <= 0:
        return {
            "status": "INCONCLUSIVE",
            "reason": "invalid_grid_dimensions",
            "frames_analyzed": 0,
            "general_flash_windows": [],
            "red_flash_windows": [],
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }

    # Approximate WCAG 10-degree visual field (341x256 on 1024x768 = 1/3 x 1/3 of reference screen)
    win_w = max(1, min(width, int(round(width / 3.0))))
    win_h = max(1, min(height, int(round(height / 3.0))))
    patch_cells = win_w * win_h
    min_hazard_cells = int(math.floor(patch_cells * patch_area_ratio_threshold)) + 1

    gen_anchor_y: list[float] | None = None
    gen_dir = [0] * n_cells
    gen_trans_deques: list[deque[float]] = [deque() for _ in range(n_cells)]

    red_anchor_val: list[float] | None = None
    red_anchor_sat: list[bool] | None = None
    red_dir = [0] * n_cells
    red_trans_deques: list[deque[float]] = [deque() for _ in range(n_cells)]

    # > 3 opposing pairs = >= 7 opposing transitions inside ANY rolling 1.0 s PTS window
    trans_limit = max_flashes_per_sec * 2

    general_violations: list[dict[str, Any]] = []
    red_violations: list[dict[str, Any]] = []
    frames_analyzed = 0
    last_pts: float | None = None
    non_monotonic_pts = False
    truncated_frame = False
    max_gen_patch_frac = 0.0
    max_red_patch_frac = 0.0

    for pts_s, buf in rgb_frames:
        if not math.isfinite(pts_s):
            non_monotonic_pts = True
            break
        if last_pts is not None and pts_s < last_pts - 1e-6:
            non_monotonic_pts = True
            break
        if len(buf) < n_cells * 3:
            truncated_frame = True
            break
        last_pts = pts_s
        frames_analyzed += 1

        if gen_anchor_y is None or red_anchor_val is None or red_anchor_sat is None:
            gen_anchor_y = [rgb_to_rel_luminance(buf[i], buf[i + 1], buf[i + 2]) for i in range(0, n_cells * 3, 3)]
            r_init = [saturated_red_metrics(buf[i], buf[i + 1], buf[i + 2]) for i in range(0, n_cells * 3, 3)]
            red_anchor_sat = [x[0] for x in r_init]
            red_anchor_val = [x[1] for x in r_init]
            continue

        gen_hazard_mask = [False] * n_cells
        red_hazard_mask = [False] * n_cells
        cutoff = pts_s - 1.0

        for idx in range(n_cells):
            bi = idx * 3
            r_u8, g_u8, b_u8 = buf[bi], buf[bi + 1], buf[bi + 2]

            # 1) General flash per-cell opposing transition (keep anchor on sub-threshold frames!)
            y1 = rgb_to_rel_luminance(r_u8, g_u8, b_u8)
            dy = y1 - gen_anchor_y[idx]
            if abs(dy) >= general_luma_delta:
                if min(y1, gen_anchor_y[idx]) < dark_luma_ceiling:
                    new_gd = 1 if dy > 0 else -1
                    if new_gd != gen_dir[idx]:
                        gen_trans_deques[idx].append(pts_s)
                        gen_dir[idx] = new_gd
                gen_anchor_y[idx] = y1

            gdq = gen_trans_deques[idx]
            while gdq and gdq[0] < cutoff:
                gdq.popleft()
            if len(gdq) > trans_limit:
                gen_hazard_mask[idx] = True

            # 2) Saturated-red per-cell opposing transition (catches red-to-red & dark-red even when ΔY < 0.10!)
            r_sat, r_val = saturated_red_metrics(r_u8, g_u8, b_u8)
            r_diff = r_val - red_anchor_val[idx]
            if (r_sat or red_anchor_sat[idx]) and abs(r_diff) >= red_delta_threshold:
                new_rd = 1 if r_diff > 0 else -1
                if new_rd != red_dir[idx]:
                    red_trans_deques[idx].append(pts_s)
                    red_dir[idx] = new_rd
                red_anchor_val[idx] = r_val
                red_anchor_sat[idx] = r_sat
            elif not r_sat and not red_anchor_sat[idx]:
                red_anchor_val[idx] = r_val

            rdq = red_trans_deques[idx]
            while rdq and rdq[0] < cutoff:
                rdq.popleft()
            if len(rdq) > trans_limit:
                red_hazard_mask[idx] = True

        g_cnt, g_xy = _max_patch_active_cells(gen_hazard_mask, width, height, win_w, win_h)
        g_frac = g_cnt / patch_cells
        if g_frac > max_gen_patch_frac:
            max_gen_patch_frac = g_frac
        if g_cnt >= min_hazard_cells:
            if not general_violations or (pts_s - general_violations[-1]["window_end_s"]) > 0.25:
                general_violations.append({
                    "window_start_s": round(max(0.0, pts_s - 1.0), 3),
                    "window_end_s": round(pts_s, 3),
                    "patch_xy": list(g_xy),
                    "patch_size_cells": [win_w, win_h],
                    "active_cells_in_patch": g_cnt,
                    "patch_active_ratio": round(g_frac, 3),
                })

        r_cnt, r_xy = _max_patch_active_cells(red_hazard_mask, width, height, win_w, win_h)
        r_frac = r_cnt / patch_cells
        if r_frac > max_red_patch_frac:
            max_red_patch_frac = r_frac
        if r_cnt >= min_hazard_cells:
            if not red_violations or (pts_s - red_violations[-1]["window_end_s"]) > 0.25:
                red_violations.append({
                    "window_start_s": round(max(0.0, pts_s - 1.0), 3),
                    "window_end_s": round(pts_s, 3),
                    "patch_xy": list(r_xy),
                    "patch_size_cells": [win_w, win_h],
                    "active_cells_in_patch": r_cnt,
                    "patch_active_ratio": round(r_frac, 3),
                })

    if non_monotonic_pts or truncated_frame or frames_analyzed < 3:
        reason = "non_monotonic_or_non_finite_pts" if non_monotonic_pts else (
            "truncated_frame_payload" if truncated_frame else "insufficient_frames_lt_3"
        )
        return {
            "status": "INCONCLUSIVE",
            "reason": reason,
            "frames_analyzed": frames_analyzed,
            "grid_size": [width, height],
            "reference_patch_cells": [win_w, win_h],
            "general_flash_windows": general_violations,
            "red_flash_windows": red_violations,
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }

    findings: list[QualityFinding] = []
    for gv in general_violations:
        findings.append(QualityFinding(
            finding_code="TEMPORAL_POTENTIAL_GENERAL_FLASH_HAZARD",
            layer="layer_2_temporal",
            severity="critical",
            evidence_tier="instrumented_quantitative",
            status="FAIL",
            affected_artifact=artifact_label,
            target={"kind": "interval_s", "start_s": gv["window_start_s"], "end_s": gv["window_end_s"], "patch_xy": gv["patch_xy"]},
            measurement_method="sliding_10deg_patch_per_cell_pts_prescreen",
            observed_value=gv,
            threshold_or_profile={
                "max_flashes_per_1s": max_flashes_per_sec,
                "patch_area_ratio_threshold": patch_area_ratio_threshold,
                "reference_patch_cells": [win_w, win_h],
                "luma_delta": general_luma_delta,
                "dark_luma_ceiling": dark_luma_ceiling,
            },
            evidence_refs=(),
            confidence_limitations=NON_CERTIFICATION_DISCLAIMER,
            suggested_action="Slow transition cadence, reduce contrast delta, or shrink flashing region; verify with specialized PSE tooling and human review.",
            repair_eligibility="category_c",
            required_authorization="explicit_human_approval",
        ))
    for rv in red_violations:
        findings.append(QualityFinding(
            finding_code="TEMPORAL_POTENTIAL_RED_FLASH_HAZARD",
            layer="layer_2_temporal",
            severity="critical",
            evidence_tier="instrumented_quantitative",
            status="FAIL",
            affected_artifact=artifact_label,
            target={"kind": "interval_s", "start_s": rv["window_start_s"], "end_s": rv["window_end_s"], "patch_xy": rv["patch_xy"]},
            measurement_method="sliding_10deg_patch_per_cell_saturated_red_prescreen",
            observed_value=rv,
            threshold_or_profile={
                "max_red_flashes_per_1s": max_flashes_per_sec,
                "patch_area_ratio_threshold": patch_area_ratio_threshold,
                "reference_patch_cells": [win_w, win_h],
                "red_delta_threshold": red_delta_threshold,
            },
            evidence_refs=(),
            confidence_limitations=NON_CERTIFICATION_DISCLAIMER,
            suggested_action="Eliminate rapid saturated-red oscillations immediately and re-verify with specialized PSE tooling.",
            repair_eligibility="category_c",
            required_authorization="explicit_human_approval",
        ))

    status = "FAIL" if (general_violations or red_violations) else "PASS"
    return {
        "status": status,
        "frames_analyzed": frames_analyzed,
        "grid_size": [width, height],
        "reference_patch_cells": [win_w, win_h],
        "min_hazard_cells_in_patch": min_hazard_cells,
        "max_general_patch_active_ratio": round(max_gen_patch_frac, 3),
        "max_red_patch_active_ratio": round(max_red_patch_frac, 3),
        "general_flash_windows": general_violations,
        "red_flash_windows": red_violations,
        "findings": [f.to_dict() for f in findings],
        "disclaimer": NON_CERTIFICATION_DISCLAIMER,
    }


def analyze_flash_and_red_sequence(
    rgb_frames: list[tuple[float, bytes]],
    *,
    width: int,
    height: int,
    patch_area_ratio_threshold: float = 0.25,
    general_luma_delta: float = 0.10,
    dark_luma_ceiling: float = 0.80,
    red_delta_threshold: float = 20.0,
    max_flashes_per_sec: int = 3,
    artifact_label: str = "video",
) -> dict[str, Any]:
    """Backward-compatible wrapper around `analyze_flash_stream`."""
    return analyze_flash_stream(
        rgb_frames,
        width=width,
        height=height,
        patch_area_ratio_threshold=patch_area_ratio_threshold,
        general_luma_delta=general_luma_delta,
        dark_luma_ceiling=dark_luma_ceiling,
        red_delta_threshold=red_delta_threshold,
        max_flashes_per_sec=max_flashes_per_sec,
        artifact_label=artifact_label,
    )


def analyze_video_flashes_streaming(
    video_path: Path,
    *,
    ffmpeg: str,
    ffprobe: str,
    grid_w: int = 36,
    grid_h: int = 27,
    timeout_s: float = 180.0,
    probe_timeout_s: float | None = None,
) -> dict[str, Any]:
    """Stream-decode video frames one-by-one with verified colorimetry and decoded frame PTS.

    Returns INCONCLUSIVE (never silent PASS) on HDR/PQ/HLG/BT.2020 inputs, missing/invalid/mismatched
    decoded frame timestamps, or incomplete/failed decoding.
    """
    # 1. Pre-check colorimetry so HDR/PQ/HLG/BT.2020 is never mis-fed into sRGB LUT
    color_probe_to = min(30.0, timeout_s) if probe_timeout_s is None else probe_timeout_s
    pts_probe_to = min(timeout_s, 120.0) if probe_timeout_s is None else probe_timeout_s
    meta_r = run_subprocess_safe(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=color_primaries,color_transfer,color_space,color_range,pix_fmt",
         "-of", "json", str(video_path)],
        timeout_s=color_probe_to,
    )
    if meta_r.returncode != 0:
        return {"status": "INCONCLUSIVE", "reason": "ffprobe_color_probe_failed", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}
    try:
        v_meta = (json.loads(meta_r.stdout).get("streams") or [{}])[0]
    except Exception:
        return {"status": "INCONCLUSIVE", "reason": "ffprobe_color_json_invalid", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}

    if (
        v_meta.get("color_primaries") in ("bt2020", "smpte431", "smpte432")
        or v_meta.get("color_transfer") in ("smpte2084", "arib-std-b67", "bt2020-10", "bt2020-12")
        or v_meta.get("color_space") in ("bt2020nc", "bt2020c")
    ):
        return {
            "status": "INCONCLUSIVE",
            "reason": "hdr_or_wide_gamut_unsupported_by_srgb_lut",
            "color_metadata": v_meta,
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }

    # 2. Query ACTUAL decoded frame timestamps (NOT packet order, NO silent 1/30 fallback!)
    fr_r = run_subprocess_safe(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(video_path)],
        timeout_s=pts_probe_to,
    )
    if fr_r.returncode != 0:
        return {"status": "INCONCLUSIVE", "reason": "ffprobe_frame_pts_failed", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}
    try:
        raw_frames = json.loads(fr_r.stdout).get("frames") or []
        pts_list = [float(f["best_effort_timestamp_time"]) for f in raw_frames if f.get("best_effort_timestamp_time") not in (None, "N/A")]
    except Exception:
        return {"status": "INCONCLUSIVE", "reason": "invalid_frame_pts_json", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}

    if not pts_list or len(pts_list) != len(raw_frames):
        return {
            "status": "INCONCLUSIVE",
            "reason": "missing_or_incomplete_decoded_pts",
            "pts_count": len(pts_list),
            "decoded_entries": len(raw_frames),
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }

    # 3. Stream raw RGB24 frames via bounded F-030 streaming runner (wall-clock deadline + concurrent stderr drain)
    frame_bytes = grid_w * grid_h * 3
    max_raw_bytes = max(256 * 1024 * 1024, (len(pts_list) + 1) * frame_bytes)
    decoded_count = 0
    stream_cmd = [
        ffmpeg, "-v", "error", "-i", str(video_path),
        "-vf", f"scale={grid_w}:{grid_h}", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    try:
        with open_streaming_subprocess(
            stream_cmd,
            timeout_s=timeout_s,
            max_stdout_bytes=max_raw_bytes,
            max_stderr_bytes=256 * 1024,
        ) as sess:
            def _iter_frames() -> Iterator[tuple[float, bytes]]:
                nonlocal decoded_count
                pending = bytearray()
                for chunk in sess.iter_chunks():
                    pending.extend(chunk)
                    while len(pending) >= frame_bytes:
                        frame_buf = bytes(pending[:frame_bytes])
                        del pending[:frame_bytes]
                        if decoded_count >= len(pts_list):
                            yield (float("nan"), frame_buf)
                            return
                        pts = pts_list[decoded_count]
                        decoded_count += 1
                        yield (pts, frame_buf)
                if pending:
                    yield (float("nan"), bytes(pending))

            result = analyze_flash_stream(_iter_frames(), width=grid_w, height=grid_h, artifact_label=video_path.name)
            stream_res = sess.finish()
    except Exception as exc:
        return {"status": "INCONCLUSIVE", "reason": f"decode_exception:{str(exc)[:120]}", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}

    if stream_res.timed_out:
        return {"status": "INCONCLUSIVE", "reason": "ffmpeg_decode_timeout", "elapsed_s": stream_res.elapsed_s, "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}
    if stream_res.cancelled:
        return {"status": "INCONCLUSIVE", "reason": "ffmpeg_decode_cancelled", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}
    if stream_res.output_limit_exceeded:
        return {"status": "INCONCLUSIVE", "reason": "ffmpeg_output_limit_exceeded", "findings": [], "disclaimer": NON_CERTIFICATION_DISCLAIMER}
    if stream_res.status != "completed" or stream_res.stderr_excerpt:
        return {
            "status": "INCONCLUSIVE",
            "reason": "ffmpeg_incomplete_or_error_decode",
            "returncode": stream_res.returncode,
            "stderr_excerpt": stream_res.stderr_excerpt[:200],
            "stderr_truncated": stream_res.stderr_truncated,
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }
    if decoded_count != len(pts_list):
        return {
            "status": "INCONCLUSIVE",
            "reason": "decoded_frame_count_pts_mismatch",
            "decoded_count": decoded_count,
            "pts_count": len(pts_list),
            "findings": [],
            "disclaimer": NON_CERTIFICATION_DISCLAIMER,
        }
    result["color_metadata"] = v_meta
    return result


def extract_downsampled_rgb_frames_with_pts(
    video_path: Path,
    *,
    ffmpeg: str,
    ffprobe: str,
    grid_w: int = 36,
    grid_h: int = 27,
    timeout_s: float = 120.0,
) -> list[tuple[float, bytes]]:
    """Decode RGB24 frames paired with decoded `best_effort_timestamp_time` (raises on missing PTS)."""
    fr_r = run_subprocess_safe(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(video_path)],
        timeout_s=timeout_s,
    )
    if fr_r.returncode != 0:
        raise RuntimeError(f"Failed probing decoded frame PTS: {fr_r.stderr[:200]}")
    raw_frames = json.loads(fr_r.stdout).get("frames") or []
    pts_list = [float(f["best_effort_timestamp_time"]) for f in raw_frames if f.get("best_effort_timestamp_time") not in (None, "N/A")]
    if not pts_list or len(pts_list) != len(raw_frames):
        raise RuntimeError("Decoded frame PTS missing or incomplete; refusing to synthesize 30fps timestamps.")

    frame_bytes = grid_w * grid_h * 3
    max_rgb_bytes = max(frame_bytes * (len(pts_list) + 2), 16 * 1024 * 1024)
    buf = bytearray()
    with open_streaming_subprocess(
        [ffmpeg, "-v", "error", "-i", str(video_path), "-vf", f"scale={grid_w}:{grid_h}", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        timeout_s=timeout_s,
        max_stdout_bytes=max_rgb_bytes,
        chunk_size=65536,
    ) as stream:
        for chunk in stream.iter_chunks():
            buf.extend(chunk)
    res = stream.result
    if res is None or res.status != "completed" or res.returncode != 0:
        detail = "" if res is None else f"status={res.status} rc={res.returncode} reason={res.incomplete_reason} stderr={res.stderr_excerpt[:240]}"
        raise RuntimeError(f"Failed decoding RGB24 frames: {detail}")
    raw_bytes = bytes(buf)
    n_frames = len(raw_bytes) // frame_bytes
    if n_frames != len(pts_list):
        raise RuntimeError(f"Decoded frame count ({n_frames}) != PTS count ({len(pts_list)})")
    return [(pts_list[i], raw_bytes[i * frame_bytes : (i + 1) * frame_bytes]) for i in range(n_frames)]


def analyze_loop_seam(
    video_path: Path,
    *,
    ffmpeg: str,
    ffprobe: str,
    loop_intent: str = "not_loop",  # "seamless" | "abrupt_ok" | "not_loop"
    max_seamless_mad: float = 8.0,
    max_audio_jump_db: float = 12.0,
    timeout_s: float = 60.0,
) -> dict[str, Any]:
    """Evaluate first/last frame visual continuity and audio head/tail step for loop deliverables."""
    if loop_intent == "not_loop":
        return {"status": "NOT_APPLICABLE", "loop_intent": loop_intent, "findings": []}

    try:
        frames = extract_downsampled_rgb_frames_with_pts(video_path, ffmpeg=ffmpeg, ffprobe=ffprobe, grid_w=32, grid_h=18, timeout_s=timeout_s)
    except RuntimeError as exc:
        return {"status": "INCONCLUSIVE", "loop_intent": loop_intent, "reason": str(exc)[:200], "findings": []}
    if len(frames) < 2:
        return {"status": "INCONCLUSIVE", "loop_intent": loop_intent, "findings": []}

    first_rgb = frames[0][1]
    last_rgb = frames[-1][1]
    mad = sum(abs(a - b) for a, b in zip(first_rgb, last_rgb)) / max(1, len(first_rgb))

    # Optional audio head vs tail 50 ms RMS step (O(1) bounded streaming PCM head/tail capture)
    audio_jump_db: float | None = None
    win = 800  # 50 ms at 16 kHz mono (1600 bytes)
    win_bytes = win * 2
    head_buf = bytearray()
    tail_buf = bytearray()
    total_pcm = 0
    with open_streaming_subprocess(
        [ffmpeg, "-v", "error", "-i", str(video_path), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
        timeout_s=timeout_s,
        max_stdout_bytes=128 * 1024 * 1024,
        chunk_size=65536,
    ) as a_stream:
        for chunk in _iter_wav_pcm_chunks(a_stream.iter_chunks()):
            total_pcm += len(chunk)
            if len(head_buf) < win_bytes:
                head_buf.extend(chunk[: win_bytes - len(head_buf)])
            if len(chunk) >= win_bytes:
                tail_buf = bytearray(chunk[-win_bytes:])
            else:
                tail_buf.extend(chunk)
                if len(tail_buf) > win_bytes:
                    del tail_buf[: len(tail_buf) - win_bytes]
    a_res = a_stream.result
    if a_res is not None and a_res.status == "completed" and a_res.returncode == 0 and total_pcm >= win_bytes * 2:
        head = struct.unpack(f"<{win}h", bytes(head_buf[:win_bytes]))
        tail = struct.unpack(f"<{win}h", bytes(tail_buf[-win_bytes:]))
        h_rms = math.sqrt(sum(x * x for x in head) / win) / 32768.0
        t_rms = math.sqrt(sum(x * x for x in tail) / win) / 32768.0
        audio_jump_db = round(abs(20.0 * math.log10(max(h_rms, 1e-6)) - 20.0 * math.log10(max(t_rms, 1e-6))), 2)

    findings: list[QualityFinding] = []
    status = "PASS"
    if loop_intent == "seamless":
        if mad > max_seamless_mad:
            status = "WARNING"
            findings.append(QualityFinding(
                finding_code="LOOP_SEAM_VISUAL_DISCONTINUITY",
                layer="layer_2_temporal",
                severity="warning",
                evidence_tier="context_heuristic",
                status="WARNING",
                affected_artifact=video_path.name,
                target={"kind": "loop_boundary", "first_frame": 0, "last_frame": len(frames) - 1},
                measurement_method="first_vs_last_frame_rgb_mad_32x18",
                observed_value=round(mad, 2),
                threshold_or_profile={"max_seamless_mad": max_seamless_mad, "loop_intent": loop_intent},
                evidence_refs=(),
                confidence_limitations="Pixel MAD ignores semantic symmetry and motion-velocity direction.",
                suggested_action="Match opening/closing frame geometry & motion or mark loop_intent='abrupt_ok' if intentional.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
        if audio_jump_db is not None and audio_jump_db > max_audio_jump_db:
            status = "WARNING"
            findings.append(QualityFinding(
                finding_code="LOOP_SEAM_AUDIO_DISCONTINUITY",
                layer="layer_4_audio_quality",
                severity="warning",
                evidence_tier="context_heuristic",
                status="WARNING",
                affected_artifact=video_path.name,
                target={"kind": "loop_boundary_audio"},
                measurement_method="head_vs_tail_50ms_rms_delta_db",
                observed_value=audio_jump_db,
                threshold_or_profile={"max_audio_jump_db": max_audio_jump_db},
                evidence_refs=(),
                confidence_limitations="Broadband RMS delta only; does not detect phase clicks.",
                suggested_action="Add short seamless crossfade across loop tail into head.",
                repair_eligibility="category_b",
                required_authorization="explicit_authorization",
            ))

    return {
        "status": status,
        "loop_intent": loop_intent,
        "first_last_rgb_mad": round(mad, 3),
        "audio_head_tail_jump_db": audio_jump_db,
        "findings": [f.to_dict() for f in findings],
    }
