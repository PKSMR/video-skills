"""WP06 Quality Intelligence & Bounded Targeted Repair Experiment.

Runs non-destructive experiments on COPIES of existing local renders (never mutates original
pending-review artifacts):
  1. Clean negative control on a copy of VERNIER master.mp4 (flash pre-screen + honest PENDING_USER_REVIEW).
  2. Defect-injection #1: Untagged BT.709 color metadata on a copy of WP05 AV fixture -> detect -> authorized
     Category B retag_bt709_container (-c copy) -> verify post-repair PASS.
  3. Defect-injection #2: -12 dB attenuated audio on a copy of WP05 AV fixture -> detect loudness deviation ->
     authorized Category B renormalize_audio_master (-c:v copy) -> verify post-repair LUFS within profile.
  4. Rollback safety verification: forced regression handler rejected and prior valid bytes restored SHA-exact.
  5. WP05 Gap 2D: Real Hindi (Devanagari) + Arabic + mixed English burned-in caption render using local OS
     fonts (when available) via FFmpeg libass `subtitles` filter (exported as PNGs for visual inspection).
  6. Section 28 performance & memory measurements (quick_draft, standard_review, final_delivery, flash scan,
     loop seam, repair + post-repair QA) with tracemalloc peak heap.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
import tracemalloc
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills.media_utils import find_media_bins
from video_skills.quality import (
    QualityFinding,
    UnifiedQualityReport,
    resolve_quality_profile,
    select_review_frames,
)
from video_skills.repair import (
    BoundedRepairOrchestrator,
    build_repair_plan,
    create_quality_evidence_package,
)
from video_skills.security import run_subprocess_safe
from video_skills.state import compute_file_sha256
from video_skills.temporal_qa import (
    analyze_flash_and_red_sequence,
    analyze_loop_seam,
    extract_downsampled_rgb_frames_with_pts,
)


def _has_filter(ffmpeg: str, name: str) -> bool:
    r = run_subprocess_safe([ffmpeg, "-v", "error", "-filters"], timeout_s=15.0)
    return r.returncode == 0 and any(re.match(rf"^\s*[A-Z\.]{{2,4}}\s+{re.escape(name)}\s", ln) for ln in r.stdout.splitlines())


def _run_verify_render(video: Path, ffmpeg_dir: str | None, *, expected_color: str | None = None, loudness: bool = False, no_clip: bool = False) -> dict[str, Any]:
    cmd = [sys.executable, str(SKILL_ROOT / "scripts" / "verify_render.py"), str(video)]
    if ffmpeg_dir:
        cmd += ["--ffmpeg-dir", ffmpeg_dir]
    if expected_color:
        cmd += ["--expected-color-space", expected_color]
    if loudness:
        cmd.append("--measure-loudness")
    if no_clip:
        cmd.append("--no-clipping")
    r = run_subprocess_safe(cmd, timeout_s=120.0)
    return json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"ok": False, "failures": [r.stderr[:240]]}


def _retag_bt709(ffmpeg: str, src: Path, dst: Path, _prop: dict[str, Any]) -> None:
    r = run_subprocess_safe(
        [ffmpeg, "-y", "-v", "error", "-i", str(src), "-c", "copy",
         "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-movflags", "+faststart", str(dst)],
        timeout_s=120.0,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:240])


def _renorm_audio(ffmpeg: str, src: Path, dst: Path, _prop: dict[str, Any]) -> None:
    r1 = run_subprocess_safe(
        [ffmpeg, "-v", "info", "-i", str(src), "-vn",
         "-af", "loudnorm=I=-16.0:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        timeout_s=120.0,
    )
    m = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", r1.stderr)
    if not m:
        raise RuntimeError("Failed parsing pass-1 loudnorm JSON")
    st = json.loads(m.group(0))
    af = (
        f"loudnorm=I=-16.0:TP=-1.5:LRA=11:linear=true:"
        f"measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
        f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:"
        f"offset={st['target_offset']}"
    )
    r2 = run_subprocess_safe(
        [ffmpeg, "-y", "-v", "error", "-i", str(src), "-c:v", "copy", "-af", af,
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)],
        timeout_s=120.0,
    )
    if r2.returncode != 0:
        raise RuntimeError(r2.stderr[:240])


def _escape_sub_filter_path(p: Path) -> str:
    # Escape Windows drive colon and backslashes for FFmpeg subtitles filter
    return str(p.resolve()).replace("\\", "/").replace(":", "\\:")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg-dir", default=os.environ.get("FFMPEG_DIR"))
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "out" / "wp06-quality-experiment"))
    ap.add_argument("--stills-dir", default=None, help="Optional dir to write rendered Unicode caption PNG plates")
    args = ap.parse_args()

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    if not ffmpeg or not ffprobe:
        raise SystemExit("FFmpeg and FFprobe are required.")

    out_dir = Path(args.out_dir).resolve()
    work_dir = out_dir / "copies"
    work_dir.mkdir(parents=True, exist_ok=True)
    stills_out = Path(args.stills_dir).resolve() if args.stills_dir else (out_dir / "unicode_plates")
    stills_out.mkdir(parents=True, exist_ok=True)

    vernier_src = REPO_ROOT / "out" / "wp04-vernier-benchmark" / "render_out" / "master.mp4"
    wp05_src = REPO_ROOT / "out" / "wp05-av-fixture" / "wp05_av_final_master.mp4"
    report: dict[str, Any] = {
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "ffmpeg_version": run_subprocess_safe([ffmpeg, "-version"], timeout_s=10.0).stdout.splitlines()[0],
        },
        "experiments": {},
        "timings_and_heap": {},
    }

    # 1. Clean negative control on COPY of VERNIER master.mp4 + profile timings
    if vernier_src.is_file():
        v_copy = work_dir / "vernier_copy_readonly_qa.mp4"
        shutil.copy2(vernier_src, v_copy)
        v_sha = compute_file_sha256(v_copy)
        for prof_id in ("quick_draft", "standard_review", "final_delivery"):
            qprof = resolve_quality_profile(prof_id)
            tracemalloc.start()
            t0 = time.perf_counter()
            vr = _run_verify_render(
                v_copy, args.ffmpeg_dir,
                expected_color="bt709" if qprof.check_media_deep_decode else None,
                loudness=qprof.check_audio_loudness,
                no_clip=qprof.check_audio_clipping,
            )
            rf = None
            if qprof.check_temporal_flashes:
                rgb_seq = extract_downsampled_rgb_frames_with_pts(v_copy, ffmpeg=ffmpeg, ffprobe=ffprobe)
                rf = analyze_flash_and_red_sequence(rgb_seq, width=32, height=18, artifact_label=v_copy.name)
            dt = time.perf_counter() - t0
            _cur_b, peak_b = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            report["timings_and_heap"][f"vernier_{prof_id}"] = {
                "elapsed_s": round(dt, 3),
                "python_tracemalloc_peak_mb": round(peak_b / (1024 * 1024), 2),
                "verify_ok": vr.get("ok"),
                "flash_status": rf["status"] if rf else "NOT_EXECUTED",
                "frames_analyzed": rf["frames_analyzed"] if rf else 0,
            }

        ls = analyze_loop_seam(v_copy, ffmpeg=ffmpeg, ffprobe=ffprobe, loop_intent="not_loop")
        report["experiments"]["vernier_clean_control"] = {
            "source_sha256_preserved": compute_file_sha256(vernier_src) == v_sha,
            "flash_prescreen": rf["status"] if rf else "NOT_EXECUTED",
            "general_flash_windows": len(rf["general_flash_windows"]) if rf else 0,
            "red_flash_windows": len(rf["red_flash_windows"]) if rf else 0,
            "loop_seam_status": ls["status"],
            "layer_7_creative_quality": "NOT_EXECUTED_BY_SCRIPT",
            "layer_8_human_approval": "PENDING_USER_REVIEW",
        }

    # 2. Defect injection on COPIES of WP05 AV fixture
    if wp05_src.is_file():
        wp05_orig_sha = compute_file_sha256(wp05_src)

        # Defect #1: Wrong color metadata (smpte170m tagged on BT.709 SDR footage)
        d1_file = work_dir / "wp05_defect_wrong_color.mp4"
        run_subprocess_safe(
            [ffmpeg, "-y", "-v", "error", "-i", str(wp05_src), "-c:v", "libx264", "-preset", "ultrafast",
             "-pix_fmt", "yuv420p", "-colorspace", "smpte170m", "-color_primaries", "smpte170m", "-color_trc", "smpte170m",
             "-c:a", "copy", str(d1_file)],
            timeout_s=120.0,
        )
        d1_before = _run_verify_render(d1_file, args.ffmpeg_dir, expected_color="bt709")
        d1_sha = compute_file_sha256(d1_file)
        d1_findings = [
            QualityFinding(
                finding_code="MEDIA_TECHNICAL_FAILURE", layer="layer_1_media_integrity", severity="error",
                evidence_tier="deterministic_structural", status="FAIL", affected_artifact=d1_file.name,
                target={"kind": "video_file"}, measurement_method="verify_render",
                observed_value=str(fm), threshold_or_profile={"expected_color_space": "bt709"},
                evidence_refs=(), confidence_limitations="Container metadata only.",
                suggested_action="Retag BT.709 metadata (-c copy).", repair_eligibility="category_b",
                required_authorization="allow_category_b",
            ) for fm in d1_before.get("failures", [])
        ]
        d1_uq = UnifiedQualityReport(
            str(d1_file), d1_sha, "wp05_av_copy", 1, {}, resolve_quality_profile("standard_review"),
            {"layer_1_media_integrity": "FAIL" if d1_findings else "PASS", "layer_8_human_approval": "PENDING_USER_REVIEW"},
            d1_findings, legacy_verify_render=d1_before,
            review_frames=select_review_frames(600, 30000 / 1001, max_frames=6),
        )
        d1_plan = build_repair_plan(d1_uq)
        t0 = time.perf_counter()
        d1_res = BoundedRepairOrchestrator(max_iterations=2, allow_category_b=True).execute_repair(
            d1_plan, d1_file, out_dir, expected_artifact_sha256=d1_sha,
            handlers={"retag_bt709_container": lambda s, d, p: _retag_bt709(ffmpeg, s, d, p)},
            verifier=lambda p: (len((v := _run_verify_render(p, args.ffmpeg_dir, expected_color="bt709")).get("failures", [])), [str(x)[:60] for x in v.get("failures", [])]),
        )
        d1_after = _run_verify_render(d1_file, args.ffmpeg_dir, expected_color="bt709")
        report["experiments"]["defect_1_untagged_bt709"] = {
            "before_ok": d1_before.get("ok"),
            "before_failures": d1_before.get("failures"),
            "repair_result": d1_res,
            "after_ok": d1_after.get("ok"),
            "after_failures": d1_after.get("failures"),
            "elapsed_s": round(time.perf_counter() - t0, 3),
        }

        # Defect #2: Attenuated -12 dB audio (LUFS deviates ~ -28 LUFS vs -16 target)
        d2_file = work_dir / "wp05_defect_quiet_audio.mp4"
        run_subprocess_safe(
            [ffmpeg, "-y", "-v", "error", "-i", str(wp05_src), "-c:v", "copy", "-af", "volume=-12dB", "-c:a", "aac", "-b:a", "192k", str(d2_file)],
            timeout_s=120.0,
        )
        d2_before = _run_verify_render(d2_file, args.ffmpeg_dir, loudness=True, no_clip=True)
        d2_sha = compute_file_sha256(d2_file)
        d2_lufs_before = float((d2_before.get("loudness") or {}).get("input_i", -99.0))
        d2_uq = UnifiedQualityReport(
            str(d2_file), d2_sha, "wp05_av_copy", 1, {}, resolve_quality_profile("standard_review"),
            {"layer_4_audio_quality": "WARNING", "layer_8_human_approval": "PENDING_USER_REVIEW"},
            [QualityFinding(
                finding_code="AUDIO_PROFILE_LOUDNESS_DEVIATION", layer="layer_4_audio_quality", severity="warning",
                evidence_tier="instrumented_quantitative", status="WARNING", affected_artifact=d2_file.name,
                target={"kind": "audio_master"}, measurement_method="ffmpeg_loudnorm_itu_r_bs1770",
                observed_value=d2_lufs_before, threshold_or_profile={"target_lufs": -16.0, "tolerance_lu": 1.5},
                evidence_refs=(), confidence_limitations="Loudness != intelligibility.",
                suggested_action="Remaster audio (-c:v copy).", repair_eligibility="category_b",
                required_authorization="allow_category_b",
            )],
        )
        d2_plan = build_repair_plan(d2_uq)

        def _ver_audio(p: Path) -> tuple[int, list[str]]:
            vv = _run_verify_render(p, args.ffmpeg_dir, loudness=True, no_clip=True)
            lufs = float((vv.get("loudness") or {}).get("input_i", -99.0))
            errs = []
            if abs(lufs - (-16.0)) > 1.5:
                errs.append(f"LUFS_OFF_{lufs:.1f}")
            errs.extend([str(x)[:40] for x in vv.get("failures", [])])
            return len(errs), errs

        t0 = time.perf_counter()
        d2_res = BoundedRepairOrchestrator(max_iterations=2, allow_category_b=True).execute_repair(
            d2_plan, d2_file, out_dir, expected_artifact_sha256=d2_sha,
            handlers={"renormalize_audio_master": lambda s, d, p: _renorm_audio(ffmpeg, s, d, p)},
            verifier=_ver_audio,
        )
        d2_after = _run_verify_render(d2_file, args.ffmpeg_dir, loudness=True, no_clip=True)
        report["experiments"]["defect_2_quiet_audio"] = {
            "before_lufs": d2_lufs_before,
            "after_lufs": float((d2_after.get("loudness") or {}).get("input_i", -99.0)),
            "repair_result": d2_res,
            "elapsed_s": round(time.perf_counter() - t0, 3),
        }

        # Defect #3: Forced regression rollback verification (byte-exact SHA preservation)
        d3_file = work_dir / "wp05_rollback_check.mp4"
        shutil.copy2(d2_file, d3_file)
        d3_sha = compute_file_sha256(d3_file)
        d3_plan = build_repair_plan(UnifiedQualityReport(
            str(d3_file), d3_sha, "wp05_rb", 1, {}, resolve_quality_profile("standard_review"),
            {"layer_4_audio_quality": "WARNING"},
            [QualityFinding(
                finding_code="AUDIO_PROFILE_LOUDNESS_DEVIATION", layer="layer_4_audio_quality", severity="warning",
                evidence_tier="instrumented_quantitative", status="WARNING", affected_artifact=d3_file.name,
                target={"kind": "audio_master"}, measurement_method="test", observed_value=-20.0,
                threshold_or_profile={}, evidence_refs=(), confidence_limitations="Test.",
                suggested_action="Test.", repair_eligibility="category_b", required_authorization="allow_category_b",
            )],
        ))
        d3_rb = BoundedRepairOrchestrator(max_iterations=2, allow_category_b=True).execute_repair(
            d3_plan, d3_file, out_dir, expected_artifact_sha256=d3_sha,
            handlers={"renormalize_audio_master": lambda _s, dst, _p: dst.write_bytes(b"corrupt-regressed-candidate")},
            verifier=lambda p: (3, ["corrupt", "no_audio", "bad_container"]) if p.read_bytes() == b"corrupt-regressed-candidate" else (1, ["loud"]),
        )
        report["experiments"]["defect_3_rollback_safety"] = {
            "rolled_back_to_prior_valid": d3_rb["rolled_back_to_prior_valid"],
            "stop_reason": d3_rb["stop_reason"],
            "sha256_exact_restored": compute_file_sha256(d3_file) == d3_sha,
            "original_wp05_untouched": compute_file_sha256(wp05_src) == wp05_orig_sha,
        }

        # Portable privacy-audited quality evidence package
        ev_pkg = create_quality_evidence_package(d1_uq, out_dir / "evidence_package", out_dir, repair_plan=d1_plan, overwrite=True)
        report["experiments"]["evidence_package"] = {
            "privacy_clean": ev_pkg["manifest"]["privacy_audit"]["clean"],
            "finding_count": ev_pkg["manifest"]["privacy_audit"]["finding_count"],
            "files": list(ev_pkg["manifest"]["files"].keys()),
        }

    # 3. WP05 Gap 2D: Real Unicode Hindi (Devanagari) + Arabic + English burned-in caption render
    if _has_filter(ffmpeg, "subtitles"):
        srt_path = work_dir / "unicode_multilingual.srt"
        srt_path.write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nExact 30000/1001 · नमस्ते दुनिया — किफ़ायती वीडियो\n\n"
            "2\n00:00:02,000 --> 00:00:04,000\nExact 30000/1001 · مرحبا بالعالم — فيديو دقيق\n",
            encoding="utf-8",
        )
        u_mp4 = work_dir / "unicode_captions_render.mp4"
        esc_srt = _escape_sub_filter_path(srt_path)
        hi_png = stills_out / "unicode_hindi_devanagari.png"
        ar_png = stills_out / "unicode_arabic_rtl.png"
        # Render via libass with Nirmala UI (Windows Devanagari) & Arial (Arabic) force_style per plate
        r_hi = run_subprocess_safe([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#141820:s=1280x720:r=24:d=4",
            "-vf", f"subtitles='{esc_srt}':charenc=UTF-8:force_style='FontName=Nirmala UI,FontSize=28,PrimaryColour=&H00F4F1EA&,Alignment=2,MarginV=80'",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(u_mp4),
        ], timeout_s=60.0)
        r_ar_mp4 = work_dir / "unicode_arabic_render.mp4"
        r_ar = run_subprocess_safe([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#141820:s=1280x720:r=24:d=4",
            "-vf", f"subtitles='{esc_srt}':charenc=UTF-8:force_style='FontName=Arial,FontSize=28,PrimaryColour=&H00F4F1EA&,Alignment=2,MarginV=80'",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(r_ar_mp4),
        ], timeout_s=60.0)
        if r_hi.returncode == 0 and r_ar.returncode == 0:
            run_subprocess_safe([ffmpeg, "-y", "-v", "error", "-ss", "0.8", "-i", str(u_mp4), "-frames:v", "1", str(hi_png)], timeout_s=30.0)
            run_subprocess_safe([ffmpeg, "-y", "-v", "error", "-ss", "2.8", "-i", str(r_ar_mp4), "-frames:v", "1", str(ar_png)], timeout_s=30.0)
            report["experiments"]["unicode_burned_in_captions"] = {
                "status": "rendered_for_visual_inspection",
                "hindi_font_requested": "Nirmala UI",
                "arabic_font_requested": "Arial",
                "hindi_png_exists": hi_png.is_file(),
                "arabic_png_exists": ar_png.is_file(),
                "note": "Visual glyph shaping, Devanagari matra positioning, and Arabic RTL joining require direct PNG inspection — NOT assumed from UTF-8 round-trip.",
            }
        else:
            report["experiments"]["unicode_burned_in_captions"] = {
                "status": "FAILED",
                "stderr_hi": r_hi.stderr[:200],
                "stderr_ar": r_ar.stderr[:200],
            }
    else:
        report["experiments"]["unicode_burned_in_captions"] = {"status": "NOT_EXECUTED_NO_SUBTITLES_FILTER"}

    rep_path = out_dir / "wp06_experiment_report.json"
    rep_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
