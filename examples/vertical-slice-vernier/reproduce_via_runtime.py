#!/usr/bin/env python3
"""WP03 Section 17 — Reproduce VERNIER End-to-End Through `python -m video_skills` Unified Runtime.

Demonstrates all 12 required stages through the unified CLI:
  1. doctor   2. init   3. ingest   4. validate   5. plan (determinism check)
  6. render (Draft 1)   7. qa   8. targeted visual revision + diff
  9. repeated selective vs clean-full render trials (n=2) + native 1920x1080 SSIM/PSNR + decoded PCM audio parity
 10. audio-only revision proving 100% video segment preservation (7/7 cache hits, remux-only)
 11. interrupted execution recovery (`resume`)
 12. final verified `export` (human approval remains PENDING_USER_REVIEW)
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
sys.path.insert(0, str(SKILL_ROOT))
sys.path.insert(0, str(THIS_DIR))

from synth_vernier_audio import synthesize_vernier_score  # noqa: E402
from video_skills.media_utils import (  # noqa: E402
    compare_audio_pcm_equivalence,
    compare_videos_native_ssim_psnr,
    find_media_bins,
)
from video_skills.schema import CoordinateSpace, FilmProject, GlobalAudioTrack, SceneSpec  # noqa: E402
from video_skills.security import atomic_write_bytes, run_subprocess_safe  # noqa: E402
from video_skills.state import ProjectStore, compute_file_sha256  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _cli(args_list: list[str], *, cwd: Path) -> tuple[int, dict[str, Any], str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SKILL_ROOT)
    r = subprocess.run(
        [sys.executable, "-m", "video_skills", *args_list],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
    )
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw_stdout": r.stdout, "raw_stderr": r.stderr}
    return r.returncode, data, r.stderr


def _make_audio_masters(out_dir: Path, ffmpeg: str) -> tuple[Path, Path]:
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    raw = audio_dir / "vernier_raw.wav"
    # Reuse existing raw wav from WP01.5 if present and exact size
    wp015_raw = REPO_ROOT / "out" / "vertical-slice-vernier" / "audio" / "vernier_score_raw.wav"
    if wp015_raw.is_file() and wp015_raw.stat().st_size == (44 + 1_152_000 * 4):
        shutil.copy2(wp015_raw, raw)
    elif not raw.is_file():
        synthesize_vernier_score(raw, seed=2026)

    def _master(dst: Path, target_i: str) -> Path:
        p1 = run_subprocess_safe(
            [ffmpeg, "-y", "-hide_banner", "-i", str(raw), "-af", f"loudnorm=I={target_i}:TP=-1.5:LRA=7:print_format=json", "-f", "null", "NUL" if os.name == "nt" else "/dev/null"],
            timeout_s=60,
        )
        txt = p1.stderr
        m = json.loads(txt[txt.rfind("{") : txt.rfind("}") + 1])
        filt = (
            f"loudnorm=I={target_i}:TP=-1.5:LRA=7:linear=true:"
            f"measured_I={m['input_i']}:measured_LRA={m['input_lra']}:"
            f"measured_TP={m['input_tp']}:measured_thresh={m['input_thresh']}:"
            f"offset={m['target_offset']},aresample=48000,atrim=start_sample=0:end_sample=1152000,asetpts=PTS-STARTPTS"
        )
        p2 = run_subprocess_safe(
            [ffmpeg, "-y", "-hide_banner", "-i", str(raw), "-af", filt, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(dst)],
            timeout_s=60,
        )
        if p2.returncode != 0:
            raise RuntimeError(f"Audio master failed: {p2.stderr}")
        return dst

    m_primary = _master(audio_dir / "vernier_master_primary.wav", "-15.5")
    m_alt = _master(audio_dir / "vernier_master_alt_audio_only.wav", "-16.5")
    return m_primary, m_alt


def main() -> int:
    parser = argparse.ArgumentParser(description="WP03 VERNIER reproduction via `python -m video_skills`")
    parser.add_argument("--remotion-node-modules", type=Path, required=True)
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "wp03-vernier-runtime")
    parser.add_argument("--trials", type=int, default=2)
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    ffmpeg, _ = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    assert ffmpeg, "FFmpeg required"
    common = ["--workspace", str(REPO_ROOT), "--ffmpeg-dir", str(args.ffmpeg_dir), "--remotion-node-modules", str(args.remotion_node_modules)]
    proj_path = out_dir / "film.project.json"
    render_out = out_dir / "render_out"
    cache_dir = render_out / "cache"
    bundle_dir = render_out / "bundle"

    report: dict[str, Any] = {"experiment": "WP03_VERNIER_UNIFIED_RUNTIME", "trials": args.trials}

    # 1. doctor
    rc, doc, _ = _cli(["doctor", *common], cwd=REPO_ROOT)
    assert rc == 0 and doc["ok"], doc
    report["step_01_doctor"] = {
        "ok": doc["ok"],
        "python": doc["python"]["version"],
        "ffmpeg_profile": doc["media"]["build_profile"],
        "remotion": doc["javascript"]["remotion"]["version"],
        "gpu_status": doc["media"]["gpu_acceleration"]["status"],
    }

    # 2. init
    rc, init_d, _ = _cli(
        ["init", "--project", str(proj_path), *common, "--project-id", "vernier_wp03_runtime", "--title", "VERNIER via Unified Runtime", "--width", "1920", "--height", "1080", "--fps", "30/1", "--driver", "music_led", "--renderer", "remotion", "--overwrite"],
        cwd=REPO_ROOT,
    )
    assert rc == 0, init_d
    report["step_02_init"] = init_d

    # 3. ingest assets (audio primary, audio alt, tokens code)
    m_primary, m_alt = _make_audio_masters(out_dir, ffmpeg)
    for aid, ap, kind in [
        ("audio_primary", m_primary, "audio"),
        ("audio_alt", m_alt, "audio"),
        ("code_tokens", THIS_DIR / "src" / "tokens.ts", "code"),
    ]:
        rc, ing_d, _ = _cli(["ingest", "--project", str(proj_path), *common, "--asset-id", aid, "--asset", str(ap), "--kind", kind, "--source-kind", "procedural" if kind == "audio" else "original", "--license", "MIT"], cwd=REPO_ROOT)
        assert rc == 0, ing_d

    # Populate 4 VERNIER scenes + decoupled GlobalAudioTrack (drives_video_scenes=())
    store = ProjectStore(proj_path, REPO_ROOT)
    proj = store.load()
    fps = FrameRate(30, 1)
    canvas = CoordinateSpace(1920, 1080, 0, "contain")
    common_code = [
        "examples/vertical-slice-vernier/src/tokens.ts",
        "examples/vertical-slice-vernier/src/VernierFilm.tsx",
    ]
    def _configure(p: FilmProject) -> None:
        p.creative_direction = {"visual_system": "Swiss Watchmaker Optical Reticle"}
        p.extensions.update({
            "renderer": "remotion",
            "remotion_cwd": "examples/vertical-slice-vernier",
            "remotion_entry": "src/index.ts",
            "remotion_composition_id": "VernierFilm",
        })
        p.global_audio_tracks = [
            GlobalAudioTrack(
                track_id="track_score_master",
                kind="global_music",
                asset_id="audio_primary",
                sample_rate=48000,
                drives_video_scenes=(),  # decoupled from video segments!
            )
        ]
        p.scenes = [
            SceneSpec("scene_01_drift", "Act I Drift", RationalTime.from_frames(195, fps), RationalTime.from_frames(15, fps), "optical_shutter_wipe", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene01Drift.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 1}),
            SceneSpec("scene_02_rational", "Act II Rational", RationalTime.from_frames(255, fps), RationalTime.from_frames(15, fps), "precision_curtain", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene02Rational.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 2, "variant": "draft_v1"}),
            SceneSpec("scene_03_selective", "Act III Selective", RationalTime.from_frames(180, fps), RationalTime.from_frames(15, fps), "optical_iris", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene03Selective.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 3}),
            SceneSpec("scene_04_lock", "Act IV Lock", RationalTime.from_frames(135, fps), RationalTime(Fraction(0)), "cut", asset_ids=("code_tokens",), code_paths=tuple(common_code + ["examples/vertical-slice-vernier/src/Scene04Lock.tsx"]), source_coordinates=canvas, output_coordinates=canvas, scene_config={"act": 4}),
        ]
    proj = store.update(proj.revision, _configure, summary="Configured VERNIER 4-scene timeline and decoupled GlobalAudioTrack")

    # 4. validate
    rc, val_d, _ = _cli(["validate", "--project", str(proj_path), *common], cwd=REPO_ROOT)
    assert rc == 0 and val_d["total_frames"] == 720, val_d
    report["step_04_validate"] = val_d

    # 5. plan (verify exact determinism across 2 runs)
    rc1, plan1, _ = _cli(["plan", "--project", str(proj_path), *common, "--cache-dir", str(cache_dir)], cwd=REPO_ROOT)
    rc2, plan2, _ = _cli(["plan", "--project", str(proj_path), *common, "--cache-dir", str(cache_dir)], cwd=REPO_ROOT)
    assert rc1 == 0 and rc2 == 0 and plan1["plan_hash"] == plan2["plan_hash"]
    report["step_05_plan"] = {
        "deterministic_hash_match": plan1["plan_hash"] == plan2["plan_hash"],
        "plan_hash": plan1["plan_hash"],
        "segment_count": plan1["segment_plan"]["segment_count"],
        "can_segment": plan1["segment_plan"]["can_segment"],
    }

    # 6 & 7. Draft 1 render (cold cache: 0 hits, 7 misses) + QA
    rc, draft_r, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
    assert rc == 0 and draft_r["ok"], draft_r
    draft_mp4 = out_dir / "draft_v1_saved.mp4"
    shutil.copy2(render_out / "master.mp4", draft_mp4)
    rc_q, draft_qa, _ = _cli(["qa", str(draft_mp4), *common, "--expected-width", "1920", "--expected-height", "1080", "--expected-fps", "30", "--expected-frames", "720", "--expected-duration", "24.0", "--expected-color-space", "bt709", "--measure-loudness", "--no-clipping", "--check-flashes", "--check-pacing"], cwd=REPO_ROOT)
    assert rc_q == 0 and draft_qa["ok"], draft_qa
    report["step_06_07_draft_and_qa"] = {
        "bundle_wall_s": draft_r["bundle_wall_s"],
        "elapsed_s": draft_r["execution"]["elapsed_s"],
        "cache_hits": draft_r["cache_hits"],
        "cache_misses": draft_r["cache_misses"],
        "qa_ok": draft_qa["ok"],
        "loudness_i": draft_qa["verify_render"]["loudness"]["input_i"],
    }

    # Save Draft 1 project snapshot for `diff`
    draft_proj_snap = out_dir / "film.project.draft_v1.json"
    shutil.copy2(proj_path, draft_proj_snap)

    # 8. Targeted Visual Revision (scene_02_rational: draft_v1 -> revised_v2) + `diff`
    proj = store.load()
    def _rev_s2(p: FilmProject) -> None:
        new_sc = []
        for s in p.scenes:
            if s.scene_id == "scene_02_rational":
                cfg = dict(s.scene_config)
                cfg["variant"] = "revised_v2"
                new_sc.append(SceneSpec(**{**s.__dict__, "scene_config": cfg}))
            else:
                new_sc.append(s)
        p.scenes = new_sc
    proj = store.update(proj.revision, _rev_s2, summary="Targeted visual revision of scene_02_rational to revised_v2")
    rc_d, vis_diff, _ = _cli(["diff", "--project", str(proj_path), "--against", str(draft_proj_snap), *common, "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir)], cwd=REPO_ROOT)
    assert rc_d == 0 and vis_diff["affected_scenes"] == ["scene_02_rational"], vis_diff
    report["step_08_visual_diff"] = {
        "affected_scenes": vis_diff["affected_scenes"],
        "unaffected_scenes": vis_diff["unaffected_scenes"],
        "reusable_segments": vis_diff["reusable_artifacts"],
        "required_rerenders": vis_diff["required_rerenders"],
        "frame_work_estimate": vis_diff["frame_work_estimate"],
    }

    # Snapshot clean Draft-1 cache so each repeated selective trial starts from identical warm Draft-1 cache!
    draft_cache_backup = out_dir / "cache_draft_v1_snapshot"
    shutil.copytree(cache_dir, draft_cache_backup)

    # 9. Repeated Trials (n=args.trials): Selective Revision vs Clean Full Render
    selective_trials: list[dict[str, Any]] = []
    full_trials: list[dict[str, Any]] = []
    sel_master_saved = out_dir / "final_selective_revised.mp4"
    full_master_saved = out_dir / "final_clean_full_revised.mp4"

    for t_idx in range(1, args.trials + 1):
        # Reset cache to Draft-1 snapshot so selective trial genuinely re-renders the 3 dirty segments (255f) & hits 4 cached segments (465f)
        shutil.rmtree(cache_dir)
        shutil.copytree(draft_cache_backup, cache_dir)
        t0 = time.perf_counter()
        rc_s, sel_r, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
        wall_s = time.perf_counter() - t0
        assert rc_s == 0 and sel_r["ok"] and sel_r["cache_hits"] == 4 and sel_r["cache_misses"] == 3, sel_r
        if t_idx == args.trials:
            shutil.copy2(render_out / "master.mp4", sel_master_saved)
        selective_trials.append({
            "trial": t_idx,
            "cli_wall_s": round(wall_s, 3),
            "engine_elapsed_s": sel_r["execution"]["elapsed_s"],
            "cache_hits": sel_r["cache_hits"],
            "cache_misses": sel_r["cache_misses"],
            "python_heap_peak_mb": sel_r["execution"]["python_heap_peak_mb"],
            "process_peak_working_set_mb": sel_r["execution"]["process_memory_mb"]["peak_working_set_mb"],
        })

        # Clean full render trial (--full-render, separate empty cache dir so 0 hits, full 720f pass)
        full_out = out_dir / f"full_trial_{t_idx}"
        t0 = time.perf_counter()
        rc_f, full_r, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(full_out), "--cache-dir", str(full_out / "cache"), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16", "--full-render"], cwd=REPO_ROOT)
        wall_f = time.perf_counter() - t0
        assert rc_f == 0 and full_r["ok"] and full_r["cache_hits"] == 0 and full_r["cache_misses"] == 1, full_r
        if t_idx == args.trials:
            shutil.copy2(full_out / "master.mp4", full_master_saved)
        full_trials.append({
            "trial": t_idx,
            "cli_wall_s": round(wall_f, 3),
            "engine_elapsed_s": full_r["execution"]["elapsed_s"],
            "cache_hits": full_r["cache_hits"],
            "cache_misses": full_r["cache_misses"],
            "python_heap_peak_mb": full_r["execution"]["python_heap_peak_mb"],
            "process_peak_working_set_mb": full_r["execution"]["process_memory_mb"]["peak_working_set_mb"],
        })

    # Native 1920x1080 SSIM/PSNR + exact decoded PCM audio equivalence
    native_vis = compare_videos_native_ssim_psnr(sel_master_saved, full_master_saved, ffmpeg=ffmpeg)
    audio_eq = compare_audio_pcm_equivalence(sel_master_saved, full_master_saved, ffmpeg=ffmpeg)
    sel_mean = sum(x["engine_elapsed_s"] for x in selective_trials) / len(selective_trials)
    full_mean = sum(x["engine_elapsed_s"] for x in full_trials) / len(full_trials)
    report["step_09_repeated_benchmark"] = {
        "selective_trials": selective_trials,
        "clean_full_trials": full_trials,
        "selective_mean_engine_s": round(sel_mean, 3),
        "clean_full_mean_engine_s": round(full_mean, 3),
        "mean_speedup_ratio": round(full_mean / sel_mean, 3) if sel_mean > 0 else None,
        "native_1920x1080_ssim_psnr": native_vis,
        "decoded_pcm_audio_equivalence": audio_eq,
    }

    # 10. Audio-Only Revision (audio_primary -> audio_alt): MUST preserve 7/7 video segments!
    rev_proj_snap = out_dir / "film.project.revised_v2.json"
    shutil.copy2(proj_path, rev_proj_snap)
    proj = store.load()
    def _rev_audio_only(p: FilmProject) -> None:
        p.global_audio_tracks = [
            GlobalAudioTrack("track_score_master", "global_music", "audio_alt", sample_rate=48000, drives_video_scenes=())
        ]
    proj = store.update(proj.revision, _rev_audio_only, summary="Audio-only remaster (-16.5 LUFS alt master)")
    rc_ad, aud_diff, _ = _cli(["diff", "--project", str(proj_path), "--against", str(rev_proj_snap), *common, "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir)], cwd=REPO_ROOT)
    assert rc_ad == 0 and aud_diff["audio_only_revision"] is True and aud_diff["required_rerenders"] == [], aud_diff

    t0 = time.perf_counter()
    rc_ar, aud_r, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
    aud_wall = time.perf_counter() - t0
    assert rc_ar == 0 and aud_r["ok"] and aud_r["cache_hits"] == 7 and aud_r["cache_misses"] == 0, aud_r
    audio_rev_sha = aud_r["master_sha256"]
    report["step_10_audio_only_revision"] = {
        "diff_audio_only_revision": aud_diff["audio_only_revision"],
        "diff_required_rerenders": aud_diff["required_rerenders"],
        "video_segment_cache_hits": aud_r["cache_hits"],
        "video_segment_cache_misses": aud_r["cache_misses"],
        "remux_only_engine_s": aud_r["execution"]["elapsed_s"],
        "remux_only_cli_wall_s": round(aud_wall, 3),
        "master_sha256": audio_rev_sha,
    }

    # 11. Interrupted Execution Recovery (`resume`)
    # Ensure backup has latest valid revision before injecting crash
    shutil.copy2(proj_path, proj_path.with_suffix(".json.bak"))
    proj_path.write_text('{"schema_version": "2.0", "truncated_crash', encoding="utf-8")
    (render_out / "seg_crashed.part.mp4").write_bytes(b"PARTIAL_CRASH_BYTES")
    rj = json.loads((render_out / "run.state.json").read_text(encoding="utf-8"))
    rj["status"] = "running"
    rj["tasks"][0]["state"] = "running"
    atomic_write_bytes(render_out / "run.state.json", json.dumps(rj, indent=2).encode("utf-8"))

    rc_res, res_d, _ = _cli(["resume", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--bundle-dir", str(bundle_dir), "--concurrency", "2", "--crf", "16"], cwd=REPO_ROOT)
    assert rc_res == 0 and res_d["ok"] and res_d["cache_hits"] == 7 and res_d["cache_misses"] == 0, res_d
    report["step_11_interrupted_recovery"] = {
        "recovered": res_d["recovery"]["run_recovered"],
        "project_restored": res_d["recovery"]["project_recovery"]["status"],
        "cleaned_partials": res_d["recovery"]["cleaned_partials"],
        "resumed_cache_hits": res_d["cache_hits"],
        "resumed_cache_misses": res_d["cache_misses"],
        "resumed_sha256_matches_pre_crash": res_d["master_sha256"] == audio_rev_sha,
    }

    # 12. Final Verified Export
    final_export_mp4 = out_dir / "VERNIER_wp03_final_export.mp4"
    rc_ex, exp_d, _ = _cli(["export", "--project", str(proj_path), *common, "--input-video", str(render_out / "master.mp4"), "--output-video", str(final_export_mp4)], cwd=REPO_ROOT)
    assert rc_ex == 0 and exp_d["ok"], exp_d
    report["step_12_export"] = exp_d

    atomic_write_bytes(out_dir / "wp03_vernier_runtime_report.json", (json.dumps(report, indent=2) + "\n").encode("utf-8"))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
