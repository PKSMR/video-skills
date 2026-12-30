#!/usr/bin/env python3
"""WP05 Section 20 — Real 20.02s Audiovisual Production Fixture (`30000/1001` fps).

Exercises:
  - Mixed sample rates: 44.1 kHz mono narration + 48 kHz stereo music + procedural SFX -> 48 kHz stereo master
  - Intentional silence break (1.2s) + dialogue/music overlap with configurable sidechaincompress ducking
  - Fade transitions + SRT/WebVTT/JSON captions + Unicode multilingual caption readability verification
  - Controlled revisions:
      A. Replace narration (0 video re-renders!)
      B. Change music (0 video re-renders!)
      C. Correct one caption (independent export without video re-render!)
      D. Change one SFX (0 video re-renders!)
      E. Modify audio-reactive visual track driving Scene 2 ONLY (Scene 2 invalidates; Scenes 1 & 3 stay cache hits!)
  - Exports final MP4, separate stems, captions, QA report with structured findings, and privacy-audited delivery package.
  - Also benchmarks audio/caption resource usage (short/long WAV, mono/stereo, Python heap vs OS working set).
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import time
import tracemalloc
from typing import Any
import wave

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
sys.path.insert(0, str(SKILL_ROOT))

from video_skills.audio_profiles import analyze_stem_overlap_and_masking  # noqa: E402
from video_skills.captions import export_cues, lint_caption_cues, load_cues_from_file  # noqa: E402
from video_skills.media_utils import find_media_bins, get_current_process_working_set_mb  # noqa: E402
from video_skills.schema import CoordinateSpace, FilmProject, GlobalAudioTrack, SceneSpec  # noqa: E402
from video_skills.security import atomic_write_bytes, run_subprocess_safe  # noqa: E402
from video_skills.state import ProjectStore  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _cli(args_list: list[str], *, cwd: Path) -> tuple[int, dict[str, Any], str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SKILL_ROOT)
    r = subprocess.run(
        [sys.executable, "-m", "video_skills", *args_list],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=300,
    )
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw_stdout": r.stdout, "raw_stderr": r.stderr}
    return r.returncode, data, r.stderr


def _write_synth_speech(path: Path, dur_s: float, sr: int, base_hz: float, active_ranges: list[tuple[float, float]]) -> None:
    """Synthetic speech-cadence harmonic envelope (original rights-free audio; NOT real human speech)."""
    n = int(round(dur_s * sr))
    buf = bytearray()
    for i in range(n):
        t = i / sr
        active = any(a <= t <= b for a, b in active_ranges)
        if not active:
            buf.extend(struct.pack("<h", 0))
            continue
        syl = 0.55 + 0.45 * math.sin(2.0 * math.pi * 4.2 * t)
        env = min(1.0, max(0.0, syl))
        sig = (0.55 * math.sin(2 * math.pi * base_hz * t) + 0.28 * math.sin(2 * math.pi * (base_hz * 2.0) * t) + 0.14 * math.sin(2 * math.pi * (base_hz * 3.0) * t)) * env * 0.34
        buf.extend(struct.pack("<h", max(-32767, min(32767, int(round(sig * 32767))))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _write_synth_music(path: Path, dur_s: float, sr: int, root_hz: float, silence_gap: tuple[float, float]) -> None:
    """Original ambient stereo chord pad with intentional quiet break."""
    n = int(round(dur_s * sr))
    buf = bytearray()
    for i in range(n):
        t = i / sr
        fi = min(1.0, t / 0.5)
        fo = min(1.0, max(0.0, (dur_s - t) / 1.2))
        gap_env = 0.04 if (silence_gap[0] <= t <= silence_gap[1]) else 1.0
        l_sig = (0.45 * math.sin(2 * math.pi * root_hz * t) + 0.3 * math.sin(2 * math.pi * (root_hz * 1.25) * t)) * fi * fo * gap_env * 0.28
        r_sig = (0.45 * math.sin(2 * math.pi * (root_hz * 1.003) * t) + 0.3 * math.sin(2 * math.pi * (root_hz * 1.5) * t)) * fi * fo * gap_env * 0.28
        buf.extend(struct.pack("<hh", max(-32767, min(32767, int(l_sig * 32767))), max(-32767, min(32767, int(r_sig * 32767)))))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _make_video_plate(ffmpeg: str, dst: Path, color: str, frames: int, fps: str = "30000/1001") -> None:
    r = run_subprocess_safe([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=1280x720:r={fps}",
        "-frames:v", str(frames), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(dst),
    ], timeout_s=60.0)
    assert r.returncode == 0, r.stderr


def main() -> int:
    parser = argparse.ArgumentParser(description="WP05 20.02s Audiovisual Fixture & Selective Revision Suite")
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "wp05-av-fixture")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    media_dir = out_dir / "media"
    stems_dir = out_dir / "stems"
    caps_dir = out_dir / "captions"
    media_dir.mkdir(parents=True)
    stems_dir.mkdir(parents=True)
    caps_dir.mkdir(parents=True)

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    assert ffmpeg and ffprobe, "FFmpeg/FFprobe required"

    # 1. Generate 3 video plates (600 total frames @ 30000/1001 = 20.020 s)
    _make_video_plate(ffmpeg, media_dir / "s1_intro.mp4", "#0F172A", 210)
    _make_video_plate(ffmpeg, media_dir / "s2_demo.mp4", "#1E293B", 225)
    _make_video_plate(ffmpeg, media_dir / "s3_close.mp4", "#14532D", 195)

    # 2. Generate original rights-free audio stems (mixed 44.1 kHz mono + 48 kHz stereo + procedural SFX)
    nar_v1 = stems_dir / "narration_v1_44k1_mono.wav"
    nar_v2 = stems_dir / "narration_v2_44k1_mono.wav"
    _write_synth_speech(nar_v1, 20.02, 44100, 185.0, [(0.8, 5.2), (6.5, 11.8), (13.4, 17.6)])
    _write_synth_speech(nar_v2, 20.02, 44100, 210.0, [(0.8, 5.4), (6.6, 11.9), (13.4, 17.6)])

    bgm_v1 = stems_dir / "music_v1_48k_stereo.wav"
    bgm_v2 = stems_dir / "music_v2_48k_stereo.wav"
    # Intentional near-silence break [11.95, 13.20] (1.25s breath before Act III)
    _write_synth_music(bgm_v1, 20.02, 48000, 110.0, (11.95, 13.20))
    _write_synth_music(bgm_v2, 20.02, 48000, 130.81, (11.95, 13.20))

    # Procedural SFX pack
    sfx_dir_v1 = stems_dir / "sfx_v1"
    sfx_dir_v2 = stems_dir / "sfx_v2"
    r_s1 = run_subprocess_safe([
        sys.executable, str(SKILL_ROOT / "scripts" / "generate_procedural_assets.py"),
        "--grain-out", str(media_dir / "grain_neutral.png"), "--grain-size", "128", "--neutral", "--seed", "11",
        "--sfx-dir", str(sfx_dir_v1), "--sample-rate", "48000",
    ], timeout_s=30.0)
    assert r_s1.returncode == 0, r_s1.stderr
    r_s2 = run_subprocess_safe([
        sys.executable, str(SKILL_ROOT / "scripts" / "generate_procedural_assets.py"),
        "--grain-out", str(media_dir / "grain_neutral_v2.png"), "--grain-size", "128", "--neutral", "--seed", "99",
        "--sfx-dir", str(sfx_dir_v2), "--sample-rate", "48000",
    ], timeout_s=30.0)
    assert r_s2.returncode == 0, r_s2.stderr

    # 3. Stem overlap & masking analysis
    mask_report = analyze_stem_overlap_and_masking(nar_v1, bgm_v1, ffmpeg=ffmpeg, min_safe_dmr_db=8.0)

    # 4. Captions (English + Hindi bilingual sample cue)
    cues_v1 = [
        {"cue_id": "c1", "start_s": 0.8, "end_s": 5.2, "text": "Precision timing keeps every frame locked.", "speaker": "Narrator", "alignment_source": "user_transcript"},
        {"cue_id": "c2", "start_s": 6.5, "end_s": 11.8, "text": "Audio-only edits never rebuild clean video.\nहिंदी में भी सटीक सबटाइटल।", "speaker": "Narrator", "alignment_source": "user_transcript"},
        {"cue_id": "c3", "start_s": 13.4, "end_s": 17.6, "text": "Verified provenance ships with every master.", "speaker": "Narrator", "alignment_source": "user_transcript"},
    ]
    cap_json_v1 = caps_dir / "captions_v1.json"
    export_cues(cues_v1, srt_path=caps_dir / "captions_v1.srt", vtt_path=caps_dir / "captions_v1.vtt", json_path=cap_json_v1, overwrite=True)

    # 5. Initialize FilmProject via unified CLI
    common = ["--workspace", str(REPO_ROOT), "--ffmpeg-dir", str(args.ffmpeg_dir)]
    proj_path = out_dir / "film.project.json"
    render_out = out_dir / "render_out"
    cache_dir = render_out / "cache"

    rc, _, _ = _cli([
        "init", "--project", str(proj_path), *common,
        "--project-id", "wp05_av_fixture", "--title", "WP05 Audiovisual Production Fixture",
        "--width", "1280", "--height", "720", "--fps", "30000/1001", "--renderer", "ffmpeg_assembly", "--overwrite",
    ], cwd=REPO_ROOT)
    assert rc == 0

    for aid, ap, kind, skind, lic in [
        ("v_s1", media_dir / "s1_intro.mp4", "video", "procedural", "MIT"),
        ("v_s2", media_dir / "s2_demo.mp4", "video", "procedural", "MIT"),
        ("v_s3", media_dir / "s3_close.mp4", "video", "procedural", "MIT"),
        ("nar_v1", nar_v1, "audio", "procedural", "CC0-1.0"),
        ("nar_v2", nar_v2, "audio", "procedural", "CC0-1.0"),
        ("bgm_v1", bgm_v1, "audio", "procedural", "CC0-1.0"),
        ("bgm_v2", bgm_v2, "audio", "procedural", "CC0-1.0"),
        ("sfx_v1", sfx_dir_v1 / "brand-impact.wav", "audio", "procedural", "CC0-1.0"),
        ("sfx_v2", sfx_dir_v2 / "ui-confirm.wav", "audio", "procedural", "CC0-1.0"),
        ("cap_v1", cap_json_v1, "caption", "original", "MIT"),
    ]:
        rc, ing, _ = _cli([
            "ingest", "--project", str(proj_path), *common,
            "--asset-id", aid, "--asset", str(ap), "--kind", kind, "--source-kind", skind,
            "--license", lic, "--creator", "VideoSkills Synth Fixture", "--redistribution-status", "cleared",
        ], cwd=REPO_ROOT)
        assert rc == 0, ing

    store = ProjectStore(proj_path, REPO_ROOT)
    proj = store.load()
    fps = FrameRate(30000, 1001)
    canvas = CoordinateSpace(1280, 720, 0, "contain")

    def _setup(p: FilmProject) -> None:
        p.extensions["audio_profile"] = "dialogue_explainer"
        p.global_audio_tracks = [
            GlobalAudioTrack("tr_narration", "continuous_narration", "nar_v1", 48000, bus="dialogue", fade_in_s=0.05, fade_out_s=0.1),
            GlobalAudioTrack(
                "tr_music", "global_music", "bgm_v1", 48000, bus="music", fade_in_s=0.4, fade_out_s=1.0,
                ducking_config={"sidechain_track_id": "tr_narration", "threshold": 0.04, "ratio": 5.0, "attack_ms": 20, "release_ms": 350},
            ),
            # SFX placed at Act III reveal (13.35s) — drives_video_scenes=("s2_demo",) for Rev E audio-reactive test!
            GlobalAudioTrack("tr_sfx", "sfx", "sfx_v1", 48000, start_time=RationalTime(Fraction(1335, 100)), bus="sfx", gain_db=-4.0, drives_video_scenes=()),
        ]
        # 210 + 225 - 15 + 195 - 15 = 600 frames @ 30000/1001 = 20.020s
        p.scenes = [
            SceneSpec("s1_intro", "Act I Intro", RationalTime.from_frames(210, fps), RationalTime.from_frames(15, fps), "dissolve", asset_ids=("v_s1",), source_coordinates=canvas, output_coordinates=canvas),
            SceneSpec("s2_demo", "Act II Demo", RationalTime.from_frames(225, fps), RationalTime.from_frames(15, fps), "dissolve", asset_ids=("v_s2",), source_coordinates=canvas, output_coordinates=canvas),
            SceneSpec("s3_close", "Act III Close", RationalTime.from_frames(195, fps), RationalTime(Fraction(0)), "cut", asset_ids=("v_s3",), source_coordinates=canvas, output_coordinates=canvas),
        ]
    proj = store.update(proj.revision, _setup, summary="Configure 600-frame 30000/1001 WP05 AV fixture")

    # Initial Render (Draft 1)
    rc, d1, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--audio-profile", "dialogue_explainer"], cwd=REPO_ROOT)
    assert rc == 0 and d1["ok"], d1
    rev_results: dict[str, Any] = {
        "draft_1": {"hits": d1["cache_hits"], "misses": d1["cache_misses"], "video_invocations": d1["renderer_invocations"], "audio_norm_mode": d1["audio_mix"]["normalization_mode"]},
    }

    # Revision A: Replace narration (0 video re-renders!)
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [
        GlobalAudioTrack("tr_narration", "continuous_narration", "nar_v2", 48000, bus="dialogue", fade_in_s=0.05, fade_out_s=0.1) if t.track_id == "tr_narration" else t
        for t in p.global_audio_tracks
    ]), summary="Rev A: replace narration")
    rc, ra, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--audio-profile", "dialogue_explainer"], cwd=REPO_ROOT)
    assert rc == 0 and ra["renderer_invocations"] == 0 and ra["cache_hits"] == 5, ra
    rev_results["rev_A_replace_narration"] = {"hits": ra["cache_hits"], "video_invocations": ra["renderer_invocations"], "audio_only": True}

    # Revision B: Change music (0 video re-renders!)
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [
        GlobalAudioTrack("tr_music", "global_music", "bgm_v2", 48000, bus="music", fade_in_s=0.4, fade_out_s=1.0, ducking_config=t.ducking_config) if t.track_id == "tr_music" else t
        for t in p.global_audio_tracks
    ]), summary="Rev B: change music")
    rc, rb, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--audio-profile", "dialogue_explainer"], cwd=REPO_ROOT)
    assert rc == 0 and rb["renderer_invocations"] == 0 and rb["cache_hits"] == 5, rb
    rev_results["rev_B_change_music"] = {"hits": rb["cache_hits"], "video_invocations": rb["renderer_invocations"], "audio_only": True}

    # Revision C: Correct one caption independently via `export --captions-in` (no video re-render!)
    cues_v2 = list(cues_v1)
    cues_v2[0] = {**cues_v2[0], "text": "Exact rational timing keeps every frame locked."}
    cap_json_v2 = caps_dir / "captions_v2.json"
    export_cues(cues_v2, json_path=cap_json_v2, overwrite=True)
    rc_c, exp_c, _ = _cli([
        "export", "--project", str(proj_path), *common,
        "--captions-in", str(cap_json_v2),
        "--export-srt", str(caps_dir / "captions_v2.srt"),
        "--export-vtt", str(caps_dir / "captions_v2.vtt"),
        "--overwrite",
    ], cwd=REPO_ROOT)
    assert rc_c == 0 and exp_c["mode"] == "captions_only", exp_c
    rev_results["rev_C_caption_only_export"] = {"mode": exp_c["mode"], "video_invocations": 0, "written": list(exp_c["captions"]["written"].keys())}

    # Revision D: Change SFX (0 video re-renders!)
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [
        GlobalAudioTrack("tr_sfx", "sfx", "sfx_v2", 48000, start_time=t.start_time, bus="sfx", gain_db=-4.0, drives_video_scenes=()) if t.track_id == "tr_sfx" else t
        for t in p.global_audio_tracks
    ]), summary="Rev D: change SFX")
    rc, rd, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--audio-profile", "dialogue_explainer"], cwd=REPO_ROOT)
    assert rc == 0 and rd["renderer_invocations"] == 0 and rd["cache_hits"] == 5, rd
    rev_results["rev_D_change_sfx"] = {"hits": rd["cache_hits"], "video_invocations": rd["renderer_invocations"], "audio_only": True}

    # Revision E: Mark tr_sfx audio-reactive on s2_demo -> ONLY s2_demo (+ its 2 boundary transitions = 3 segs) invalidate; s1_intro & s3_close stay cached (2 hits)!
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [
        GlobalAudioTrack("tr_sfx", "sfx", "sfx_v2", 48000, start_time=t.start_time, bus="sfx", gain_db=-4.0, drives_video_scenes=("s2_demo",)) if t.track_id == "tr_sfx" else t
        for t in p.global_audio_tracks
    ]), summary="Rev E: enable audio-reactive link on s2_demo")
    rc, re_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--audio-profile", "dialogue_explainer"], cwd=REPO_ROOT)
    assert rc == 0 and re_d["cache_hits"] == 2 and re_d["cache_misses"] == 3, re_d
    rev_results["rev_E_audio_reactive_s2"] = {"hits": re_d["cache_hits"], "misses": re_d["cache_misses"], "video_invocations": re_d["renderer_invocations"]}

    # 6. QA with audio profile + caption readability linting (WP06-ready structured findings)
    rc_q, qa_d, _ = _cli([
        "qa", str(render_out / "master.mp4"), *common,
        "--expected-width", "1280", "--expected-height", "720",
        "--expected-fps", str(30000 / 1001), "--expected-frames", "600",
        "--expected-color-space", "bt709",
        "--measure-loudness", "--no-clipping",
        "--audio-profile", "dialogue_explainer",
        "--captions", str(caps_dir / "captions_v2.vtt"),
        "--caption-profile", "netflix_adult_en",
    ], cwd=REPO_ROOT)
    qa_report_path = out_dir / "wp05_qa_report.json"
    atomic_write_bytes(qa_report_path, (json.dumps(qa_d, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    # 7. Export final MP4 + OTIO + privacy-audited portable delivery package
    rc_e, exp_d, _ = _cli([
        "export", "--project", str(proj_path), *common,
        "--input-video", str(render_out / "master.mp4"),
        "--output-video", str(out_dir / "wp05_av_final_master.mp4"),
        "--otio-out", str(out_dir / "wp05_av_timeline.otio"),
        "--package-dir", str(out_dir / "delivery_package"),
        "--qa-report", str(qa_report_path),
        "--overwrite",
    ], cwd=REPO_ROOT)
    assert rc_e == 0 and exp_d["ok"], exp_d

    # 8. Section 22: Reproducible audio/caption performance & memory benchmark (mono/stereo, short/long, 44.1/48 kHz)
    bench_dir = out_dir / "perf_bench"
    bench_dir.mkdir(parents=True)
    perf_rows = []
    for label, dur_s, sr, ch in [
        ("short_2s_48k_mono", 2.0, 48000, 1),
        ("long_60s_48k_stereo", 60.0, 48000, 2),
        ("long_30s_44k1_stereo", 30.0, 44100, 2),
    ]:
        src_d = bench_dir / f"in_{label}"
        dst_d = bench_dir / f"out_{label}"
        src_d.mkdir()
        p_wav = src_d / "t.wav"
        _write_synth_music(p_wav, dur_s, sr, 220.0, (99.0, 100.0))
        tracemalloc.start()
        t0 = time.perf_counter()
        rb_p = run_subprocess_safe([
            sys.executable, str(SKILL_ROOT / "scripts" / "normalize_vo.py"),
            str(src_d), str(dst_d), "--profile", "dialogue_explainer", "--channels", "keep",
            "--sample-rate", str(sr), "--ffmpeg-dir", str(args.ffmpeg_dir),
        ], timeout_s=120.0)
        wall = round(time.perf_counter() - t0, 3)
        _, peak_py = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert rb_p.returncode == 0, rb_p.stderr
        perf_rows.append({
            "case": label, "wall_s": wall, "python_parent_heap_peak_mb": round(peak_py / (1024 * 1024), 3),
            "parent_os_mem_mb": get_current_process_working_set_mb(),
        })

    # Caption linter benchmark: 500-cue multilingual track
    big_cues = [
        {"cue_id": f"c_{i:04d}", "start_s": i * 2.0, "end_s": i * 2.0 + 1.8, "text": "Precision timing हिंदी العربية 日本語"}
        for i in range(500)
    ]
    tracemalloc.start()
    t0 = time.perf_counter()
    lint_big = lint_caption_cues(big_cues)
    cap_wall = round(time.perf_counter() - t0, 3)
    _, cap_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report = {
        "fixture": "WP05_AUDIOVISUAL_PRODUCTION_EXPERIMENT",
        "hardware": {"os": platform.platform(), "python": platform.python_version(), "cpu_count": os.cpu_count()},
        "fps_canonical": "30000/1001",
        "total_frames": 600,
        "duration_s": round(600 * 1001 / 30000, 3),
        "intentional_silence_gap_s": [11.95, 13.20],
        "stem_masking_before_ducking": {
            "overlap_s": mask_report["overlap_s"],
            "mean_dmr_db": mask_report["dialogue_to_music_ratio_mean_db"],
            "masking_intervals_count": len(mask_report["masking_intervals"]),
        },
        "revisions": rev_results,
        "qa_ok": qa_d["ok"],
        "qa_structured_findings_count": len(qa_d["structured_findings"]),
        "measured_loudness": qa_d["verify_render"]["loudness"],
        "delivery_privacy_audit": exp_d["delivery_package"]["manifest"]["privacy_audit"],
        "delivery_package_files": list(exp_d["delivery_package"]["manifest"]["files"].keys()),
        "human_approval_status": exp_d["delivery_package"]["manifest"]["human_approval_status"],
        "perf_benchmarks": {
            "normalize_vo_cases": perf_rows,
            "caption_lint_500_multilingual_cues": {"wall_s": cap_wall, "python_heap_peak_mb": round(cap_peak / (1024 * 1024), 3), "cue_count": lint_big["cue_count"]},
        },
        "perceptual_audio_disclaimer": (
            "Synthetic harmonic stems were generated for deterministic timing/ducking/loudness testing; "
            "perceptual speech clarity, musical quality, and naturalness were NOT listened to by human ear."
        ),
    }
    atomic_write_bytes(out_dir / "wp05_av_report.json", (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
