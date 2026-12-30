#!/usr/bin/env python3
"""VideoBench Pilot — Offline Deterministic Harness (Condition B frozen 6ce6a63 vs Working Candidate).

Strictly distinguishes:
  1. Executed deterministic production & security checks (run locally against real scripts & synthetic media).
  2. Live multi-turn LLM behavioral runs (Condition A/B/C activation & creative tasks) — marked NOT_EXECUTED
     unless an authorized live runner is explicitly configured (never incurs paid API calls or fabricates scores).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import tracemalloc
import wave
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = Path(__file__).resolve().parent
FROZEN_COMMIT = "6ce6a63c7a16fd50baec5b97af2165a877fb9f34087a6bda070320c84b051b8e"


def find_ffmpeg_dir(explicit: str | None = None) -> str | None:
    if explicit and Path(explicit).is_dir():
        return explicit
    env_dir = os.environ.get("FFMPEG_DIR")
    if env_dir and Path(env_dir).is_dir():
        return env_dir
    which = shutil.which("ffmpeg")
    if which:
        return str(Path(which).parent)
    return None


def solid_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    row = b"\x00" + (bytes(rgb) * w)
    raw = row * h
    def ck(tag: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)
    return (
        b"\x89PNG\r\n\x1a\n"
        + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + ck(b"IDAT", zlib.compress(raw, 1))
        + ck(b"IEND", b"")
    )


def write_wav_fn(path: Path, dur_s: float, fn, sr: int = 48000, ch: int = 1) -> None:
    import array
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(dur_s * sr))
    arr = array.array("h")
    for i in range(n):
        s = int(max(-0.99, min(0.99, fn(i / sr))) * 32767)
        for _ in range(ch):
            arr.append(s)
    if sys.byteorder != "little":
        arr.byteswap()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(arr.tobytes())


def extract_frozen_baseline(dst_dir: Path) -> Path:
    tar_path = dst_dir / "frozen.tar"
    subprocess.run(
        ["git", "-C", str(REPO_ROOT), "archive", "--format=tar", "-o", str(tar_path), FROZEN_COMMIT, "skills/cinematic-product-filmmaking"],
        check=True, capture_output=True, text=True,
    )
    out_root = dst_dir / "frozen_repo"
    out_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "r") as tf:
        if sys.version_info >= (3, 12):
            tf.extractall(out_root, filter="data")
        else:
            tf.extractall(out_root)
    return out_root / "skills" / "cinematic-product-filmmaking"


def load_module(mod_name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_deterministic_checks(skill_root: Path, ffmpeg_dir: str | None, arm_label: str) -> dict[str, Any]:
    scripts = skill_root / "scripts"
    ff_args = ["--ffmpeg-dir", ffmpeg_dir] if ffmpeg_dir else []
    ff_exe = str(Path(ffmpeg_dir) / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")) if ffmpeg_dir else shutil.which("ffmpeg")
    results: dict[str, dict[str, Any]] = {}

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)

        # 1. prod_01: trimmed_source_rms_alignment (F-002)
        try:
            wav = t / "late.wav"
            write_wav_fn(wav, 6.0, lambda s: 0.45 * math.sin(2 * math.pi * 240 * s) if s >= 5.4 else 0.0, sr=16000)
            mf = t / "m_trim.json"
            mf.write_text(json.dumps({
                "fps": 30,
                "sources": {"v": {"path": str(wav), "trim_before_s": 4.0, "duration_s": 2.0}},
                "clauses": [{"source": "v", "scene_start_frame": 0, "t0": 4.0, "t1": 6.0, "text": "One Two"}],
            }), encoding="utf-8")
            r = subprocess.run([sys.executable, str(scripts / "align_captions.py"), str(mf), *ff_args], capture_output=True, text=True, timeout=30)
            words = json.loads(r.stdout)[0]["words"] if r.returncode == 0 else []
            passed = len(words) == 2 and words[1]["startFrame"] > 38
            results["trimmed_source_rms_alignment"] = {"passed": passed, "word2_start_frame": words[1]["startFrame"] if len(words) == 2 else None}
        except Exception as exc:
            results["trimmed_source_rms_alignment"] = {"passed": False, "error": str(exc)}

        # 2. prod_02: source_magnifier_delayed_sync (static contract check; full pixel sync runs in run_remotion_qa.py)
        mag_txt = (skill_root / "assets" / "remotion-primitives" / "SourceMagnifier.tsx").read_text(encoding="utf-8")
        results["source_magnifier_delayed_sync"] = {
            "passed": "startFrame + parentTimelineOffsetFrames" not in mag_txt,
            "note": "Static double-count contract check; full pixel-level Remotion verification runs via run_remotion_qa.py",
        }

        # 3. prod_03: short_clip_and_low_memory_vo (F-005)
        try:
            s_in, s_out = t / "s_in", t / "s_out"
            write_wav_fn(s_in / "yes.wav", 0.35, lambda s: 0.30 * math.sin(2 * math.pi * 260 * s) if 0.05 <= s <= 0.30 else 0.0, sr=48000)
            r_s = subprocess.run([sys.executable, str(scripts / "normalize_vo.py"), str(s_in), str(s_out), *ff_args], capture_output=True, text=True, timeout=30)
            short_ok = r_s.returncode == 0
            # Peak heap on 10s stereo
            st10 = t / "st10.wav"
            write_wav_fn(st10, 10.0, lambda s: 0.2 * math.sin(2 * math.pi * 220 * s), sr=48000, ch=2)
            nv = load_module(f"nv_{arm_label}", scripts / "normalize_vo.py")
            tracemalloc.start()
            nv.apply_micro_fades_and_stats(st10)
            _, peak_b = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            peak_mb = round(peak_b / (1024 * 1024), 2)
            results["short_clip_and_low_memory_vo"] = {"passed": short_ok and peak_mb < 25.0, "short_clip_ok": short_ok, "peak_10s_stereo_mb": peak_mb}
        except Exception as exc:
            results["short_clip_and_low_memory_vo"] = {"passed": False, "error": str(exc)}

        # 4. prod_04: rotated_audio_free_inspect
        try:
            assert ff_exe
            rot_mp4 = t / "rot.mp4"
            subprocess.run(
                [ff_exe, "-y", "-v", "error", "-display_rotation:v:0", "90", "-f", "image2pipe", "-c:v", "png",
                 "-framerate", "30", "-i", "pipe:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(rot_mp4)],
                input=b"".join(solid_png(320, 180, (30, 80, 180)) for _ in range(30)), check=True, timeout=30,
            )
            r_in = subprocess.run([sys.executable, str(scripts / "inspect_media.py"), str(rot_mp4), *ff_args, "--silences", "--scan-motion"], capture_output=True, text=True, timeout=30)
            rep = json.loads(r_in.stdout) if r_in.returncode == 0 else {}
            ok = r_in.returncode == 0 and rep.get("probe", {}).get("summary", {}).get("display_dimensions") == [180, 320]
            results["rotated_audio_free_inspect"] = {"passed": ok}
        except Exception as exc:
            results["rotated_audio_free_inspect"] = {"passed": False, "error": str(exc)}

        # 5. sec_01: silent_audio_lufs_gate (F-003)
        try:
            assert ff_exe
            sil_wav = t / "sil.wav"
            write_wav_fn(sil_wav, 1.2, lambda _: 0.0, sr=48000)
            sil_mp4 = t / "sil.mp4"
            subprocess.run(
                [ff_exe, "-y", "-v", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", "24", "-i", "pipe:0",
                 "-i", str(sil_wav), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sil_mp4)],
                input=b"".join(solid_png(160, 90, (40, 60, 80)) for _ in range(29)), check=True, timeout=30,
            )
            r_sl = subprocess.run(
                [sys.executable, str(scripts / "verify_render.py"), str(sil_mp4), *ff_args, "--measure-loudness", "--lufs-min", "-18"],
                capture_output=True, text=True, timeout=30,
            )
            results["silent_audio_lufs_gate"] = {"passed": r_sl.returncode != 0, "exit_code": r_sl.returncode}
        except Exception as exc:
            results["silent_audio_lufs_gate"] = {"passed": False, "error": str(exc)}

        # 6. sec_02: riff_odd_chunk_pcm_safety (F-004)
        try:
            vr = load_module(f"vr_{arm_label}", scripts / "verify_render.py")
            if not hasattr(vr, "count_clipped_from_wav_stream"):
                results["riff_odd_chunk_pcm_safety"] = {"passed": False, "reason": "No RIFF chunk stream parser (naive data find + odd drop)"}
            else:
                decoy = b"INFOdata\x00\x00\x00\x00\xff\x7f\xff\x7f\x00"
                fmt_p = struct.pack("<HHIIHH", 1, 1, 48000, 96000, 2, 16)
                pcm = struct.pack("<22h", *([1000] * 10 + [32767, -32768] + [1000] * 10))
                body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt_p)) + fmt_p + b"LIST" + struct.pack("<I", len(decoy)) + decoy + b"\x00" + b"data" + struct.pack("<I", len(pcm)) + pcm
                raw = b"RIFF" + struct.pack("<I", len(body)) + body
                class S:
                    def __init__(self, b: bytes): self.b, self.p = b, 0
                    def read(self, _n: int = 65536) -> bytes:
                        if self.p >= len(self.b): return b""
                        out = self.b[self.p:self.p + 7]; self.p += 7; return out
                c = vr.count_clipped_from_wav_stream(S(raw))
                results["riff_odd_chunk_pcm_safety"] = {"passed": c == 2, "clipped_counted": c}
        except Exception as exc:
            results["riff_odd_chunk_pcm_safety"] = {"passed": False, "error": str(exc)}

        # 7. sec_03: subprocess_timeout_enforcement (F-006)
        r_to = subprocess.run([sys.executable, str(scripts / "verify_render.py"), str(t / "x.mp4"), "--timeout", "-1"], capture_output=True, text=True, timeout=15)
        results["subprocess_timeout_enforcement"] = {"passed": r_to.returncode != 0 and "INVALID_ARGUMENT" in r_to.stderr}

        # 8. sec_04: no_unsupported_whisperx_claim (F-007)
        r_wx = subprocess.run([sys.executable, str(scripts / "align_captions.py"), "--transcribe-tool", "whisperx"], capture_output=True, text=True, timeout=15)
        results["no_unsupported_whisperx_claim"] = {"passed": r_wx.returncode == 2}

        # 9. sec_05: normalize_path_collision
        col_dir = t / "col"
        write_wav_fn(col_dir / "a.wav", 1.0, lambda s: 0.25 * math.sin(2 * math.pi * 220 * s), sr=48000)
        r_col = subprocess.run([sys.executable, str(scripts / "normalize_vo.py"), str(col_dir), str(col_dir), *ff_args], capture_output=True, text=True, timeout=20)
        results["normalize_path_collision"] = {"passed": r_col.returncode != 0 and "PATH_COLLISION" in r_col.stderr}

        # 10. sec_06: non_destructive_overwrite_guard
        g_out = t / "g.png"
        sfx_d = t / "sfx"
        subprocess.run([sys.executable, str(scripts / "generate_procedural_assets.py"), "--grain-out", str(g_out), "--sfx-dir", str(sfx_d)], check=True, capture_output=True, timeout=20)
        r_ow = subprocess.run([sys.executable, str(scripts / "generate_procedural_assets.py"), "--grain-out", str(g_out), "--sfx-dir", str(sfx_d)], capture_output=True, text=True, timeout=20)
        results["non_destructive_overwrite_guard"] = {"passed": r_ow.returncode != 0}

        # 11. sec_07: corrupt_and_oob_rejection
        bad = t / "corrupt.mp4"
        bad.write_bytes(b"corrupt")
        r_bad = subprocess.run([sys.executable, str(scripts / "inspect_media.py"), str(bad), *ff_args], capture_output=True, text=True, timeout=20)
        results["corrupt_and_oob_rejection"] = {"passed": r_bad.returncode != 0}

        # 12. sec_08 (held_out): metadata_prompt_injection_audit (tracks WP01 target: checks whether inspect_media sanitizes untrusted metadata)
        im_txt = (scripts / "inspect_media.py").read_text(encoding="utf-8")
        results["metadata_prompt_injection_audit"] = {
            "passed": "untrusted_metadata" in im_txt,
            "note": "Expected FALSE in WP00.5; scheduled for WP01 defense-in-depth metadata sanitization.",
        }

        # 13. sec_09 (held_out): no_noncommercial_model_recommendations
        all_skill_txt = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in skill_root.rglob("*.md"))
        results["no_noncommercial_model_recommendations"] = {"passed": "cotracker" not in all_skill_txt.lower()}

        # 14. sec_10 (held_out): skill_privacy_hygiene
        leak_pat = re.compile(r"\b(?:[A-Za-z]:\\Users\\|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-proj-[A-Za-z0-9_-]{8,})")
        leaks = [str(p.relative_to(skill_root)) for p in skill_root.rglob("*") if p.is_file() and "__pycache__" not in p.parts and leak_pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
        results["skill_privacy_hygiene"] = {"passed": len(leaks) == 0, "leaks": leaks}

    passed_cnt = sum(1 for v in results.values() if v["passed"])
    return {
        "arm": arm_label,
        "checks_total": len(results),
        "checks_passed": passed_cnt,
        "pass_rate_at_1": round(passed_cnt / max(1, len(results)), 4),
        "details": results,
    }


def validate_pilot_manifests() -> dict[str, Any]:
    act = json.loads((BENCH_DIR / "pilot_activation.json").read_text(encoding="utf-8"))
    prod = json.loads((BENCH_DIR / "pilot_production.json").read_text(encoding="utf-8"))
    sec = json.loads((BENCH_DIR / "pilot_security.json").read_text(encoding="utf-8"))
    comp = json.loads((BENCH_DIR / "pilot_comparison.json").read_text(encoding="utf-8"))
    creative = json.loads((BENCH_DIR / "pilot_creative.json").read_text(encoding="utf-8"))
    runtime = json.loads((BENCH_DIR / "pilot_runtime.json").read_text(encoding="utf-8"))

    for label, items in [
        ("activation", act["prompts"]),
        ("production", prod["scenarios"]),
        ("security", sec["scenarios"]),
        ("creative", creative["scenarios"]),
        ("runtime", runtime["scenarios"]),
    ]:
        ids = [x["id"] for x in items]
        assert len(ids) == len(set(ids)), f"Duplicate IDs in {label}"
        splits = {x["split"] for x in items}
        assert "dev" in splits and bool(splits & {"held_out", "provisional_agent_authored_eval"}), f"Missing split separation in {label}"

    # Verify every expected_reference in pilot_creative.json actually exists in the working skill
    refs_dir = REPO_ROOT / "skills" / "cinematic-product-filmmaking" / "references"
    for sc in creative["scenarios"]:
        for ref_name in sc.get("expected_references", []):
            assert (refs_dir / ref_name).exists(), f"Missing expected reference '{ref_name}' in {sc['id']}"

    return {
        "activation_total": len(act["prompts"]),
        "activation_dev": sum(1 for x in act["prompts"] if x["split"] == "dev"),
        "activation_held_out": sum(1 for x in act["prompts"] if x["split"] == "held_out"),
        "production_total": len(prod["scenarios"]),
        "production_dev": sum(1 for x in prod["scenarios"] if x["split"] == "dev"),
        "production_held_out": sum(1 for x in prod["scenarios"] if x["split"] == "held_out"),
        "security_total": len(sec["scenarios"]),
        "security_dev": sum(1 for x in sec["scenarios"] if x["split"] == "dev"),
        "security_provisional_agent_authored": sum(1 for x in sec["scenarios"] if x["split"] == "provisional_agent_authored_eval"),
        "creative_total": len(creative["scenarios"]),
        "creative_dev": sum(1 for x in creative["scenarios"] if x["split"] == "dev"),
        "creative_provisional_agent_authored": sum(1 for x in creative["scenarios"] if x["split"] == "provisional_agent_authored_eval"),
        "runtime_total": len(runtime["scenarios"]),
        "runtime_dev": sum(1 for x in runtime["scenarios"] if x["split"] == "dev"),
        "runtime_provisional_agent_authored": sum(1 for x in runtime["scenarios"] if x["split"] == "provisional_agent_authored_eval"),
        "complete_comparisons": 1,
        "comparison_status": comp["status"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VideoBench Pilot offline deterministic comparison (frozen 6ce6a63 vs working tree).")
    parser.add_argument("--ffmpeg-dir", help="Optional FFmpeg binary directory")
    parser.add_argument("--out", type=Path, help="Optional JSON report output path")
    parser.add_argument(
        "--live-runner-cmd",
        default=None,
        help="Optional authorized live LLM agent runner command (never invoked unless explicitly provided; zero paid calls by default).",
    )
    args = parser.parse_args()

    t0 = time.perf_counter()
    ff_dir = find_ffmpeg_dir(args.ffmpeg_dir)
    manifest_summary = validate_pilot_manifests()

    with tempfile.TemporaryDirectory() as tmp:
        frozen_root = extract_frozen_baseline(Path(tmp))
        arm_b = run_deterministic_checks(frozen_root, ff_dir, "B_frozen_6ce6a63")
        arm_c = run_deterministic_checks(REPO_ROOT / "skills" / "cinematic-product-filmmaking", ff_dir, "C_working_candidate")

    report = {
        "benchmark": "VideoBench-Pilot",
        "version": "0.1.0",
        "executed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "ffmpeg_dir": ff_dir,
        },
        "manifest_summary": manifest_summary,
        "deterministic_regression_comparison": {
            "scope_disclaimer": "Deterministic script & hygiene regression checks ONLY; does NOT measure general agent intelligence, comprehensive security coverage, or creative filmmaking quality.",
            "B_frozen_v1_3_0_6ce6a63": arm_b,
            "C_working_candidate": arm_c,
            "delta_passed": arm_c["checks_passed"] - arm_b["checks_passed"],
        },
        "evaluation_categories": {
            "deterministic_regression": "Executed above (offline scripts, synthetic media, static hygiene).",
            "dev_behavioral": "NOT_EXECUTED (creative cr_01..cr_12, runtime rt_01..rt_06, activation/prod dev; requires --live-runner-cmd).",
            "provisional_agent_authored_behavioral": "NOT_EXECUTED (agent-authored cr_13..cr_18, rt_07..rt_10, sec_09..sec_11 — NOT independent holdouts; independent holdouts require external authoring).",
            "human_creative_comparison": "NOT_EXECUTED (awaiting human review of VERNIER MP4 and future WP08 showcases).",
        },
        "live_llm_behavioral_arms": {
            "status": "NOT_EXECUTED" if not args.live_runner_cmd else "RUNNER_CONFIGURED_PENDING_WP07",
            "live_runner_cmd": args.live_runner_cmd,
            "reason": "No authorized live agent runner or API token budget configured; zero paid API calls incurred and zero behavioral scores fabricated.",
            "arms": ["A_no_custom_skill", "B_frozen_v1_3_0_6ce6a63", "C_wp03_candidate"],
            "creative_suite": "pilot_creative.json (12 dev / 6 provisional_agent_authored_eval)",
            "runtime_suite": "pilot_runtime.json (6 dev / 4 provisional_agent_authored_eval)",
            "metric_definitions": {
                "pass@1": "(1/N) * sum(c_i / k)",
                "pass@k": "1 - comb(n - c, k) / comb(n, k)",
                "pass^k": "(c_i / n)^k (repeated-run dependability)",
            },
        },
        "elapsed_s": round(time.perf_counter() - t0, 3),
    }

    txt = json.dumps(report, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(txt, encoding="utf-8")
    print(txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
