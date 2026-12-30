#!/usr/bin/env python3
"""WP04 Controlled Benchmark on VERNIER:
  - n=3 trials across 4 modes under identical warm-bundle conditions:
      1. full_render (--full-render, 1 Remotion call, 720 frames)
      2. wp03_uncoalesced_selective (--no-coalesce, 3 Remotion calls, 255 dirty frames, 4 cached)
      3. wp04_coalesced_selective (default F-023 coalescing, 1 Remotion call [180-434], 255 dirty frames, 4 cached)
      4. wp04_audio_only_revision (0 Remotion calls, pure -c:v copy remux)
  - Windows Job Object process-tree peak memory telemetry
  - Native 1920x1080 per-frame SSIM & PSNR + worst-frame & transition-boundary PNG extraction
  - Decoded PCM audio SHA-256 parity
  - Section 8: Batch still rendering (1 Chromium session) vs per-frame CLI stills + still-vs-MP4 frame parity
  - Section 14 & 17: OTIO export + portable editorial delivery package (approval remains PENDING_USER_REVIEW)
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import time
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
sys.path.insert(0, str(SKILL_ROOT))
sys.path.insert(0, str(THIS_DIR))

from reproduce_via_runtime import _cli, _make_audio_masters  # noqa: E402
from video_skills.adapters import RemotionAdapter  # noqa: E402
from video_skills.media_utils import compare_audio_pcm_equivalence, decode_png_bytes_to_gray, find_media_bins  # noqa: E402
from video_skills.schema import CoordinateSpace, FilmProject, GlobalAudioTrack, SceneSpec  # noqa: E402
from video_skills.security import PermissionPolicy, atomic_write_bytes, run_subprocess_safe  # noqa: E402
from video_skills.state import ProjectStore  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _per_frame_ssim_psnr(ffmpeg: str, video_a: Path, video_b: Path, work_dir: Path) -> dict[str, Any]:
    """Compute native 1920x1080 per-frame SSIM and PSNR and return summary + worst frame index."""
    ssim_log = work_dir / "ssim_per_frame.log"
    psnr_log = work_dir / "psnr_per_frame.log"
    ssim_esc = ssim_log.resolve().as_posix().replace(":", "\\:")
    psnr_esc = psnr_log.resolve().as_posix().replace(":", "\\:")
    r = run_subprocess_safe(
        [
            ffmpeg, "-hide_banner", "-i", str(video_a), "-i", str(video_b),
            "-lavfi", f"[0:v][1:v]ssim=stats_file='{ssim_esc}';[0:v][1:v]psnr=stats_file='{psnr_esc}'",
            "-f", "null", "NUL" if os.name == "nt" else "/dev/null",
        ],
        timeout_s=180.0,
    )
    if r.returncode != 0:
        raise RuntimeError(f"SSIM/PSNR comparison failed: {r.stderr[-400:]}")

    ssim_vals: list[tuple[int, float]] = []
    for line in ssim_log.read_text(encoding="utf-8", errors="replace").splitlines():
        m_n = re.search(r"n:(\d+)", line)
        m_all = re.search(r"All:([0-9.]+)", line)
        if m_n and m_all:
            ssim_vals.append((int(m_n.group(1)) - 1, float(m_all.group(1))))  # 0-based frame index

    psnr_vals: list[tuple[int, float]] = []
    for line in psnr_log.read_text(encoding="utf-8", errors="replace").splitlines():
        m_n = re.search(r"n:(\d+)", line)
        m_avg = re.search(r"psnr_avg:([0-9.inf]+)", line)
        if m_n and m_avg:
            v_str = m_avg.group(1)
            psnr_vals.append((int(m_n.group(1)) - 1, 100.0 if v_str == "inf" else float(v_str)))

    worst_ssim_f, worst_ssim_v = min(ssim_vals, key=lambda x: x[1])
    worst_psnr_f, worst_psnr_v = min(psnr_vals, key=lambda x: x[1])
    return {
        "frames_compared": len(ssim_vals),
        "ssim_mean": round(statistics.mean(v for _, v in ssim_vals), 6),
        "ssim_min": round(worst_ssim_v, 6),
        "worst_ssim_frame": worst_ssim_f,
        "psnr_mean_db": round(statistics.mean(v for _, v in psnr_vals), 3),
        "psnr_min_db": round(worst_psnr_v, 3),
        "worst_psnr_frame": worst_psnr_f,
        "boundary_frames_ssim": {
            str(f): round(dict(ssim_vals)[f], 6)
            for f in (179, 180, 187, 194, 195, 419, 420, 427, 434, 435)
            if f in dict(ssim_vals)
        },
    }


def _extract_frame_png(ffmpeg: str, video: Path, frame_idx: int, out_png: Path) -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    r = run_subprocess_safe(
        [ffmpeg, "-y", "-v", "error", "-i", str(video), "-vf", f"select=eq(n\\,{frame_idx})", "-vframes", "1", str(out_png)],
        timeout_s=30.0,
    )
    if r.returncode != 0 or not out_png.is_file():
        raise RuntimeError(f"Failed to extract frame {frame_idx} from {video}: {r.stderr}")


def _compare_png_gray_mad(png_a: Path, png_b: Path) -> float:
    wa, ha, ga = decode_png_bytes_to_gray(png_a.read_bytes())
    wb, hb, gb = decode_png_bytes_to_gray(png_b.read_bytes())
    assert (wa, ha) == (wb, hb), f"Dimension mismatch {(wa, ha)} vs {(wb, hb)}"
    return round(sum(abs(a - b) for a, b in zip(ga, gb)) / max(1, len(ga)), 3)


def _summarize(trials: list[dict[str, Any]]) -> dict[str, Any]:
    walls = [t["wall_s"] for t in trials]
    mems = [t["peak_process_tree_mb"] for t in trials if t.get("peak_process_tree_mb") is not None]
    return {
        "n_trials": len(trials),
        "wall_s_values": [round(w, 3) for w in walls],
        "wall_s_median": round(statistics.median(walls), 3),
        "wall_s_min": round(min(walls), 3),
        "wall_s_max": round(max(walls), 3),
        "renderer_invocations": trials[0]["renderer_invocations"],
        "cache_hits": trials[0]["cache_hits"],
        "cache_misses": trials[0]["cache_misses"],
        "peak_process_tree_mb_max": round(max(mems), 2) if mems else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="WP04 3-trial VERNIER benchmark & still-parity verification")
    parser.add_argument("--remotion-node-modules", type=Path, required=True)
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "wp04-vernier-benchmark")
    parser.add_argument("--qa-stills-dir", type=Path, default=None)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    assert ffmpeg and ffprobe, "FFmpeg/FFprobe required"
    common = ["--workspace", str(REPO_ROOT), "--ffmpeg-dir", str(args.ffmpeg_dir), "--remotion-node-modules", str(args.remotion_node_modules)]
    proj_path = out_dir / "film.project.json"
    render_out = out_dir / "render_out"
    cache_dir = render_out / "cache"
    bundle_dir = render_out / "bundle"

    report: dict[str, Any] = {"benchmark": "WP04_VERNIER_3_TRIAL_COALESCING", "trials": args.trials}

    # Setup VERNIER Draft 1 project
    rc, _, _ = _cli(["init", "--project", str(proj_path), *common, "--project-id", "vernier_wp04_bench", "--title", "VERNIER WP04 Benchmark", "--width", "1920", "--height", "1080", "--fps", "30/1", "--driver", "music_led", "--renderer", "remotion", "--overwrite"], cwd=REPO_ROOT)
    assert rc == 0
    m_primary, m_alt = _make_audio_masters(out_dir, ffmpeg)
    for aid, ap, kind in [
        ("audio_primary", m_primary, "audio"),
        ("audio_alt", m_alt, "audio"),
        ("code_tokens", THIS_DIR / "src" / "tokens.ts", "code"),
    ]:
        rc, _, _ = _cli(["ingest", "--project", str(proj_path), *common, "--asset-id", aid, "--asset", str(ap), "--kind", kind, "--source-kind", "procedural" if kind == "audio" else "original", "--license", "MIT"], cwd=REPO_ROOT)
        assert rc == 0

    store = ProjectStore(proj_path, REPO_ROOT)
    proj = store.load()
    fps = FrameRate(30, 1)
    canvas = CoordinateSpace(1920, 1080, 0, "contain")
    common_code = ["examples/vertical-slice-vernier/src/tokens.ts", "examples/vertical-slice-vernier/src/VernierFilm.tsx"]
    def _configure(p: FilmProject) -> None:
        p.creative_direction = {"visual_system": "Swiss Watchmaker Optical Reticle"}
        p.extensions.update({
            "renderer": "remotion",
            "remotion_cwd": "examples/vertical-slice-vernier",
            "remotion_entry": "src/index.ts",
            "remotion_composition_id": "VernierFilm",
        })
        p.global_audio_tracks = [GlobalAudioTrack("track_score_master", "global_music", "audio_primary", 48000, drives_video_scenes=())]
        p.scenes = [
            SceneSpec("scene_01_drift", "Act I Drift", RationalTime.from_frames(195, fps), RationalTime.from_frames(15, fps), "optical_shutter_wipe", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene01Drift.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 1}),
            SceneSpec("scene_02_rational", "Act II Rational", RationalTime.from_frames(255, fps), RationalTime.from_frames(15, fps), "precision_curtain", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene02Rational.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 2, "variant": "draft_v1"}),
            SceneSpec("scene_03_selective", "Act III Selective", RationalTime.from_frames(180, fps), RationalTime.from_frames(15, fps), "optical_iris", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene03Selective.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 3}),
            SceneSpec("scene_04_lock", "Act IV Lock", RationalTime.from_frames(135, fps), RationalTime(Fraction(0)), "cut", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene04Lock.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 4}),
        ]
    proj = store.update(proj.revision, _configure, summary="Configure VERNIER Draft 1")

    # Cold Draft 1 render to populate atomic cache (7 segments) & build bundle once
    print("[1/6] Cold Draft 1 render (builds bundle + populates 7 atomic segment cache entries)...", flush=True)
    t_c0 = time.perf_counter()
    rc, cold_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
    assert rc == 0 and cold_d["ok"], cold_d
    report["cold_draft_1"] = {
        "wall_s": round(time.perf_counter() - t_c0, 3),
        "bundle_wall_s": cold_d["bundle_wall_s"],
        "renderer_invocations": cold_d["renderer_invocations"],
        "peak_process_tree_mb": cold_d["peak_process_tree_mb"],
    }
    draft_cache_snap = out_dir / "cache_draft_v1_snapshot"
    shutil.copytree(cache_dir, draft_cache_snap)

    # Apply targeted visual revision to scene_02_rational (draft_v1 -> revised_v2)
    proj = store.load()
    def _rev_s2(p: FilmProject) -> None:
        p.scenes = [
            SceneSpec(**{**s.__dict__, "scene_config": {**s.scene_config, "variant": "revised_v2"}}) if s.scene_id == "scene_02_rational" else s
            for s in p.scenes
        ]
    proj = store.update(proj.revision, _rev_s2, summary="Targeted revision scene_02_rational -> revised_v2")

    # Mode 1: WP04 Coalesced Selective (1 Remotion call [180-434], 4 clean segments cached) x n trials
    print(f"[2/6] Running {args.trials} trials: WP04 coalesced selective (F-023, 1 Remotion call)...", flush=True)
    coal_trials = []
    coal_master = out_dir / "master_wp04_coalesced.mp4"
    for i in range(args.trials):
        shutil.rmtree(cache_dir)
        shutil.copytree(draft_cache_snap, cache_dir)
        t0 = time.perf_counter()
        rc, r_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
        w = time.perf_counter() - t0
        assert rc == 0 and r_d["ok"] and r_d["renderer_invocations"] == 1 and r_d["coalesced_units"] == 1 and r_d["cache_hits"] == 4, r_d
        coal_trials.append({"trial": i + 1, "wall_s": round(w, 3), "renderer_invocations": r_d["renderer_invocations"], "cache_hits": r_d["cache_hits"], "cache_misses": r_d["cache_misses"], "peak_process_tree_mb": r_d["peak_process_tree_mb"]})
        if i == args.trials - 1:
            shutil.copy2(render_out / "master.mp4", coal_master)
            shutil.copy2(render_out / "qa_report.json", out_dir / "qa_wp04_coalesced.json")
    report["mode_wp04_coalesced_selective"] = _summarize(coal_trials)

    # Mode 2: WP03 Uncoalesced Selective (--no-coalesce, 3 Remotion calls, 4 clean segments cached) x n trials
    print(f"[3/6] Running {args.trials} trials: WP03 uncoalesced selective (--no-coalesce, 3 Remotion calls)...", flush=True)
    uncoal_trials = []
    for i in range(args.trials):
        shutil.rmtree(cache_dir)
        shutil.copytree(draft_cache_snap, cache_dir)
        t0 = time.perf_counter()
        rc, r_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16", "--no-coalesce"], cwd=REPO_ROOT)
        w = time.perf_counter() - t0
        assert rc == 0 and r_d["ok"] and r_d["renderer_invocations"] == 3 and r_d["coalesced_units"] == 0 and r_d["cache_hits"] == 4, r_d
        uncoal_trials.append({"trial": i + 1, "wall_s": round(w, 3), "renderer_invocations": r_d["renderer_invocations"], "cache_hits": r_d["cache_hits"], "cache_misses": r_d["cache_misses"], "peak_process_tree_mb": r_d["peak_process_tree_mb"]})
    report["mode_wp03_uncoalesced_selective"] = _summarize(uncoal_trials)

    # Mode 3: Clean Full Render (--full-render, 1 Remotion call, 720 frames) x n trials
    print(f"[4/6] Running {args.trials} trials: Clean full render (720 frames, warm bundle)...", flush=True)
    full_trials = []
    full_master = out_dir / "master_clean_full.mp4"
    for i in range(args.trials):
        full_cache = out_dir / f"cache_full_{i}"
        t0 = time.perf_counter()
        rc, r_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(full_cache), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16", "--full-render"], cwd=REPO_ROOT)
        w = time.perf_counter() - t0
        assert rc == 0 and r_d["ok"] and r_d["renderer_invocations"] == 1, r_d
        full_trials.append({"trial": i + 1, "wall_s": round(w, 3), "renderer_invocations": r_d["renderer_invocations"], "cache_hits": r_d["cache_hits"], "cache_misses": r_d["cache_misses"], "peak_process_tree_mb": r_d["peak_process_tree_mb"]})
        if i == args.trials - 1:
            shutil.copy2(render_out / "master.mp4", full_master)
    report["mode_clean_full_render"] = _summarize(full_trials)

    # Mode 4: Audio-only revision (decoupled global audio track -> 0 video re-renders) x n trials
    print(f"[5/6] Running {args.trials} trials: WP04 audio-only revision (0 video invocations)...", flush=True)
    # Warm the revised coalesced cache once
    shutil.rmtree(cache_dir)
    shutil.copytree(draft_cache_snap, cache_dir)
    rc, _, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
    assert rc == 0
    proj = store.load()
    def _rev_audio(p: FilmProject) -> None:
        p.global_audio_tracks = [GlobalAudioTrack("track_score_master", "global_music", "audio_alt", 48000, drives_video_scenes=())]
    proj = store.update(proj.revision, _rev_audio, summary="Audio-only revision to audio_alt")
    audio_trials = []
    for i in range(args.trials):
        t0 = time.perf_counter()
        rc, r_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
        w = time.perf_counter() - t0
        assert rc == 0 and r_d["ok"] and r_d["renderer_invocations"] == 0, r_d
        audio_trials.append({"trial": i + 1, "wall_s": round(w, 3), "renderer_invocations": r_d["renderer_invocations"], "cache_hits": r_d["cache_hits"], "cache_misses": r_d["cache_misses"], "peak_process_tree_mb": r_d["peak_process_tree_mb"]})
    report["mode_wp04_audio_only_revision"] = _summarize(audio_trials)

    # Restore primary audio project for equivalence, batch stills, and delivery package
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [GlobalAudioTrack("track_score_master", "global_music", "audio_primary", 48000, drives_video_scenes=())]), summary="Restore primary audio")

    # Equivalence + Worst-Frame & Boundary Extraction + Section 8 Batch Stills + Section 14/17 Export
    print("[6/6] Computing native 1920x1080 SSIM/PSNR, PCM parity, batch stills vs MP4 parity, and OTIO/delivery export...", flush=True)
    eq = _per_frame_ssim_psnr(ffmpeg, full_master, coal_master, out_dir)
    pcm_eq = compare_audio_pcm_equivalence(full_master, coal_master, ffmpeg=ffmpeg)
    report["output_equivalence"] = {"video_native_1080p": eq, "audio_pcm": pcm_eq}

    qa_dir = args.qa_stills_dir.resolve() if args.qa_stills_dir else (out_dir / "qa_stills")
    qa_dir.mkdir(parents=True, exist_ok=True)
    inspect_frames = sorted({eq["worst_ssim_frame"], 180, 187, 427, 435})
    extracted_paths: dict[str, dict[str, str]] = {}
    for f_idx in inspect_frames:
        p_full = qa_dir / f"full_f{f_idx:04d}.png"
        p_coal = qa_dir / f"coalesced_f{f_idx:04d}.png"
        _extract_frame_png(ffmpeg, full_master, f_idx, p_full)
        _extract_frame_png(ffmpeg, coal_master, f_idx, p_coal)
        extracted_paths[str(f_idx)] = {"full": str(p_full), "coalesced": str(p_coal)}
    report["extracted_inspection_frames"] = extracted_paths

    # Section 8: Batch still rendering (1 Chromium session) vs 6 separate CLI invocations + MP4 frame agreement
    adapter = RemotionAdapter(remotion_node_modules=args.remotion_node_modules, ffprobe=ffprobe, ffmpeg_dir=str(args.ffmpeg_dir))
    adapter.ensure_bundle(proj, REPO_ROOT, bundle_dir, policy=PermissionPolicy(), rebuild=False)
    sample_frames = [120, 187, 300, 427, 525, 675]
    batch_dir = out_dir / "batch_stills"
    batch_res = adapter.render_batch_stills(proj, sample_frames, batch_dir, workspace_root=REPO_ROOT, policy=PermissionPolicy())

    # Compare 6 individual CLI still calls timing
    cli_dir = out_dir / "cli_stills"
    cli_dir.mkdir(parents=True, exist_ok=True)
    t_cli0 = time.perf_counter()
    for f_idx in sample_frames:
        r_st = run_subprocess_safe(
            [
                "node", str(adapter.cli_js), "still", str(bundle_dir), "VernierFilm", str(cli_dir / f"cli_{f_idx:05d}.png"),
                f"--frame={f_idx}", "--props", json.dumps(adapter._build_input_props(proj)), "--quiet",
            ],
            cwd=THIS_DIR, env=adapter._build_env(), timeout_s=60.0,
        )
        assert r_st.returncode == 0, r_st.stderr
    cli_stills_wall_s = round(time.perf_counter() - t_cli0, 3)

    # Pixel agreement: batch still PNG vs corresponding frame decoded from master_wp04_coalesced.mp4
    still_vs_mp4_mad: dict[str, float] = {}
    for item in batch_res["outputs"]:
        f_idx = int(item["frame"])
        mp4_png = out_dir / f"mp4_f{f_idx:05d}.png"
        _extract_frame_png(ffmpeg, coal_master, f_idx, mp4_png)
        still_vs_mp4_mad[str(f_idx)] = _compare_png_gray_mad(Path(item["path"]), mp4_png)

    report["batch_still_benchmark"] = {
        "frames": sample_frames,
        "batch_mode": batch_res["mode"],
        "batch_browser_sessions": batch_res["browser_sessions"],
        "batch_wall_s": batch_res["wall_s"],
        "batch_peak_process_tree_mb": batch_res["telemetry"].get("peak_process_tree_mb"),
        "per_frame_cli_wall_s": cli_stills_wall_s,
        "speedup_vs_per_frame_cli": round(cli_stills_wall_s / max(0.01, batch_res["wall_s"]), 2),
        "batch_still_vs_encoded_mp4_gray_mad_0_255": still_vs_mp4_mad,
    }

    # Section 14 & 17: Export with OTIO + Delivery Package
    rc_e, exp_d, _ = _cli(
        [
            "export", "--project", str(proj_path), *common,
            "--input-video", str(coal_master),
            "--output-video", str(out_dir / "vernier_wp04_final.mp4"),
            "--otio-out", str(out_dir / "vernier_wp04.otio"),
            "--package-dir", str(out_dir / "delivery_package"),
            "--qa-report", str(out_dir / "qa_wp04_coalesced.json"),
            "--overwrite",
        ],
        cwd=REPO_ROOT,
    )
    assert rc_e == 0 and exp_d["ok"], exp_d
    report["export_and_delivery"] = {
        "otio_backend": exp_d["otio_interchange"]["backend"],
        "otio_unsupported_dropped_count": len(exp_d["otio_interchange"]["unsupported_dropped"]),
        "delivery_package_files": list(exp_d["delivery_package"]["manifest"]["files"].keys()),
        "human_approval_status": exp_d["delivery_package"]["manifest"]["human_approval_status"],
    }

    # Summary ratios
    med_full = report["mode_clean_full_render"]["wall_s_median"]
    med_wp03 = report["mode_wp03_uncoalesced_selective"]["wall_s_median"]
    med_wp04 = report["mode_wp04_coalesced_selective"]["wall_s_median"]
    med_aud = report["mode_wp04_audio_only_revision"]["wall_s_median"]
    report["speedup_summary"] = {
        "wp04_coalesced_vs_full_speedup": round(med_full / max(0.01, med_wp04), 2),
        "wp04_coalesced_vs_wp03_uncoalesced_speedup": round(med_wp03 / max(0.01, med_wp04), 2),
        "wp04_coalesced_seconds_saved_vs_wp03": round(med_wp03 - med_wp04, 3),
        "wp04_audio_only_vs_full_speedup": round(med_full / max(0.01, med_aud), 2),
    }

    rep_path = out_dir / "wp04_vernier_benchmark_report.json"
    atomic_write_bytes(rep_path, (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
